"""Read Pi's session log (.jsonl): token usage and how the run ended."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class SessionSummary:
    turns: int = 0  # assistant replies, retries and the final aborted one included
    n_input_tokens: int = 0
    n_cache_tokens: int = 0
    n_output_tokens: int = 0
    ended_by: str | None = None  # stopReason of the last reply: stop, toolUse, length, error, aborted
    error_replies: int = 0  # failed model calls (Pi retries a few times, then exits normally)
    last_error: str | None = None
    output_limit_stops: list[str] = field(default_factory=list)


def load(session_dir: Path) -> list[dict[str, Any]]:
    """Entries of the newest session file; unreadable lines are skipped."""
    sessions = sorted(session_dir.glob("*.jsonl"), key=lambda p: (p.stat().st_mtime_ns, p.name))
    if not sessions:
        return []
    entries = []
    for line in sessions[-1].read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict):
            entries.append(entry)
    return entries


def messages(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [e["message"] for e in entries if isinstance(e.get("message"), dict)]


def summarize(entries: list[dict[str, Any]]) -> SessionSummary:
    summary = SessionSummary()
    replies = [m for m in messages(entries) if m.get("role") == "assistant"]
    summary.turns = len(replies)
    for index, reply in enumerate(replies, start=1):
        usage = reply.get("usage") or {}
        summary.n_input_tokens += int(usage.get("input") or 0)
        summary.n_cache_tokens += int(usage.get("cacheRead") or 0)
        summary.n_output_tokens += int(usage.get("output") or 0)
        stop = reply.get("stopReason")
        if stop == "error":
            summary.error_replies += 1
            summary.last_error = reply.get("errorMessage")
        elif stop == "length":
            summary.output_limit_stops.append(_describe_length_stop(reply, index, len(replies)))
    if replies:
        summary.ended_by = replies[-1].get("stopReason")
    return summary


def _describe_length_stop(reply: dict[str, Any], index: int, total: int) -> str:
    kinds = {b.get("type") for b in reply.get("content") or [] if isinstance(b, dict)}
    tokens = (reply.get("usage") or {}).get("output")
    if "toolCall" in kinds:
        outcome = "its tool calls were failed and the run continued"
    elif index == total:
        outcome = "no tool call, so Pi ended the run here"
    else:
        outcome = "no tool call"
    content = "thinking only" if kinds <= {"thinking"} else "+".join(sorted(k for k in kinds if k))
    return f"reply {index}/{total}, {tokens} output tokens ({content}); {outcome}"
