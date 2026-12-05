"""Pull task images just in time, prefetch upcoming ones, remove finished ones that weren't there before."""

from __future__ import annotations

import subprocess
import time
from collections.abc import Callable, Iterable
from concurrent.futures import Future, ThreadPoolExecutor

from evalharness import EvalHarnessError

DockerCmd = Callable[[list[str]], int]


def _docker(args: list[str]) -> int:
    # Ctrl-C reaches a running `docker pull` through the terminal's process group, which cancels it.
    try:
        return subprocess.run(["docker", *args], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode
    except FileNotFoundError:
        raise EvalHarnessError("docker not found; install Docker") from None


class DockerImageCache:
    def __init__(
        self,
        max_parallel_pulls: int = 2,
        docker: DockerCmd | None = None,
        log: Callable[[str], None] = lambda _: None,
    ):
        self._docker = docker or _docker
        self._log = log
        self._pool = ThreadPoolExecutor(max_workers=max_parallel_pulls, thread_name_prefix="pull")
        self._pulls: dict[str, Future[None]] = {}
        self._preexisting: set[str] = set()  # found locally before we pulled them: never removed

    def prefetch(self, images: Iterable[str]) -> None:
        for image in images:
            if image not in self._pulls:
                self._pulls[image] = self._pool.submit(self._ensure, image)

    def wait(self, images: Iterable[str]) -> None:
        images = list(images)
        self.prefetch(images)
        for image in images:
            try:
                self._pulls[image].result()
            except BaseException:
                self._pulls.pop(image, None)  # let a later wait() try again
                raise

    def release(self, images: Iterable[str]) -> None:
        for image in images:
            if image in self._preexisting:
                continue
            self._docker(["image", "rm", image])  # best effort; in-use images stay
            self._pulls.pop(image, None)

    def close(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)

    def _ensure(self, image: str) -> None:
        name = _short(image)
        if self._docker(["image", "inspect", image]) == 0:
            self._log(f"image cached: {name}")
            self._preexisting.add(image)
            return
        self._log(f"image pulling: {name}")
        start = time.monotonic()
        if self._docker(["pull", image]) != 0:
            self._log(f"image pull FAILED: {name}")
            raise EvalHarnessError(f"docker pull failed: {image}")
        self._log(f"image pulled: {name} ({time.monotonic() - start:.0f}s)")


def _short(image: str) -> str:
    """repo:tag without the registry and digest, e.g. swe-bench_pro-v2:instance_x or pandas-1:baseline."""
    return image.split("@")[0].rsplit("/", 1)[-1]
