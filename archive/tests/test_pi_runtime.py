import json

import pytest

from evalharness import pi_runtime
from evalharness.pi_runtime import (
    NODE_VERSION,
    PiRuntimeError,
    ensure_runtime,
    mount,
    pi_package,
    require_runtime,
    runtime_dir,
)


def test_require_runtime(tmp_path):
    with pytest.raises(PiRuntimeError, match="evalharness runtime build 1.5.2"):
        require_runtime(tmp_path, "1.5.2")
    path = runtime_dir(tmp_path, "1.5.2")
    path.mkdir(parents=True)
    (path / "runtime.json").write_text(json.dumps({"pi_version": "1.5.2", "node_version": NODE_VERSION}))
    assert require_runtime(tmp_path, "1.5.2") == path


def test_require_runtime_rejects_other_node(tmp_path):
    path = runtime_dir(tmp_path, "1.5.2")
    path.mkdir(parents=True)
    (path / "runtime.json").write_text(json.dumps({"pi_version": "1.5.2", "node_version": "v22.1.0"}))
    with pytest.raises(PiRuntimeError, match="built with Node v22.1.0.*--force"):
        require_runtime(tmp_path, "1.5.2")


def test_pinned_node_is_22():
    assert NODE_VERSION.startswith("v22.")


def test_mount_is_read_only_at_fixed_target(tmp_path):
    assert mount(tmp_path) == {
        "type": "bind",
        "source": str(tmp_path.resolve()),
        "target": "/opt/pi-runtime",
        "read_only": True,
    }


def test_pi_package_follows_the_npm_rename():
    assert pi_package("0.70.0") == "@mariozechner/pi-coding-agent"
    assert pi_package("1.5.2") == "@earendil-works/pi-coding-agent"


@pytest.mark.parametrize("version", ["latest", "../x", "1.5/2"])
def test_invalid_versions_are_rejected(tmp_path, version):
    with pytest.raises(PiRuntimeError):
        runtime_dir(tmp_path, version)
    with pytest.raises(PiRuntimeError):
        pi_package("latest")


def test_ensure_runtime_builds_only_when_needed(tmp_path, monkeypatch):
    built = []
    monkeypatch.setattr(pi_runtime, "build_runtime", lambda root, v, force, log: built.append((v, force)) or "new")
    assert ensure_runtime(tmp_path, "1.5.2", log=lambda _: None) == "new"
    assert built == [("1.5.2", True)]
    path = runtime_dir(tmp_path, "1.5.2")
    path.mkdir(parents=True)
    (path / "runtime.json").write_text(json.dumps({"pi_version": "1.5.2", "node_version": NODE_VERSION}))
    assert ensure_runtime(tmp_path, "1.5.2", log=lambda _: None) == path and len(built) == 1
