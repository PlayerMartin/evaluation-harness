import re
from pathlib import Path

import pytest
import yaml

from evalharness import EvalHarnessError
from evalharness.run_setup import load_setup, read_api_key

SETUP = {
    "name": "glm-baseline-dev",
    "dataset": "swe-bench-pro-v2",
    "split": "dev",
    "repetitions": 3,
    "concurrency": 3,
    "endpoint": {"base_url": "https://llm.ai.e-infra.cz/v1", "api": "openai-completions", "api_key_env": "E_KEY"},
    "model": {"id": "glm-5.3-flash", "context_window": 1000000, "max_tokens": 64000, "thinking": "high"},
    "agent": {"extensions": ["../extensions/my-extension", "/abs/single-file.ts"]},
}


def write_setup(tmp_path: Path, data: object) -> Path:
    path = tmp_path / "setups" / "setup.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


def with_changes(changes: dict[str, object]) -> dict[str, object]:
    """SETUP with dotted keys replaced (value None removes the key)."""
    data = yaml.safe_load(yaml.safe_dump(SETUP))
    for dotted, value in changes.items():
        *parents, key = dotted.split(".")
        target = data
        for parent in parents:
            target = target[parent]
        if value is None:
            del target[key]
        else:
            target[key] = value
    return data


def test_valid_setup(tmp_path: Path) -> None:
    """SETUP-2, SETUP-4: every field read; relative extension paths resolve against the setup file's directory."""
    setup = load_setup(write_setup(tmp_path, SETUP))
    assert (setup.name, setup.dataset, setup.split, setup.repetitions, setup.concurrency) == (
        "glm-baseline-dev",
        "swe-bench-pro-v2",
        "dev",
        3,
        3,
    )
    assert setup.endpoint.host == "llm.ai.e-infra.cz"
    assert (setup.model.id, setup.model.max_tokens, setup.model.thinking) == ("glm-5.3-flash", 64000, "high")
    # An absolute path stays as is; on Windows "/abs" is on the setup file's drive.
    absolute = Path(tmp_path.anchor, "abs", "single-file.ts")
    assert setup.agent.extensions == (tmp_path / "setups" / "../extensions/my-extension", absolute)


def test_agent_defaults(tmp_path: Path) -> None:
    """SETUP-2: agent.extensions is optional, so the whole agent section is."""
    setup = load_setup(write_setup(tmp_path, with_changes({"agent": None})))
    assert setup.agent.extensions == ()


def test_typo(tmp_path: Path) -> None:
    """SETUP-3, SETUP-10: key `repetitons` -> fails naming the key (run-level in milestone 4)."""
    data = with_changes({"repetitions": None, "repetitons": 3, "model.thinkng": "high"})
    with pytest.raises(EvalHarnessError) as error:
        load_setup(write_setup(tmp_path, data))
    message = str(error.value)
    assert "'repetitons': Extra inputs are not permitted" in message
    assert "'repetitions': Field required" in message
    assert "'model.thinkng': Extra inputs are not permitted" in message  # every problem at once


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"model.id": None}, "'model.id': Field required"),
        ({"endpoint": None}, "'endpoint': Field required"),
        ({"name": "a/b"}, "'name': String should match pattern"),
        ({"dataset": "../x"}, "'dataset': String should match pattern"),
        ({"split": "test"}, "'split': Input should be 'dev' or 'eval'"),
        ({"repetitions": 0}, "'repetitions': Input should be greater than or equal to 1"),
        ({"concurrency": True}, "'concurrency': Input should be a valid integer"),
        ({"model.max_tokens": "64k"}, "'model.max_tokens': Input should be a valid integer"),
        (
            {"model.thinking": "medium"},
            "'model.thinking': Input should be 'off', 'low', 'high', 'xhigh' or 'max'",
        ),
        ({"endpoint.base_url": "llm.ai.e-infra.cz"}, "'endpoint.base_url': String should match pattern"),
        ({"agent.max_turns": 100}, "'agent.max_turns': Extra inputs are not permitted"),
        ({"agent.extensions": "x.ts"}, "'agent.extensions': Input should be a valid tuple"),
    ],
)
def test_invalid_values(tmp_path: Path, changes: dict[str, object], expected: str) -> None:
    """SETUP-2, SETUP-5, SETUP-6: missing or invalid values fail, naming the key."""
    with pytest.raises(EvalHarnessError, match=f"invalid run setup:\n.*{re.escape(expected)}"):
        load_setup(write_setup(tmp_path, with_changes(changes)))


def test_not_a_mapping(tmp_path: Path) -> None:
    """SETUP-1: the file must be one YAML mapping."""
    with pytest.raises(EvalHarnessError, match="must be a mapping"):
        load_setup(write_setup(tmp_path, ["name", "x"]))


def test_missing_key(tmp_path: Path) -> None:
    """SETUP-7, SETUP-10: api_key_env set neither in env nor .env -> fails naming it (run-level in milestone 4)."""
    env_file = tmp_path / ".env"
    with pytest.raises(EvalHarnessError, match="E_KEY is set neither in the environment nor in"):
        read_api_key("E_KEY", env_file, environ={})
    env_file.write_text("OTHER=1\n", encoding="utf-8")
    with pytest.raises(EvalHarnessError, match="E_KEY"):
        read_api_key("E_KEY", env_file, environ={"E_KEY": ""})


def test_environment_wins_over_env_file(tmp_path: Path) -> None:
    """SETUP-7: `.env` is loaded if present; the real environment wins over it."""
    env_file = tmp_path / ".env"
    env_file.write_text("E_KEY=from-file\n", encoding="utf-8")
    assert read_api_key("E_KEY", env_file, environ={}) == "from-file"
    assert read_api_key("E_KEY", env_file, environ={"E_KEY": "from-env"}) == "from-env"
