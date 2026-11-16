import pytest

from evalharness.core.imagecache import DockerImageCache

IMG = "ghcr.io/org/repo:instance_a"


def make(present: set[str], pull_ok: bool = True):
    calls: list[list[str]] = []
    logs: list[str] = []

    def docker(args: list[str]) -> int:
        calls.append(args)
        if args[:2] == ["image", "inspect"]:
            return 0 if args[2] in present else 1
        if args[0] == "pull":
            return 0 if pull_ok else 1
        return 0

    return DockerImageCache(docker=docker, log=logs.append), calls, logs


def test_logs_pull_progress():
    cache, calls, logs = make(present=set())
    cache.wait([IMG])
    cache.close()
    assert ["pull", IMG] in calls
    assert logs[0] == "image pulling: instance_a"
    assert logs[1].startswith("image pulled: instance_a (")


def test_logs_cached_image_without_pulling():
    cache, calls, logs = make(present={IMG})
    cache.wait([IMG])
    cache.close()
    assert not any(c[0] == "pull" for c in calls)
    assert logs == ["image cached: instance_a"]


def test_logs_failed_pull():
    cache, _, logs = make(present=set(), pull_ok=False)
    try:
        cache.wait([IMG])
    except RuntimeError:
        pass
    else:
        raise AssertionError("expected RuntimeError")
    cache.close()
    assert logs[-1] == "image pull FAILED: instance_a"


def test_failed_pull_is_retried_on_the_next_wait():
    attempts = []

    def docker(args):
        if args[0] == "pull":
            attempts.append(1)
            return 1 if len(attempts) == 1 else 0
        return 1  # not present locally

    cache = DockerImageCache(docker=docker)
    with pytest.raises(RuntimeError):
        cache.wait(["img:a"])
    cache.wait(["img:a"])
    cache.close()
    assert len(attempts) == 2


def test_missing_docker_is_a_clear_error(monkeypatch):
    monkeypatch.setenv("PATH", "/nonexistent")
    cache = DockerImageCache()
    with pytest.raises(RuntimeError, match="docker not found"):
        cache.wait(["img:a"])
    cache.close()
