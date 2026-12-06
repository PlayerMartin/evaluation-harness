import json
import sys
from pathlib import Path

import pytest

from evalharness import EvalHarnessError
from evalharness.pi_image import BUILD_DIR, PI_IMAGE, PI_VERSION, build_pi_image, require_pi_image

FAKE_DOCKER = Path(__file__).with_name("fake_docker.py")


def fake_docker(state: Path) -> list[str]:
    state.mkdir(exist_ok=True)
    return [sys.executable, str(FAKE_DOCKER), str(state)]


def builds(state: Path) -> list[list[str]]:
    path = state / "builds.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []


def test_build_pi_image(tmp_path: Path) -> None:
    """AGENT-1, AGENT-2, PREP-14: prepare builds evalharness-pi:<version> from pi_image/; run then finds it."""
    docker = fake_docker(tmp_path)
    assert build_pi_image(docker) == f"built Pi image {PI_IMAGE}"
    assert builds(tmp_path) == [["build", "--build-arg", f"PI_VERSION={PI_VERSION}", "-t", PI_IMAGE, str(BUILD_DIR)]]
    assert require_pi_image(docker) == PI_IMAGE


def test_already_built(tmp_path: Path) -> None:
    """PREP-14: the image already exists -> prepare doesn't build it again."""
    docker = fake_docker(tmp_path)
    build_pi_image(docker)
    assert build_pi_image(docker) == f"Pi image {PI_IMAGE} already built"
    assert len(builds(tmp_path)) == 1


def test_failed_build(tmp_path: Path) -> None:
    """AGENT-2, PREP-14: a failed build (bad checksum, other Pi version) fails prepare with Docker's output."""
    docker = fake_docker(tmp_path)
    (tmp_path / "build-fails").write_text("checksum mismatch", encoding="utf-8")
    with pytest.raises(EvalHarnessError, match="checksum mismatch"):
        build_pi_image(docker)
    with pytest.raises(EvalHarnessError):
        require_pi_image(docker)


def test_not_built(tmp_path: Path) -> None:
    """AGENT-2: run fails before any trial if the image doesn't exist, saying how to build it."""
    with pytest.raises(EvalHarnessError, match="run `evalharness prepare <benchmark>` first"):
        require_pi_image(fake_docker(tmp_path))


def test_no_docker(tmp_path: Path) -> None:
    """AGENT-2: Docker missing -> a clear error, no traceback."""
    with pytest.raises(EvalHarnessError, match="doesn't run"):
        require_pi_image([str(tmp_path / "no-docker")])
