import json
from pathlib import Path

import pytest

from evalharness import EvalHarnessError
from evalharness.pi_agent_dir import build_agent_dir, check_extensions
from evalharness.run_setup import Agent, Endpoint, Model, Setup

TURN_LIMIT = Path(__file__).parents[1] / "src" / "evalharness" / "extensions" / "turn_limit.ts"
TODO = Path(__file__).parents[1] / "src" / "evalharness" / "extensions" / "todo.ts"
BASH_TIMEOUT = Path(__file__).parents[1] / "src" / "evalharness" / "extensions" / "bash_timeout.ts"
PLAN_MODE = Path(__file__).parents[1] / "src" / "evalharness" / "extensions" / "plan_mode.ts"
GOAL_EVALUATOR = Path(__file__).parents[1] / "src" / "evalharness" / "extensions" / "goal_evaluator"


def make_setup(extensions: list[Path]) -> Setup:
    return Setup(
        name="t",
        dataset="deepswe",
        split="dev",
        repetitions=1,
        concurrency=1,
        endpoint=Endpoint(base_url="https://llm.example/v1", api="openai-completions", api_key_env="E_KEY"),
        model=Model(id="glm-5.3-flash", context_window=1000000, max_tokens=64000, thinking="high"),
        agent=Agent(extensions=tuple(extensions)),
    )


def symlink_or_skip(link: Path, target: Path) -> None:
    """Windows creates symlinks only with Developer Mode or admin rights."""
    try:
        link.symlink_to(target)
    except OSError as exc:
        pytest.skip(f"this OS refuses to create symlinks: {exc}")


def directory_extension(root: Path, name: str) -> Path:
    path = root / name
    path.mkdir(parents=True)
    (path / "index.ts").write_text("export default function () {}\n", encoding="utf-8")
    (path / "node_modules" / "dep").mkdir(parents=True)
    (path / "node_modules" / "dep" / "package.json").write_text("{}", encoding="utf-8")
    return path


def package_extension(root: Path, name: str) -> Path:
    path = root / name
    path.mkdir(parents=True)
    (path / "package.json").write_text(json.dumps({"pi": {"extensions": ["src/main.ts"]}}), encoding="utf-8")
    return path


def file_extension(root: Path, name: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("export default function () {}\n", encoding="utf-8")
    return path


def test_extension_loaded(tmp_path: Path) -> None:
    """AGENT-3, AGENT-7, AGENT-9: each extension is copied as is to extensions/<basename>; the dir holds only that."""
    extensions = [
        directory_extension(tmp_path, "ext/tools"),
        package_extension(tmp_path, "ext/pkg"),
        file_extension(tmp_path, "ext/single.ts"),
    ]
    setup = make_setup(extensions)
    check_extensions(setup)
    dest = tmp_path / "run" / "pi-agent"
    build_agent_dir(setup, dest)
    assert sorted(p.name for p in dest.iterdir()) == ["extensions", "models.json", "settings.json"]
    assert sorted(p.name for p in (dest / "extensions").iterdir()) == ["pkg", "single.ts", "tools"]
    assert (dest / "extensions" / "tools" / "node_modules" / "dep" / "package.json").is_file()


def test_symlinks_followed(tmp_path: Path) -> None:
    """AGENT-9: a node_modules package linked from outside the extension is copied as real files."""
    library = tmp_path / "code" / "my-lib"
    library.mkdir(parents=True)
    (library / "index.js").write_text("module.exports = 1;\n", encoding="utf-8")
    extension = directory_extension(tmp_path, "ext/tools")
    symlink_or_skip(extension / "node_modules" / "my-lib", library)
    dest = tmp_path / "pi-agent"
    build_agent_dir(make_setup([extension]), dest)
    copied = dest / "extensions" / "tools" / "node_modules" / "my-lib"
    assert not copied.is_symlink()
    assert (copied / "index.js").read_text(encoding="utf-8") == "module.exports = 1;\n"


def test_broken_symlink(tmp_path: Path) -> None:
    """AGENT-9: a symlink to nothing fails, naming the extension."""
    extension = directory_extension(tmp_path, "ext/tools")
    symlink_or_skip(extension / "node_modules" / "gone", tmp_path / "missing")
    with pytest.raises(EvalHarnessError, match="extension .*tools: can't copy it"):
        build_agent_dir(make_setup([extension]), tmp_path / "pi-agent")


def test_models_and_settings(tmp_path: Path) -> None:
    """AGENT-3, SETUP-7, SETUP-8: provider `endpoint`, key as an env reference, reasoning on, no thinking budget, retry budget."""
    dest = tmp_path / "pi-agent"
    build_agent_dir(make_setup([]), dest)
    models = json.loads((dest / "models.json").read_text(encoding="utf-8"))
    assert models == {
        "providers": {
            "endpoint": {
                "baseUrl": "https://llm.example/v1",
                "apiKey": "$E_KEY",
                "api": "openai-completions",
                "models": [
                    {
                        "id": "glm-5.3-flash",
                        "contextWindow": 1000000,
                        "maxTokens": 64000,
                        "reasoning": True,
                        "thinkingLevelMap": {
                            "off": "none",
                            "minimal": None,
                            "medium": None,
                            "xhigh": "xhigh",
                            "max": "max",
                        },
                    }
                ],
            }
        }
    }
    settings = json.loads((dest / "settings.json").read_text(encoding="utf-8"))
    assert settings == {
        "defaultProvider": "endpoint",
        "defaultModel": "glm-5.3-flash",
        "defaultThinkingLevel": "high",
        "retry": {"maxRetries": 10, "baseDelayMs": 2000, "maxAgentDelayMs": 60000},
    }
    assert list((dest / "extensions").iterdir()) == []


def test_turn_limit(tmp_path: Path) -> None:
    """AGENT-10: the built-in turn limit is listed like any extension -> copied as is, 100 turns, one last-turn notice
    after turn 99 that never forces a turn, no other prompt text; Rate limited: error replies are not counted.
    Turn limit / Done before the limit run in real Pi only (manual smoke test)."""
    setup = make_setup([TURN_LIMIT])
    check_extensions(setup)
    dest = tmp_path / "pi-agent"
    build_agent_dir(setup, dest)
    source = (dest / "extensions" / "turn_limit.ts").read_text(encoding="utf-8")
    assert source == TURN_LIMIT.read_text(encoding="utf-8")
    assert "const MAX_TURNS = 100;" in source and "ctx.abort()" in source
    assert 'stopReason === "error"' in source  # Rate limited: a failed request is no turn
    assert "turns === MAX_TURNS - 1" in source and source.count('type: "custom_message"') == 1
    assert "continue:" not in source  # Done before the limit: the notice forces no turn
    assert "systemPrompt" not in source and "sendMessage" not in source


def test_todo_tool(tmp_path: Path) -> None:
    """TODO-1..3: the built-in todo tool is listed like any extension -> copied as is; one tool `todo_write` taking the
    complete list, no state, the list in `details.todos`, fixed prompt text only, no messages, never starts a turn.
    Todo tool (the model's call and its result) runs in real Pi only (manual smoke test)."""
    setup = make_setup([TODO])
    check_extensions(setup)
    dest = tmp_path / "pi-agent"
    build_agent_dir(setup, dest)
    source = (dest / "extensions" / "todo.ts").read_text(encoding="utf-8")
    assert source == TODO.read_text(encoding="utf-8")
    assert source.count("pi.registerTool(") == 1 and 'name: "todo_write"' in source
    assert 'enum: ["pending", "in_progress", "completed"]' in source and 'required: ["todos"]' in source
    assert "Todo list (${completed}/${todos.length} completed):" in source and "Todo list cleared." in source
    assert source.count("details: { todos }") == 2
    assert "import " not in source  # AGENT-9: self-contained, nothing to resolve in the container
    assert "pi.on(" not in source and "sendMessage" not in source and "systemPrompt" not in source


def test_name_clash(tmp_path: Path) -> None:
    """AGENT-8: extensions a/tools and b/tools.ts -> fails, naming the clash."""
    setup = make_setup([directory_extension(tmp_path, "a/tools"), file_extension(tmp_path, "b/tools.ts")])
    with pytest.raises(EvalHarnessError, match="have the same name 'tools'"):
        check_extensions(setup)


@pytest.mark.parametrize(
    ("make", "expected"),
    [
        (lambda root: root / "missing", "not found"),
        (lambda root: file_extension(root, "x.js"), "must be a .ts file"),
        (lambda root: (root / "empty").mkdir() or root / "empty", "needs index.ts or a package.json"),
    ],
)
def test_invalid_extension(tmp_path: Path, make, expected: str) -> None:  # noqa: ANN001
    """AGENT-7, AGENT-8: every path exists and is something Pi's discovery loads."""
    with pytest.raises(EvalHarnessError, match=expected):
        check_extensions(make_setup([make(tmp_path)]))


def test_bash_timeout(tmp_path: Path) -> None:
    """AGENT-17: the built-in bash timeout is listed like any extension -> copied as is; only a bash call without a
    timeout gets 600 s; no prompt text, no messages, no turns. Bash timeout runs in real Pi only (manual smoke test)."""
    setup = make_setup([BASH_TIMEOUT])
    check_extensions(setup)
    dest = tmp_path / "pi-agent"
    build_agent_dir(setup, dest)
    source = (dest / "extensions" / "bash_timeout.ts").read_text(encoding="utf-8")
    assert source == BASH_TIMEOUT.read_text(encoding="utf-8")
    assert "const DEFAULT_TIMEOUT_SEC = 600;" in source and 'pi.on("tool_call"' in source
    assert 'toolName !== "bash"' in source and "timeout === undefined" in source
    assert "import " not in source and "sendMessage" not in source and "systemPrompt" not in source


def test_plan_mode(tmp_path: Path) -> None:
    """PLAN-1..4, 6: the built-in plan mode is listed like any extension -> copied as is; 40 planning turns, no `edit`
    and `write` while planning, changes put back after a bash call, the plan saved in the attempt's agent dir, only
    Node's own modules imported.
    Plan submitted / No plan run in real Pi only (manual smoke test)."""
    setup = make_setup([PLAN_MODE])
    check_extensions(setup)
    dest = tmp_path / "pi-agent"
    build_agent_dir(setup, dest)
    source = (dest / "extensions" / "plan_mode.ts").read_text(encoding="utf-8")
    assert source == PLAN_MODE.read_text(encoding="utf-8")
    assert "const PLAN_TURNS = 40;" in source and 'name: "submit_plan"' in source
    assert 'required: ["requirements", "steps", "test"]' in source
    assert 'name !== "edit" && name !== "write"' in source and "restore(tree, index)" in source
    assert "{ recursive: true, force: true }" in source and 'stopReason === "length"' in source
    assert 'LOGS_DIR = "/logs/agent"' in source and 'join(LOGS_DIR, "plan.md")' in source
    assert source.count("import ") == source.count('from "node:')  # AGENT-9


def test_goal_evaluator(tmp_path: Path) -> None:
    """GOAL-1..5: the built-in goal evaluator is listed like any extension -> copied with its session part; at most 3
    evaluations of 20 turns, at most 3 problems, its sessions apart from the agent's, both sides refused the harness's
    files, only Node's own modules imported.
    Not done / Nothing left behind / Harness files / No verdict run in real Pi only (manual smoke test)."""
    setup = make_setup([GOAL_EVALUATOR])
    check_extensions(setup)
    dest = tmp_path / "pi-agent"
    build_agent_dir(setup, dest)
    copied = dest / "extensions" / "goal_evaluator"
    source = (copied / "index.ts").read_text(encoding="utf-8")
    session = (copied / "evaluator_session.ts").read_text(encoding="utf-8")
    assert "const MAX_ROUNDS = 3;" in source and 'SESSIONS_DIR = "/logs/agent/evaluator"' in source
    assert "`change-${rounds}.diff`" in source and "`verdict-${rounds}.json`" in source
    assert "extensions/goal_evaluator/evaluator_session.ts" in source and '"--no-extensions"' in source
    assert "const MAX_TURNS = 20;" in session and "maxItems: 3" in session and 'name: "submit_verdict"' in session
    assert "const HALFWAY_TURNS = Math.floor(MAX_TURNS / 2);" in session and "turns !== MAX_TURNS - 1" in session
    for text in (source, session):
        assert r"const PRIVATE = /\/logs\/agent|\/opt\/goal-evaluator/;" in text  # GOAL-3
        assert "PRIVATE.test(event.input.command ?? event.input.path" in text and "block: true" in text
        assert text.count("import ") == text.count('from "node:')  # AGENT-9
