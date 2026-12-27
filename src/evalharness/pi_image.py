"""The Pi image `evalharness-pi:<version>`: Node + the pinned Pi, built by `prepare`, mounted into trials (AGENT-2)."""

from pathlib import Path

from evalharness import EvalHarnessError
from evalharness.docker_image import build_image, image_exists

PI_VERSION = "1.5.2"  # AGENT-1
PI_IMAGE = f"evalharness-pi:{PI_VERSION}"
BUILD_DIR = Path(__file__).with_name("pi_image")


def require_pi_image(docker: list[str]) -> str:
    """AGENT-2: `run` fails before any trial if the image doesn't exist."""
    if not image_exists(docker, PI_IMAGE):
        raise EvalHarnessError(f"Docker image {PI_IMAGE} doesn't exist; run `evalharness prepare <benchmark>` first")
    return PI_IMAGE


def build_pi_image(docker: list[str]) -> str:
    """PREP-14: build the image unless it exists. Returns a one-line summary."""
    if image_exists(docker, PI_IMAGE):
        return f"Pi image {PI_IMAGE} already built"
    build_image(docker, PI_IMAGE, BUILD_DIR, f"PI_VERSION={PI_VERSION}")
    return f"built Pi image {PI_IMAGE}"
