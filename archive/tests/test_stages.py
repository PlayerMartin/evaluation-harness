import json

import pytest
from helpers import fake_benchmark, write_result

from evalharness.stages import (
    PLAN_FILE,
    TRIALS_FILE,
    collect,
    read_rows,
    report,
    score,
    summarize,
    write_rows,
)


def plan_rows(*trials):
    return [{"trial": t, "task": t.split("__")[0], "attempt": int(t.split("__")[1])} for t in trials]


def test_collect_reads_harbor_results_and_keeps_missing_trials(tmp_path):
    write_rows(tmp_path / PLAN_FILE, plan_rows("a__0", "b__0", "c__0"))
    write_result(tmp_path / "trials" / "a__0", "a", rewards={"reward": 1}, metadata={"turns": 4})
    write_result(tmp_path / "trials" / "b__0", "b", exception="AgentTimeoutError")
    rows = {r["trial"]: r for r in collect(tmp_path)}
    a = rows["a__0"]
    assert a["status"] == "ok" and a["rewards"] == {"reward": 1.0}
    assert (a["n_input_tokens"], a["agent_sec"], a["total_sec"]) == (100, 30.0, 60.0)
    assert a["pi"] == {"turns": 4}
    assert rows["b__0"]["status"] == "error" and rows["b__0"]["exception"] == "AgentTimeoutError"
    assert rows["c__0"]["status"] == "error" and rows["c__0"]["exception"] == "NoResult"


def row(trial, status="ok", rewards=None, **kw):
    return {
        "trial": trial,
        "task": trial.split("__")[0],
        "status": status,
        "rewards": rewards or {},
        "exception": None,
    } | kw


def test_score_default_and_custom():
    trials = [row("a__0", rewards={"reward": 1.0}), row("b__0", status="error")]
    plain = score(trials, [], fake_benchmark())
    assert plain[0]["metrics"] == {"reward": 1.0} and plain[0]["primary"] == 1.0
    assert plain[1] == {"trial": "b__0", "task": "b", "metrics": {}, "primary": None}

    custom = fake_benchmark(primary_metric="m", score=lambda t, g: {"m": g["x"]} if g else {"other": 1.0})
    scored = score(trials + [row("c__0", rewards={"reward": 0.0})], [{"trial": "a__0", "x": 0.5}], custom)
    assert scored[0]["primary"] == 0.5
    assert scored[2]["metrics"] == {"other": 1.0} and scored[2]["primary"] is None  # no fallback for custom scores


def test_unscored_trials_are_reported_not_dropped():
    trials = [row("a__0"), row("b__0"), row("c__0", status="error", exception="Boom")]
    scores = [
        {"trial": "a__0", "task": "a", "metrics": {"reward": 1.0}, "primary": 1.0},
        {"trial": "b__0", "task": "b", "metrics": {}, "primary": None},
        {"trial": "c__0", "task": "c", "metrics": {}, "primary": None},
    ]
    s = summarize(trials, scores)
    assert s["n_scored"] == 1 and s["n_unscored"] == 2
    assert s["mean_primary"] == 1.0
    assert s["mean_primary_missing_as_0"] == pytest.approx(1 / 3)
    assert s["any_attempt_solved"] == pytest.approx(1 / 3)
    assert s["errors_by_type"] == {"Boom": 1}


def test_report_writes_scores_and_summary(tmp_path):
    write_rows(
        tmp_path / TRIALS_FILE,
        [row("a__0", rewards={"reward": 1.0}, pi={"turn_limit_hit": True, "ended_by": "aborted"})],
    )
    summary = report(tmp_path, fake_benchmark())
    assert summary["mean_primary"] == 1.0 and summary["pi_turn_limit_hit"] == 1
    assert summary["pi_ended_by"] == {"aborted": 1}
    assert read_rows(tmp_path / "scores.jsonl")[0]["primary"] == 1.0
    assert json.loads((tmp_path / "summary.json").read_text())["benchmark"] == "fake"
