"""Pull Docker images just in time, prefetch upcoming ones, remove finished ones.

The runner calls ``prefetch`` for upcoming chunks, ``wait`` before a chunk
starts, and ``release`` after it finished. Benchmarks without per-task images
(``Benchmark.task_images`` returns nothing) get no-ops.
"""

from __future__ import annotations

import subprocess
from collections.abc import Callable, Iterable
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Protocol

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


def _docker(args: list[str]) -> int:
    return subprocess.run(["docker", *args], check=False, capture_output=True).returncode


class DockerImageCache:
    def __init__(self, max_parallel_pulls: int = 2, docker: DockerCmd = _docker):
        self._docker = docker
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
            self._pulls[image].result()

    def release(self, images: Iterable[str], keep: Iterable[str] = ()) -> None:
        keep_set = set(keep)
        for image in images:
            if image in keep_set:
                continue
            self._docker(["image", "rm", image])  # best effort; in-use images stay
            self._pulls.pop(image, None)

    def close(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)

    def _ensure(self, image: str) -> None:
        if self._docker(["image", "inspect", image]) == 0:
            return
        if self._docker(["pull", image]) != 0:
            raise RuntimeError(f"docker pull failed: {image}")
