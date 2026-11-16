"""Pull Docker images just in time, prefetch upcoming ones, remove finished ones.

The runner calls ``prefetch`` for upcoming chunks, ``wait`` before a chunk
starts, and ``release`` after it finished. Benchmarks without per-task images
(``Benchmark.task_images`` returns nothing) get no-ops.
"""

from __future__ import annotations

import subprocess
import threading
import time
from collections.abc import Callable, Iterable
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Protocol

from evalharness import EvalHarnessError

DockerCmd = Callable[[list[str]], int]


class ImageCache(Protocol):
    def prefetch(self, images: Iterable[str]) -> None: ...
    def wait(self, images: Iterable[str]) -> None: ...
    def release(self, images: Iterable[str], keep: Iterable[str] = ()) -> None: ...
    def close(self) -> None: ...


class NoImageCache:
    def prefetch(self, images: Iterable[str]) -> None:
        pass

    def wait(self, images: Iterable[str]) -> None:
        pass

    def release(self, images: Iterable[str], keep: Iterable[str] = ()) -> None:
        pass

    def close(self) -> None:
        pass


class _Docker:
    """Runs docker commands and can stop the ones still running (e.g. multi-GB pulls on Ctrl-C)."""

    def __init__(self):
        self._running: set[subprocess.Popen] = set()
        self._lock = threading.Lock()

    def __call__(self, args: list[str]) -> int:
        try:
            proc = subprocess.Popen(["docker", *args], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except FileNotFoundError:
            raise EvalHarnessError("docker not found; install Docker or set image_cache: none") from None
        with self._lock:
            self._running.add(proc)
        try:
            return proc.wait()
        finally:
            with self._lock:
                self._running.discard(proc)

    def stop_all(self) -> None:
        with self._lock:
            for proc in self._running:
                proc.terminate()


class DockerImageCache:
    def __init__(
        self,
        max_parallel_pulls: int = 2,
        docker: DockerCmd | None = None,
        log: Callable[[str], None] = lambda _: None,
    ):
        self._docker = docker or _Docker()
        self._log = log
        self._pool = ThreadPoolExecutor(max_workers=max_parallel_pulls, thread_name_prefix="pull")
        self._pulls: dict[str, Future[None]] = {}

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

    def release(self, images: Iterable[str], keep: Iterable[str] = ()) -> None:
        keep_set = set(keep)
        for image in images:
            if image in keep_set:
                continue
            self._docker(["image", "rm", image])  # best effort; in-use images stay
            self._pulls.pop(image, None)

    def close(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)
        if isinstance(self._docker, _Docker):
            self._docker.stop_all()

    def _ensure(self, image: str) -> None:
        name = _short(image)
        if self._docker(["image", "inspect", image]) == 0:
            self._log(f"image cached: {name}")
            return
        self._log(f"image pulling: {name}")
        start = time.monotonic()
        if self._docker(["pull", image]) != 0:
            self._log(f"image pull FAILED: {name}")
            raise EvalHarnessError(f"docker pull failed: {image}")
        self._log(f"image pulled: {name} ({time.monotonic() - start:.0f}s)")


def _short(image: str) -> str:
    """Tag only (e.g. the task instance id), since the registry/repo part is the same for every task."""
    _, sep, tag = image.rpartition(":")
    return tag if sep and "/" not in tag else image
