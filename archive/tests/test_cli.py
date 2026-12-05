import typer
from helpers import fake_benchmark, fake_runtime, write_agent
from typer.testing import CliRunner

from evalharness import run as run_module
from evalharness.cli import app


def test_run_is_the_only_command():
    assert list(typer.main.get_command(app).commands) == ["run"]


def test_yaml_syntax_error_is_a_clean_error(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("name: [unclosed\n")
    result = CliRunner().invoke(app, ["run", str(bad)])
    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit), f"uncaught {type(result.exception).__name__}"


def test_dry_run_writes_the_run_files(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    write_agent(tmp_path)
    fake_runtime(tmp_path)
    monkeypatch.setitem(run_module.get_benchmark.__defaults__[0], "fake", fake_benchmark())
    (tmp_path / "r.yaml").write_text("name: r\nbenchmark: fake\nagent: agents/agent.yaml\ntasks: {split: all}\n")
    result = CliRunner().invoke(app, ["run", "r.yaml", "--dry-run"])
    assert result.exit_code == 0, result.output
    assert "[dry-run]" in result.output and len(list((tmp_path / "runs").glob("r-*/config.yaml"))) == 1
