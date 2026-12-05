import json

import pytest
from helpers import write_agent

from evalharness import pi_dir
from evalharness.config import ConfigError, load_agent


def build(tmp_path, **agent):
    dest = tmp_path / "out"
    pi_dir.build(load_agent(write_agent(tmp_path, **agent)), dest)
    return dest


def test_models_json_describes_the_endpoint_model(tmp_path):
    dest = build(tmp_path, thinking="max")
    models = json.loads((dest / "models.json").read_text())
    assert models == {
        "providers": {
            "ep": {
                "baseUrl": "https://llm.example.org/v1",
                "apiKey": "$TEST_API_KEY",  # Pi reads the key from the environment, never the file
                "api": "openai-completions",
                "models": [
                    {
                        "id": "glm",
                        "contextWindow": 1048576,
                        "maxTokens": 64000,
                        "reasoning": True,
                        "thinkingLevelMap": {"max": "max"},
                        "compat": {"thinkingTokenBudgetField": "thinking_token_budget"},
                    }
                ],
            }
        }
    }


def test_extensions_and_turn_limit_are_pi_discoverable(tmp_path):
    dest = build(tmp_path, max_turns=7)
    assert (dest / "extensions" / "plan-first" / "index.ts").is_file()
    turn_limit = (dest / "extensions" / pi_dir.TURN_LIMIT_NAME / "index.ts").read_text()
    assert "const MAX_TURNS = 7;" in turn_limit and "ctx.abort()" in turn_limit
    assert "systemPrompt" not in turn_limit  # the limit adds nothing to the prompt


def test_no_turn_limit_without_max_turns(tmp_path):
    dest = build(tmp_path, max_turns=None)
    assert not (dest / "extensions" / pi_dir.TURN_LIMIT_NAME).exists()


def test_single_file_extension_and_package_manifest(tmp_path):
    (tmp_path / "agents" / "solo.ts").parent.mkdir(parents=True)
    (tmp_path / "agents" / "solo.ts").write_text("export default function () {}\n")
    pkg = tmp_path / "agents" / "pkg"
    (pkg / "src").mkdir(parents=True)
    (pkg / "src" / "main.ts").write_text("export default function () {}\n")
    (pkg / "package.json").write_text(json.dumps({"pi": {"extensions": ["./src/main.ts"]}}))
    dest = build(tmp_path, extensions=["./solo.ts", "./pkg/"])
    assert (dest / "extensions" / "solo.ts").is_file()
    assert (dest / "extensions" / "pkg" / "src" / "main.ts").is_file()


@pytest.mark.parametrize(
    ("setup", "message"),
    [
        (lambda ext: (ext / "index.ts").unlink() or (ext / "plan.ts").write_text(""), "won't load"),
        (lambda ext: (ext / "package.json").write_text('{"dependencies": {"left-pad": "1"}}'), "left-pad"),
        (lambda ext: (ext / "package.json").write_text('{"pi": {"extensions": ["../x.ts"]}}'), "outside"),
    ],
)
def test_extensions_pi_would_not_load_are_rejected(tmp_path, setup, message):
    path = write_agent(tmp_path)
    setup(tmp_path / "agents" / "extensions" / "plan-first")
    with pytest.raises(ConfigError, match=message):
        pi_dir.build(load_agent(path), tmp_path / "out")


def test_installed_dependencies_are_accepted(tmp_path):
    path = write_agent(tmp_path)
    ext = tmp_path / "agents" / "extensions" / "plan-first"
    (ext / "package.json").write_text('{"dependencies": {"left-pad": "1"}}')
    (ext / "node_modules" / "left-pad").mkdir(parents=True)
    (ext / "node_modules" / "left-pad" / "package.json").write_text("{}")
    pi_dir.build(load_agent(path), tmp_path / "out")
    assert (tmp_path / "out" / "extensions" / "plan-first" / "node_modules" / "left-pad").is_dir()


def test_duplicate_extension_names_are_rejected(tmp_path):
    with pytest.raises(ConfigError, match="named 'plan-first'"):
        build(tmp_path, extensions=["./extensions/plan-first/", "./extensions/plan-first/"])


def test_pi_dir_content_is_copied_but_risky_files_are_rejected(tmp_path):
    extra = tmp_path / "agents" / "extra"
    (extra / "skills" / "s").mkdir(parents=True)
    (extra / "skills" / "s" / "SKILL.md").write_text("skill")
    (extra / "APPEND_SYSTEM.md").write_text("be brief")
    (extra / "settings.json").write_text('{"compaction": {"enabled": false}}')
    dest = build(tmp_path, pi_dir="./extra")
    assert (dest / "skills" / "s" / "SKILL.md").is_file() and (dest / "APPEND_SYSTEM.md").is_file()
    assert json.loads((dest / "settings.json").read_text()) == {"compaction": {"enabled": False}}

    (extra / "settings.json").write_text('{"packages": ["npm:x"]}')
    with pytest.raises(ConfigError, match="packages"):
        build(tmp_path, pi_dir="./extra")
    (extra / "settings.json").unlink()
    (extra / "mcp.json").write_text("{}")
    with pytest.raises(ConfigError, match="mcp.json"):
        build(tmp_path, pi_dir="./extra")
