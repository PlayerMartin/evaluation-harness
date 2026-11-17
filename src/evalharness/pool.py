"""Run trials a fixed number at a time, task by task, pulling images ahead and removing them when done."""

from __future__ import annotations

import threading
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from evalharness.images import DockerImageCache
from evalharness.tasks import TaskInfo

Log = Callable[[str], None]


@dataclass(frozen=True)
class TrialJob:
    task: TaskInfo
    attempt: int

    @property
    def name(self) -> str:
        return f"{self.task.name}__{self.attempt}"


def plan_jobs(tasks: list[TaskInfo], attempts: int) -> list[TrialJob]:
    """Task-major, so all attempts of a task share its image and the image can go right after."""
    return [TrialJob(task, k) for task in tasks for k in range(attempts)]


def run_all(
    jobs: list[TrialJob],
    run_one: Callable[[TrialJob], None],
    *,
    concurrency: int,
    images: DockerImageCache | None = None,
    prefetch: int = 1,
    log: Log = print,
) -> None:
    """Runs every job. One that raises is logged; its trial has no result and becomes an error row."""
    order = list(dict.fromkeys(j.task.name for j in jobs))  # tasks in run order, for prefetching
    images_of = {j.task.name: j.task.images for j in jobs}
    remaining = Counter(i for j in jobs for i in j.task.images)  # unfinished trials per image (tasks may share)
    lock = threading.Lock()
    done = [0]

    def work(job: TrialJob) -> None:
        try:
            if images and job.task.images:
                position = order.index(job.task.name)
                images.prefetch([i for t in order[position + 1 : position + 1 + prefetch] for i in images_of[t]])
                images.wait(job.task.images)
            run_one(job)
        except Exception as exc:  # noqa: BLE001 - one broken trial must not stop the run
            log(f"{job.name}: FAILED: {exc}")
        finally:
            with lock:
                remaining.subtract(job.task.images)
                unused = [i for i in job.task.images if remaining[i] == 0]
                done[0] += 1
                log(f"[{done[0]}/{len(jobs)}] {job.name} finished")
            if images and unused:
                images.release(unused)

    executor = ThreadPoolExecutor(max_workers=concurrency, thread_name_prefix="trial")
    try:
        # FIFO submission keeps the task-major order; at most `concurrency` trials run at once.
        for future in [executor.submit(work, job) for job in jobs]:
            future.result()
    except KeyboardInterrupt:
        log("interrupted: cancelling queued trials (running ones get Ctrl-C from the terminal)")
        executor.shutdown(wait=False, cancel_futures=True)
        raise
    finally:
        executor.shutdown(wait=True, cancel_futures=True)
        if images:
            images.close()
