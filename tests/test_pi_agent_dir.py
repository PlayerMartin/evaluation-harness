import json
from pathlib import Path

import pytest
from setup_helper import make_setup

from evalharness import EvalHarnessError
from evalharness.extension import Extension
from evalharness.pi_agent_dir import build_agent_dir, check_extensions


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
    check_extensions(setup, ())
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


def test_name_clash(tmp_path: Path) -> None:
    """AGENT-8: extensions a/tools and b/tools.ts -> fails, naming the clash."""
    setup = make_setup([directory_extension(tmp_path, "a/tools"), file_extension(tmp_path, "b/tools.ts")])
    with pytest.raises(EvalHarnessError, match="have the same name 'tools'"):
        check_extensions(setup, ())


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
        check_extensions(make_setup([make(tmp_path)]), ())


def test_only_the_pi_part(tmp_path: Path) -> None:
    """AGENT-18 Only the Pi part: listed by their folders -> each pi-extension/ is copied under its folder's name."""
    for name in ("one", "two"):
        directory_extension(tmp_path / name, "pi-extension")
        (tmp_path / name / "index.py").write_text("", encoding="utf-8")
    setup = make_setup([tmp_path / "one", tmp_path / "two"])
    check_extensions(setup, ())
    build_agent_dir(setup, tmp_path / "pi-agent")
    copied = tmp_path / "pi-agent" / "extensions"
    assert sorted(p.relative_to(copied).as_posix() for p in copied.glob("*/*")) == [
        "one/index.ts",
        "one/node_modules",
        "two/index.ts",
        "two/node_modules",
    ]


@pytest.mark.parametrize(
    ("listed", "features", "expected"),
    [
        (True, {"tools": True}, None),
        (False, {}, None),
        (False, {"tools": False}, None),
        (True, {}, "tools: needs both"),
        (True, {"tools": False}, "tools: needs both"),
        (False, {"tools": True}, "tools: needs both"),
        (False, {"toosl": True}, "agent.features.toosl: no such feature"),
        (False, {"plain": True}, "agent.features.plain: no such feature"),
    ],
)
def test_features(tmp_path: Path, listed: bool, features: dict[str, bool], expected: str | None) -> None:
    """SETUP-11 List and key: an extension that needs preparation takes both; a key nothing uses is an error."""
    known = (Extension(name="tools", needs_preparation=True), Extension(name="plain"))
    setup = make_setup([directory_extension(tmp_path, "tools")] if listed else [], features)
    if expected is None:
        check_extensions(setup, known)
    else:
        with pytest.raises(EvalHarnessError, match=expected):
            check_extensions(setup, known)
