import pytest
import yaml

from evalharness.core.runconfig import RunConfig, load_run_config


def base_cfg(**kw):
    return {"name": "x", "benchmark": "b", "profile": "p.yaml"} | kw


@pytest.mark.parametrize("bad", [
    {"tasks": []},
    {"tasks": ["a", "a"]},
    {"name": "../escape"},
    {"harbor": {"jobs_dir": "/tmp"}},
    {"harbor": {"job_name": "j"}},
    {"harbor": {"datasets": []}},
])
def test_invalid_run_configs_are_rejected(bad):
    with pytest.raises(ValueError):
        RunConfig.model_validate(base_cfg(**bad))


def test_default_env_file_is_the_workspace_one(tmp_path, monkeypatch):
    (tmp_path / "runs").mkdir()
    (tmp_path / "runs" / "r.yaml").write_text(yaml.safe_dump(base_cfg()))
    monkeypatch.chdir(tmp_path)
    assert load_run_config(tmp_path / "runs" / "r.yaml").env_file == tmp_path / ".env"
    (tmp_path / "runs" / "e.yaml").write_text(yaml.safe_dump(base_cfg(env_file="my.env")))
    assert load_run_config(tmp_path / "runs" / "e.yaml").env_file == tmp_path / "runs" / "my.env"
