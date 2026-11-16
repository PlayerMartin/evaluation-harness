import os

import pytest
import yaml

from evalharness.config import RunConfig, load_env_file, load_run_config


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

def test_load_env_file(tmp_path, monkeypatch):
    path = tmp_path / ".env"
    path.write_text(
        "# comment\n"
        "ANTHROPIC_API_KEY=sk-plain\n"
        "export OPENAI_API_KEY='sk-quoted'\n"
        'BASE_URL="http://localhost:8000"  # trailing comment\n'
        "EMPTY=\n"
        "BARE_KEY\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert load_env_file(path) == {
        "ANTHROPIC_API_KEY": "sk-plain",
        "OPENAI_API_KEY": "sk-quoted",
        "BASE_URL": "http://localhost:8000",
        "EMPTY": "",
    }
    assert "ANTHROPIC_API_KEY" not in os.environ  # never mutates the process env


def test_missing_or_unset_env_file(tmp_path):
    assert load_env_file(None) == {}
    assert load_env_file(tmp_path / "nope.env") == {}
