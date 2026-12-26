"""Cost and verdicts of the goal evaluator's sessions (specs/features/goal-evaluator.md)."""

import json
from dataclasses import asdict
from pathlib import Path

from evalharness.files import write_atomic
from evalharness.outcome import count, read_messages, read_replies


def write_evaluator_metrics(attempt_dir: Path) -> None:
    """GOAL-7: agent/evaluator/metrics.json, if the attempt has evaluator sessions."""
    evaluator_dir = attempt_dir / "agent" / "evaluator"
    sessions = sorted(evaluator_dir.glob("*.jsonl"))  # Pi's names start with the time
    if not sessions:
        return
    replies = [read_replies(session) for session in sessions]
    evaluations = [read_verdict(session) | asdict(count(own)) for session, own in zip(sessions, replies, strict=True)]
    total = asdict(count(tuple(reply for own in replies for reply in own)))
    write_atomic(evaluator_dir / "metrics.json", json.dumps(total | {"evaluations": evaluations}, indent=2) + "\n")


def read_verdict(session: Path) -> dict[str, bool | int | None]:
    for message in read_messages(session):
        details = message.get("details")
        verdict = details.get("verdict") if isinstance(details, dict) else None
        if message.get("toolName") == "submit_verdict" and isinstance(verdict, dict):
            return {"done": verdict["done"], "problems": len(verdict["problems"])}
    return {"done": None, "problems": None}
