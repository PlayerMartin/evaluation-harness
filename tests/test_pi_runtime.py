import json

import pytest

from evalharness.core.pi_runtime import (
    PiRuntimeError,
    mount,
    pi_package,
    require_runtime,
    runtime_dir,
)


def test_require_runtime(tmp_path):
    with pytest.raises(PiRuntimeError, match="must pin pi_version"):
        require_runtime(tmp_path, None)
    with pytest.raises(PiRuntimeError, match="evalharness runtime build 1.5.2"):
        require_runtime(tmp_path, "1.5.2")
    path = runtime_dir(tmp_path, "1.5.2")
    path.mkdir(parents=True)
    (path / "runtime.json").write_text(json.dumps({"pi_version": "1.5.2"}))
    assert require_runtime(tmp_path, "1.5.2") == path


def test_mount_is_read_only_at_fixed_target(tmp_path):
    assert mount(tmp_path) == {
        "type": "bind", "source": str(tmp_path.resolve()), "target": "/opt/pi-runtime", "read_only": True,
    }


def test_pi_package_follows_harbor_rename():
    assert pi_package("0.70.0") == "@mariozechner/pi-coding-agent"
    assert pi_package("1.5.2") == "@earendil-works/pi-coding-agent"
