from dataclasses import replace

import pytest

from evalharness.benchmarks import get_benchmark
from evalharness.benchmarks import terminal_bench as tb
from evalharness.tasks import prepare, select

# name -> (category, gpus)
TASKS = {
    "build-kernel": ("Software", 0),
    "fold-protein": ("Science", 0),
    "jax-speedrun-gpu": ("ML", 1),
    "no-category": (None, 0),
}

TASK_TOML = """[task]
name = "terminal-bench/{name}"
{metadata}
[agent]
timeout_sec = 28800.0

[verifier]
environment_mode = "separate"

[verifier.environment]
docker_image = "harborframework/terminal-bench:{name}-verifier@sha256:def"

[environment]
gpus = {gpus}
docker_image = "harborframework/terminal-bench:{name}-environment@sha256:abc"
"""


@pytest.fixture
def bench(monkeypatch):
    def download(dataset, dest):
        root = dest / "terminal-bench"
        for name, (category, gpus) in TASKS.items():
            task_dir = root / name
            task_dir.mkdir(parents=True)
            metadata = f'[metadata]\ncategory = "{category}"\n' if category else ""
            (task_dir / "task.toml").write_text(TASK_TOML.format(name=name, metadata=metadata, gpus=gpus))
            (task_dir / "instruction.md").write_text("do it")
            if name == "build-kernel":
                (task_dir / "environment").mkdir()
                (task_dir / "environment" / "docker-compose.yaml").write_text(
                    "services:\n  main: {build: .}\n  api:\n    image: harborframework/terminal-bench:api@sha256:ccc\n"
                )
        return root

    monkeypatch.setattr(tb, "harbor_download", download)
    return replace(tb.BENCHMARK, expected_tasks=4, expected_tags={"cpu": 3})


def test_registered():
    bench = get_benchmark("terminal-bench")
    assert bench.default_filter == "cpu" and bench.expected_tags == {"cpu": 63} and bench.expected_tasks == 66


def test_tasks_are_used_unchanged_and_gpu_tasks_lack_the_cpu_tag(tmp_path, bench):
    infos = {i.name: i for i in prepare(bench, tmp_path, log=lambda _: None)}
    assert infos["jax-speedrun-gpu"].tags == [] and infos["build-kernel"].tags == ["cpu"]
    assert infos["build-kernel"].group == "Software" and infos["no-category"].group == "unknown"
    # Harbor pulls the separate verifier's image and compose sidecars too; all are pulled ahead and removed after.
    assert infos["build-kernel"].images == [
        "harborframework/terminal-bench:build-kernel-environment@sha256:abc",
        "harborframework/terminal-bench:build-kernel-verifier@sha256:def",
        "harborframework/terminal-bench:api@sha256:ccc",
    ]
    assert (infos["build-kernel"].path / "task.toml").read_text() == TASK_TOML.format(
        name="build-kernel", metadata='[metadata]\ncategory = "Software"\n', gpus=0
    )
    cpu = select(list(infos.values()), split_tasks=None, tag=bench.default_filter, sample=None, seed=0)
    assert "jax-speedrun-gpu" not in [i.name for i in cpu]
