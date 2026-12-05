import hashlib
import io
import tarfile
from pathlib import Path

import pytest

from evalharness import EvalHarnessError
from evalharness.pi_build import NODE_PLATFORM, NODE_VERSION, PI_VERSION, build_pi, is_built, pi_dir, require_pi

# The fake unpacked Node: `node <script> args` just runs the script.
FAKE_NODE = '#!/bin/sh\nexec "$@"\n'
# A fake `npm-cli.js install -g --prefix DIR --ignore-scripts PKG`: installs a `pi` printing its version.
FAKE_NPM = """#!/bin/bash
mkdir -p "$4/bin"
printf '#!/bin/sh\\necho {pi_version}\\n' > "$4/bin/pi"
chmod +x "$4/bin/pi"
"""


def fake_node_dist(root: Path, pi_version: str = PI_VERSION, corrupt: bool = False) -> str:
    """A local copy of nodejs.org/dist/<version>/ with a fake Node and npm; returns its file:// URL."""
    release = root / "dist" / NODE_VERSION
    release.mkdir(parents=True)
    name = f"node-{NODE_VERSION}-{NODE_PLATFORM}"
    archive = release / f"{name}.tar.xz"
    files = [("bin/node", FAKE_NODE), ("lib/node_modules/npm/bin/npm-cli.js", FAKE_NPM.format(pi_version=pi_version))]
    with tarfile.open(archive, "w:xz") as tar:
        for path, text in files:
            data = text.encode()
            info = tarfile.TarInfo(f"{name}/{path}")
            info.size, info.mode = len(data), 0o755
            tar.addfile(info, io.BytesIO(data))
    digest = hashlib.sha256(b"corrupt" if corrupt else archive.read_bytes()).hexdigest()
    (release / "SHASUMS256.txt").write_text(f"{digest}  {name}.tar.xz\n", encoding="utf-8")
    return (root / "dist").as_uri()


def test_build_pi(tmp_path: Path) -> None:
    """AGENT-1, AGENT-2, PREP-14: Node and Pi in .cache/pi-runtime/<version>/, no host Node needed; run finds it."""
    cache = tmp_path / ".cache"
    summary = build_pi(cache, node_dist=fake_node_dist(tmp_path))
    assert summary == f"built Pi {PI_VERSION} with Node {NODE_VERSION} in {pi_dir(cache)}"
    assert require_pi(cache) == pi_dir(cache)
    assert (pi_dir(cache) / "bin" / "node").is_file()
    assert sorted(p.name for p in (cache / "pi-runtime").iterdir()) == [PI_VERSION]  # no staging left


def test_already_built(tmp_path: Path) -> None:
    """PREP-14: Pi already built -> prepare skips the build (an unreachable download source isn't touched)."""
    cache = tmp_path / ".cache"
    build_pi(cache, node_dist=fake_node_dist(tmp_path))
    summary = build_pi(cache, node_dist=(tmp_path / "nowhere").as_uri())
    assert summary == f"Pi {PI_VERSION} already built in {pi_dir(cache)}"


def test_incomplete_build_replaced(tmp_path: Path) -> None:
    """PREP-14: a version dir without bin/pi is not a build -> built again, replacing it."""
    cache = tmp_path / ".cache"
    pi_dir(cache).mkdir(parents=True)
    (pi_dir(cache) / "stale").write_text("old", encoding="utf-8")
    build_pi(cache, node_dist=fake_node_dist(tmp_path))
    assert not (pi_dir(cache) / "stale").exists()
    assert require_pi(cache) == pi_dir(cache)


@pytest.mark.parametrize(
    ("dist_options", "expected"),
    [({"corrupt": True}, "checksum mismatch"), ({"pi_version": "9.9.9"}, f"expected {PI_VERSION}")],
)
def test_failed_build(tmp_path: Path, dist_options: dict[str, bool | str], expected: str) -> None:
    """AGENT-1, AGENT-2, PREP-14: a bad download or another Pi version fails and leaves nothing behind."""
    cache = tmp_path / ".cache"
    with pytest.raises(EvalHarnessError, match=expected):
        build_pi(cache, node_dist=fake_node_dist(tmp_path, **dist_options))  # pyright: ignore[reportArgumentType]
    assert list((cache / "pi-runtime").iterdir()) == []
    assert not is_built(cache)


def test_not_built(tmp_path: Path) -> None:
    """AGENT-2: run fails before any trial if Pi isn't built, saying how to build it."""
    with pytest.raises(EvalHarnessError, match="run `evalharness prepare <benchmark>` first"):
        require_pi(tmp_path / ".cache")
