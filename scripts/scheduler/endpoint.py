"""What the cerit endpoint serves: every answer is kept and compared with the one before."""

import json
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1]))  # for cerit_models.py

from cerit_models import BASE_URL, LITELLM_FIELDS, read_api_key

# SCHED-23: the checkpoints of the controls. Another one makes them useless.
EXPECTED = {
    "deepseek-v4.1-flash": {
        "model_source": "https://huggingface.co/deepseek-ai/DeepSeek-V4.1-Flash-1214",
        "quantization": "fp8",
    },
    "glm-5.3-flash": {
        "model_source": "https://huggingface.co/nvidia/GLM-5.3-Flash-NVFP4",
        "quantization": "fp4",
    },
}


def fetch_answer(env_file: Path) -> bytes:
    headers = {"Authorization": f"Bearer {read_api_key(env_file)}"}
    request = urllib.request.Request(f"{BASE_URL}/v1/model/info", headers=headers)
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read()


def deployments(answer: bytes) -> dict[str, list[dict]]:
    """One model name can have several deployments (load balancing)."""
    found: dict[str, list[dict]] = {}
    for deployment in json.loads(answer)["data"]:
        found.setdefault(deployment["model_name"], []).append(deployment)
    return found


def save_answer(folder: Path, answer: bytes) -> tuple[str, list[str]]:
    """SCHED-21, 22: keep the answer unchanged; returns its file name and the differences to the last one."""
    folder.mkdir(parents=True, exist_ok=True)
    earlier = sorted(folder.glob("*.json"))
    changes = differences(deployments(earlier[-1].read_bytes()), deployments(answer)) if earlier else []
    name = f"{datetime.now():%Y%m%d-%H%M%S-%f}.json"
    (folder / name).write_bytes(answer)
    return name, changes


def flat(value: object, path: str = "") -> dict[str, object]:
    if not isinstance(value, dict):
        return {path: value}
    fields: dict[str, object] = {}
    for key, inner in value.items():
        fields |= flat(inner, f"{path}.{key}" if path else str(key))
    return fields


def may_be_secret(field: str) -> bool:
    # As in cerit_models.py: some deployments carry credentials in litellm_params.
    return field.startswith("litellm_params.") and field.split(".")[1] not in LITELLM_FIELDS


def differences(old: dict[str, list[dict]], new: dict[str, list[dict]]) -> list[str]:
    changes = []
    for model in EXPECTED:
        before, after = old.get(model, []), new.get(model, [])
        if len(before) != len(after):
            changes.append(f"{model}: {len(before)} -> {len(after)} deployments")
        for old_deployment, new_deployment in zip(before, after):
            old_fields, new_fields = flat(old_deployment), flat(new_deployment)
            for field in sorted(old_fields.keys() | new_fields.keys()):
                was, now = old_fields.get(field), new_fields.get(field)
                if was != now:
                    values = "changed" if may_be_secret(field) else f"{was!r} -> {now!r}"
                    changes.append(f"{model} {field}: {values}")
    others = sorted(name for name in (old.keys() | new.keys()) - EXPECTED.keys() if old.get(name) != new.get(name))
    if others:
        changes.append(f"other models changed: {', '.join(others)}")
    return changes


def wrong_checkpoint(served: dict[str, list[dict]], model: str) -> str | None:
    """SCHED-23: the reason to pause, or None."""
    for deployment in served.get(model, []):
        for field, expected in EXPECTED.get(model, {}).items():
            value = deployment["model_info"].get(field)
            if value != expected:
                return f"{model} has another {field}: {value}, expected {expected} (EXPECTED in endpoint.py)"
    return None
