import pytest
from helpers import write_agent

from evalharness.config import ConfigError, deep_merge, load_agent, load_endpoint, load_run


def test_agent_resolves_paths_and_endpoint(tmp_path):
    agent = load_agent(write_agent(tmp_path))
    assert agent.name == "agent"
    assert agent.endpoint == (tmp_path / "endpoints" / "ep.yaml").resolve()
    assert agent.extensions[0].source == (tmp_path / "agents" / "extensions" / "plan-first").resolve()
    assert agent.endpoint_config.name == "ep" and agent.endpoint_config.host == "llm.example.org"
    assert agent.model_spec.max_tokens == 64000


def test_overrides_merge_into_the_agent_file(tmp_path):
    agent = load_agent(write_agent(tmp_path), {"max_turns": 7, "thinking": False})
    assert agent.max_turns == 7
    assert agent.thinking == "off"  # YAML's unquoted off


def test_unknown_keys_and_bad_versions_are_rejected(tmp_path):
    with pytest.raises(ValueError, match="nope"):
        load_agent(write_agent(tmp_path, nope=1))
    with pytest.raises(ValueError, match="Invalid Pi version"):
        load_agent(write_agent(tmp_path, pi_version="latest"))


def test_extension_env_conflicts_are_errors(tmp_path):
    path = write_agent(
        tmp_path,
        env={"A": "1"},
        extensions=[{"source": "./extensions/plan-first/", "env": {"A": "2"}}],
    )
    with pytest.raises(ConfigError, match="'A'"):
        load_agent(path)


def test_endpoint_name_defaults_to_the_file_name(tmp_path):
    write_agent(tmp_path)
    assert load_endpoint(tmp_path / "endpoints" / "ep.yaml").name == "ep"


def test_run_file(tmp_path, monkeypatch):
    agent = write_agent(tmp_path)
    run_file = tmp_path / "runs" / "r.yaml"
    run_file.parent.mkdir()
    run_file.write_text(
        "name: r\nbenchmark: fake\nagent: ../agents/agent.yaml\ntasks: {split: dev, sample: 5}\n"
        "agent_overrides: {max_turns: 50}\nharbor: {timeout_multiplier: 0.5}\n"
    )
    monkeypatch.chdir(tmp_path)
    run = load_run(run_file)
    assert run.agent == agent.resolve()
    assert run.tasks.sample == 5 and run.tasks.split == "dev"
    assert run.agent_overrides == {"max_turns": 50}
    assert run.harbor == {"timeout_multiplier": 0.5}
    assert run.env_file == (tmp_path / ".env").resolve()  # default .env is the working directory's


def test_run_name_must_be_a_safe_directory_name(tmp_path):
    path = tmp_path / "r.yaml"
    path.write_text("name: ../x\nbenchmark: fake\nagent: a.yaml\n")
    with pytest.raises(ValueError, match="name may only use"):
        load_run(path)


def test_deep_merge():
    assert deep_merge({"a": {"x": 1}, "l": [1]}, {"a": {"y": 2}, "l": [2]}) == {"a": {"x": 1, "y": 2}, "l": [2]}
