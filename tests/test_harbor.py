import pytest
from helpers import write_result, write_task
from pydantic import ValidationError

from evalharness.harbor import read_result, validate_layers, write_layer


def test_layers_validate_as_a_trial_config(tmp_path):
    task = write_task(tmp_path / "tasks", "t")
    base = write_layer(
        {"trials_dir": str(tmp_path / "trials"), "environment": {"type": "docker", "delete": True}},
        tmp_path / "base.yaml",
    )
    trial = write_layer({"trial_name": "t__0"}, tmp_path / "trial.yaml")
    config = validate_layers(task, [base, trial])
    assert config.trial_name == "t__0" and config.environment.delete is True


def test_invalid_layers_are_rejected(tmp_path):
    task = write_task(tmp_path / "tasks", "t")
    bad = write_layer({"environment": {"type": "no-such-environment"}}, tmp_path / "bad.yaml")
    with pytest.raises(ValidationError):
        validate_layers(task, [bad])


def test_read_result(tmp_path):
    assert read_result(tmp_path) is None
    result = read_result(write_result(tmp_path / "t__0", "t", rewards={"reward": 1}))
    assert result.verifier_result.rewards == {"reward": 1}
