import os

from evalharness.core.workspace import load_env_file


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
