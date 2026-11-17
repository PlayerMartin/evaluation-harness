#!/usr/bin/env python3
"""Print what an endpoint reports about an agent's model, to fill in the endpoint file's model limits.

Usage: uv run python scripts/probe_endpoint.py [agents/glm-flash-high.yaml]
"""

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

from dotenv import load_dotenv

from evalharness.config import load_agent

# A task the model thinks about for long, so a reasoning count at BUDGET means the endpoint cut it there.
LONG_PROMPT = (
    "Find all integer solutions (x, y) with |x|, |y| <= 50 of x^3 - 3xy^2 + y^3 = 37. Reply with just the list."
)
BUDGET = 300


def get(base_url, key, path, body=None, headers_out=None):
    request = urllib.request.Request(
        base_url.rstrip("/") + path,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=600) as response:
            if headers_out is not None:
                headers_out.update({k.lower(): v for k, v in response.headers.items()})
            return json.load(response)
    except urllib.error.HTTPError as exc:
        print(f"  {path}: HTTP {exc.code}: {exc.read().decode(errors='replace')[:500]}")
    except (OSError, ValueError) as exc:
        print(f"  {path}: {exc}")
    return None


def find(listing, model_ids):
    entries = (listing or {}).get("data", [])
    return next((e for e in entries if e.get("id") in model_ids or e.get("model_name") in model_ids), None)


def main():
    agent = load_agent(Path(sys.argv[1] if len(sys.argv) > 1 else "agents/glm-flash-high.yaml"))
    endpoint = agent.endpoint_config
    load_dotenv()
    key = os.environ.get(endpoint.api_key_env) or sys.exit(f"{endpoint.api_key_env} is not set (env or .env)")
    base_url, model = endpoint.base_url, agent.model
    ids = {model, f"openai/{model}"}

    info = find(get(base_url, key, "/model/info"), ids) or {}
    listed = find(get(base_url, key, "/models"), ids) or {}
    model_info = info.get("model_info") or {}
    headers = {}
    reply = get(base_url, key, "/chat/completions", {
        "model": model,
        "messages": [{"role": "user", "content": LONG_PROMPT}],
        "max_tokens": 3000,
        "thinking_token_budget": BUDGET,
    }, headers) or {}
    usage = reply.get("usage") or {}
    choice = (reply.get("choices") or [{}])[0]

    values = {
        f"reasoning tokens (thinking_token_budget={BUDGET}, max_tokens=3000)":
            (usage.get("completion_tokens_details") or {}).get("reasoning_tokens"),
        "completion tokens": usage.get("completion_tokens"),
        "finish_reason": choice.get("finish_reason"),
        "context_size": model_info.get("context_size"),
        "max_model_len": listed.get("max_model_len"),
        "max_input_tokens": model_info.get("max_input_tokens"),
        "max_output_tokens": model_info.get("max_output_tokens"),
        "proxy extra_body": (info.get("litellm_params") or {}).get("extra_body"),
        "quantization": model_info.get("quantization"),
        "weights": model_info.get("model_source"),
        "capabilities": model_info.get("capabilities"),
        "engine": reply.get("system_fingerprint"),
        "LiteLLM version": headers.get("x-litellm-version"),
        "max parallel requests per key": headers.get("x-ratelimit-api_key-limit-max_parallel_requests"),
    }

    print(f"{model} at {base_url}")
    for label, value in values.items():
        if value is not None:
            print(f"  {label}: {value}")


if __name__ == "__main__":
    main()
