import pytest

from evalharness.core.collect import (
    RunMeta,
    TrialRecord,
    _record_from_result,
    load_records,
    summarize,
    write_chunk_records,
)


def record(**kw) -> TrialRecord:
    base = dict(run_id="r", benchmark="b", version="v", profile="p", profile_hash="h", model="m",
                chunk="chunk-000", task_name="t", trial_name="x", status="ok")
    return TrialRecord(**(base | kw))


def test_unscored_trials_are_reported_not_dropped():
    good = record(task_name="a", trial_name="a1", primary=1.0)
    failed_regrade = record(task_name="b", trial_name="b1", primary=None)
    crashed = record(task_name="c", trial_name="c1", status="error")
    s = summarize([good, failed_regrade, crashed])
    assert s["n_scored"] == 1 and s["n_unscored"] == 2
    assert s["mean_primary"] == 1.0
    assert s["mean_primary_missing_as_0"] == pytest.approx(1 / 3)
    assert s["any_attempt_solved"] == pytest.approx(1 / 3)


def test_non_numeric_rewards_are_skipped(tmp_path):
    data = {"task_name": "t", "verifier_result": {"rewards": {"reward": None, "extra": 1}},
            "exception_info": {"exception_type": "Boom"}}
    rec = _record_from_result(data, tmp_path, "chunk-000", RunMeta("r", "b", "v", "p", "h", "m"))
    assert rec.rewards == {"extra": 1.0} and rec.exception_type == "Boom"


def test_rewriting_a_chunk_does_not_duplicate_records(tmp_path):
    write_chunk_records(tmp_path, "chunk-000", [record(trial_name="a")])
    write_chunk_records(tmp_path, "chunk-001", [record(chunk="chunk-001", trial_name="b")])
    write_chunk_records(tmp_path, "chunk-000", [record(trial_name="a")])  # resumed after a crash
    assert sorted(r.trial_name for r in load_records(tmp_path)) == ["a", "b"]
