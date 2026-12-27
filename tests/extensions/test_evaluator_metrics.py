import json
from pathlib import Path

from evalharness.extensions.goal_evaluator.metrics import write_evaluator_metrics


def write_session(path: Path, stops: list[str], verdict: dict[str, object] | None) -> None:
    usage = {"input": 100, "output": 10, "cacheRead": 50, "cacheWrite": 5}
    # U+2028 stands unescaped in Pi's sessions and must not split the line.
    content = [{"type": "text", "text": "a\u2028b"}]
    messages: list[dict[str, object]] = [
        {"role": "assistant", "stopReason": stop, "usage": usage, "content": content} for stop in stops
    ]
    if verdict is not None:
        messages.append({"role": "toolResult", "toolName": "submit_verdict", "details": {"verdict": verdict}})
    lines = [json.dumps({"type": "message", "message": m}, ensure_ascii=False) + "\n" for m in messages]
    path.write_text("".join(lines), encoding="utf-8", newline="\n")


def test_metrics(tmp_path: Path) -> None:
    """GOAL-7: two evaluations, the second stopped by its turn limit without a verdict -> both entries in order, their
    sums as totals; aborted and failed replies are no turns (RES-4)."""
    evaluator_dir = tmp_path / "agent" / "evaluator"
    evaluator_dir.mkdir(parents=True)
    write_session(evaluator_dir / "2026-12-05T10-20_b.jsonl", ["toolUse", "aborted"], None)
    problems = [{"problem": "p", "command": "c"}]
    verdict = {"done": False, "problems": problems}
    write_session(evaluator_dir / "2026-12-05T10-00_a.jsonl", ["toolUse", "error", "toolUse"], verdict)
    write_evaluator_metrics(tmp_path)
    first = {"input_tokens": 465, "cache_read_tokens": 150, "output_tokens": 30, "turns": 2}
    second = {"input_tokens": 310, "cache_read_tokens": 100, "output_tokens": 20, "turns": 1}
    assert json.loads((evaluator_dir / "metrics.json").read_text(encoding="utf-8")) == {
        "input_tokens": 775,
        "cache_read_tokens": 250,
        "output_tokens": 50,
        "turns": 3,
        "evaluations": [{"done": False, "problems": 1, **first}, {"done": None, "problems": None, **second}],
    }


def test_no_evaluation(tmp_path: Path) -> None:
    """GOAL-7: an attempt without evaluator sessions gets no metrics file."""
    write_evaluator_metrics(tmp_path)
    assert list(tmp_path.iterdir()) == []
