import pytest
from typer.testing import CliRunner

from evalharness.cli import app


@pytest.mark.parametrize("args", [["run"], ["profile", "check"]])
def test_yaml_syntax_error_is_a_clean_error(tmp_path, args):
    bad = tmp_path / "bad.yaml"
    bad.write_text("name: [unclosed\n")
    result = CliRunner().invoke(app, [*args, str(bad)])
    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit), f"uncaught {type(result.exception).__name__}"


def test_summary_of_a_missing_run_is_an_error(tmp_path):
    result = CliRunner().invoke(app, ["summary", str(tmp_path / "typo")])
    assert result.exit_code == 1 and isinstance(result.exception, SystemExit)
