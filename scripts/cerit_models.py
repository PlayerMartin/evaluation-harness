"""Print what the cerit endpoint serves for each model: weights source, quantization, context and forced params."""

import argparse
import json
import os
import urllib.request
from pathlib import Path

from dotenv import dotenv_values

BASE_URL = "https://llm.ai.e-infra.cz"
API_KEY_ENV = "E_INFRA_API_TOKEN"
DEFAULT_MODELS = ["glm-5.3-flash", "deepseek-v4.1-flash"]
MODEL_INFO_FIELDS = ["model_source", "quantization", "context_size", "max_input_tokens", "max_output_tokens"]
# Only these are printed from litellm_params: the rest is routing detail, and some deployments carry credentials.
LITELLM_FIELDS = ["model", "custom_llm_provider", "extra_body"]


def read_api_key(env_file: Path) -> str:
    key = os.environ.get(API_KEY_ENV) or (dotenv_values(env_file).get(API_KEY_ENV) if env_file.is_file() else None)
    if not key:
        raise SystemExit(f"{API_KEY_ENV} is set neither in the environment nor in {env_file}")
    return key


def fetch_model_info(api_key: str) -> list[dict[str, object]]:
    request = urllib.request.Request(f"{BASE_URL}/v1/model/info", headers={"Authorization": f"Bearer {api_key}"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)["data"]


def describe(deployment: dict[str, object]) -> dict[str, object]:
    model_info = deployment.get("model_info") or {}
    litellm_params = deployment.get("litellm_params") or {}
    assert isinstance(model_info, dict) and isinstance(litellm_params, dict)
    described: dict[str, object] = {field: model_info.get(field) for field in MODEL_INFO_FIELDS}
    described |= {f"litellm.{field}": litellm_params.get(field) for field in LITELLM_FIELDS}
    described["reasoning_effort listed"] = "reasoning_effort" in (model_info.get("supported_openai_params") or [])
    return described


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("models", nargs="*", default=DEFAULT_MODELS, help="model names as the endpoint lists them")
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    args = parser.parse_args()

    deployments = fetch_model_info(read_api_key(args.env_file))
    for model in args.models:
        matches = [deployment for deployment in deployments if deployment.get("model_name") == model]
        if not matches:
            print(f"{model}: not served")
            continue
        # One model name can have several deployments (load balancing); print each.
        for deployment in matches:
            print(f"{model}: {json.dumps(describe(deployment), indent=2)}")


if __name__ == "__main__":
    main()
