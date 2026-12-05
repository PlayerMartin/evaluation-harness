"""Builders for test inputs: config files, task dirs, Harbor trial results, Pi sessions."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from evalharness.benchmark import Benchmark
from evalharness.pi_runtime import NODE_VERSION, runtime_dir

TASK_TOML = """schema_version = "1.4"

[task]
name = "fake/{name}"

[metadata]
category = "{group}"

[agent]
network_mode = "{network}"
timeout_sec = 600.0

[environment]
docker_image = "img/{name}"
{gpus}
"""


def write_task(tasks_dir: Path, name: str, group: str = "a", network: str = "public", gpus: int = 0) -> Path:
    task = tasks_dir / name
    (task / "tests").mkdir(parents=True)
    (task / "environment").mkdir()
    gpu_line = f"gpus = {gpus}" if gpus else ""
    (task / "task.toml").write_text(TASK_TOML.format(name=name, group=group, network=network, gpus=gpu_line))
    (task / "instruction.md").write_text("do it\n")
    (task / "tests" / "test.sh").write_text("#!/bin/bash\n")
    (task / "environment" / "Dockerfile").write_text(f"FROM img/{name}\n")
    return task


def fake_benchmark(n: int = 10, network: str = "public", calls: list | None = None, **kw: Any) -> Benchmark:
    """Tasks task-00..task-NN; odd ones in group 'a' and tagged 'odd'."""

    def materialize(work_dir: Path, tasks_dir: Path) -> None:
        if calls is not None:
            calls.append(tasks_dir)
        for i in range(n):
            write_task(tasks_dir, f"task-{i:02d}", group="a" if i % 2 else "b", network=network)

    return Benchmark(
        **{
            "name": "fake",
            "description": "test double",
            "pin": "p1",
            "expected_tasks": n,
            "materialize": materialize,
            "group": lambda name, config: config.metadata.get("category", ""),
            "tags": lambda name, config, work_dir: ["odd"] if int(name[-2:]) % 2 else [],
            **kw,
        }
    )


def write_agent(root: Path, *, max_concurrency: int = 3, **agent: Any) -> Path:
    """endpoints/ep.yaml + agents/agent.yaml (+ one extension); returns the agent file."""
    (root / "endpoints").mkdir(parents=True, exist_ok=True)
    (root / "endpoints" / "ep.yaml").write_text(
        f"""base_url: https://llm.example.org/v1
api: openai-completions
api_key_env: TEST_API_KEY
max_concurrency: {max_concurrency}
models:
  glm:
    context_window: 1048576
    max_tokens: 64000
    reasoning: true
    thinking_budget_field: thinking_token_budget
"""
    )
    ext = root / "agents" / "extensions" / "plan-first"
    ext.mkdir(parents=True, exist_ok=True)
    (ext / "index.ts").write_text("export default function () {}\n")
    data = {
        "endpoint": "../endpoints/ep.yaml",
        "model": "glm",
        "pi_version": "1.5.2",
        "thinking": "high",
        "max_turns": 50,
        "extensions": ["./extensions/plan-first/"],
    } | agent
    path = root / "agents" / "agent.yaml"
    path.write_text(json.dumps(data))  # JSON is YAML
    return path


def fake_runtime(root: Path, version: str = "1.5.2") -> Path:
    path = runtime_dir(root, version)
    path.mkdir(parents=True, exist_ok=True)
    (path / "runtime.json").write_text(json.dumps({"pi_version": version, "node_version": NODE_VERSION}))
    return path


def write_result(
    trial_dir: Path,
    task: str,
    *,
    rewards: dict | None = None,
    exception: str | None = None,
    metadata: dict | None = None,
) -> Path:
    trial_dir.mkdir(parents=True, exist_ok=True)
    data = {
        "task_name": f"fake/{task}",
        "trial_name": trial_dir.name,
        "trial_uri": trial_dir.as_uri(),
        "task_id": {"path": f"/tasks/{task}"},
        "task_checksum": "x",
        "config": {"task": {"path": f"/tasks/{task}"}},
        "agent_info": {"name": "evalharness-pi", "version": "1.5.2"},
        "agent_result": {"n_input_tokens": 100, "n_cache_tokens": 10, "n_output_tokens": 5, "metadata": metadata},
        "verifier_result": {"rewards": rewards} if rewards is not None else None,
        "started_at": "2026-11-17T10:00:00+00:00",
        "finished_at": "2026-11-17T10:01:00+00:00",
        "agent_execution": {"started_at": "2026-11-17T10:00:10+00:00", "finished_at": "2026-11-17T10:00:40+00:00"},
    }
    if exception:
        data["exception_info"] = {
            "exception_type": exception,
            "exception_message": "m",
            "exception_traceback": "tb",
            "occurred_at": "2026-11-17T10:00:50+00:00",
        }
    (trial_dir / "result.json").write_text(json.dumps(data))
    return trial_dir


def reply(stop: str, *blocks: dict | str, output: int = 10, error: str | None = None) -> dict:
    content = [{"type": b} if isinstance(b, str) else b for b in blocks]
    message = {
        "role": "assistant",
        "stopReason": stop,
        "content": content,
        "usage": {"input": 100, "output": output, "cacheRead": 20},
    }
    if error:
        message["errorMessage"] = error
    return {"type": "message", "message": message}


def write_session(session_dir: Path, entries: list[dict], name: str = "s.jsonl") -> Path:
    session_dir.mkdir(parents=True, exist_ok=True)
    path = session_dir / name
    path.write_text("\n".join(json.dumps(e) for e in entries) + "\nnot json\n")
    return path
