
from evalharness.core.benchmark import Benchmark, PrepareContext, PreparedDataset

TASKS = [f"task-{i:02d}" for i in range(10)]


class FakeBenchmark(Benchmark):
    name = "fake"
    description = "test double"
    default_version = "1.0"

    def prepare(self, ctx: PrepareContext) -> PreparedDataset:
        for task in TASKS:
            (ctx.cache_dir / task).mkdir(parents=True, exist_ok=True)
        groups = {t: ("a" if i % 2 else "b") for i, t in enumerate(TASKS)}
        return PreparedDataset(task_names=list(TASKS), path=ctx.cache_dir, groups=groups)

    def harbor_overrides(self):
        return {"environment": {"force_build": False}}

    def task_images(self, prepared, task_names):
        return {t: f"img/{t}" for t in task_names}


class LockedFakeBenchmark(FakeBenchmark):
    name = "fake-locked"
    agent_network = "locked"
