import threading
import time

from evalharness.pool import TrialJob, plan_jobs, run_all
from evalharness.tasks import TaskInfo


class FakeImages:
    def __init__(self):
        self.events: list[tuple[str, tuple[str, ...]]] = []
        self.lock = threading.Lock()

    def _record(self, kind, images):
        with self.lock:
            self.events.append((kind, tuple(images)))

    def prefetch(self, images):
        self._record("prefetch", images)

    def wait(self, images):
        self._record("wait", images)

    def release(self, images):
        self._record("release", images)

    def close(self):
        self._record("close", ())


def tasks(n=3):
    return [TaskInfo(name=f"t{i}", path=f"/tasks/t{i}", images=[f"img/t{i}"]) for i in range(n)]


def test_jobs_are_task_major():
    assert [j.name for j in plan_jobs(tasks(2), 2)] == ["t0__0", "t0__1", "t1__0", "t1__1"]


def test_concurrency_is_bounded_and_every_job_runs():
    running, peak, seen = [0], [0], []
    lock = threading.Lock()

    def run_one(job: TrialJob):
        with lock:
            running[0] += 1
            peak[0] = max(peak[0], running[0])
        time.sleep(0.02)
        with lock:
            running[0] -= 1
            seen.append(job.name)

    run_all(plan_jobs(tasks(4), 2), run_one, concurrency=3, log=lambda _: None)
    assert len(seen) == 8 and peak[0] <= 3


def test_images_are_prefetched_and_released_after_the_tasks_last_attempt():
    images = FakeImages()
    run_all(plan_jobs(tasks(3), 2), lambda job: None, concurrency=1, images=images, prefetch=1, log=lambda _: None)
    assert images.events[:3] == [("prefetch", ("img/t1",)), ("wait", ("img/t0",)), ("prefetch", ("img/t1",))]
    releases = [e for e in images.events if e[0] == "release"]
    assert releases == [("release", ("img/t0",)), ("release", ("img/t1",)), ("release", ("img/t2",))]
    # t0's image goes only after both of its attempts.
    kinds = [e for e in images.events if e[0] in ("wait", "release") and "img/t0" in e[1]]
    assert kinds == [("wait", ("img/t0",)), ("wait", ("img/t0",)), ("release", ("img/t0",))]
    assert images.events[-1] == ("close", ())


def test_a_failing_trial_does_not_stop_the_others():
    logs = []

    def run_one(job):
        if job.name == "t1__0":
            raise RuntimeError("docker pull failed")

    run_all(plan_jobs(tasks(3), 1), run_one, concurrency=2, log=logs.append)
    assert sum("finished" in line for line in logs) == 3
    assert any("t1__0: FAILED: docker pull failed" in line for line in logs)


def test_a_shared_image_stays_until_its_last_task_is_done():
    shared = [
        TaskInfo(name="a", path="/a", images=["img/a", "img/common"]),
        TaskInfo(name="b", path="/b", images=["img/common"]),
    ]
    images = FakeImages()
    run_all(plan_jobs(shared, 1), lambda job: None, concurrency=1, images=images, log=lambda _: None)
    assert [e for e in images.events if e[0] == "release"] == [("release", ("img/a",)), ("release", ("img/common",))]
