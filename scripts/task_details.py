"""Write one Markdown file with every detail of the given benchmark tasks: instruction, patches, tests."""

import argparse
import os
import re
from pathlib import Path

from evalharness import EvalHarnessError
from evalharness.acceptance.entity import AcceptanceTask
from evalharness.acceptance.facts import read_task, task_benchmark
from evalharness.dataset import read_strata


def load_task(task_dir: Path) -> AcceptanceTask:
    """A task dir sits at datasets/<dataset>/tasks/<id>; its benchmark comes from the dataset and stratum."""
    dataset_dir = task_dir.parent.parent
    strata = read_strata(dataset_dir)
    if task_dir.name not in strata:
        raise EvalHarnessError(f"task {task_dir.name} not in {dataset_dir / 'index.jsonl'}")
    return read_task(task_benchmark(dataset_dir.name, strata[task_dir.name]), task_dir)


def fenced(text: str, language: str) -> str:
    """A code block whose fence is longer than any backtick run inside, so patches with Markdown stay intact."""
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}{language}\n{text.rstrip()}\n{fence}"


def patch_files(patch: str) -> list[str]:
    return re.findall(r"^diff --git a/(\S+) b/", patch, flags=re.MULTILINE)


def test_list(tests: tuple[str, ...]) -> str:
    if not tests:
        return "_none_"
    return "\n".join(f"- `{test}`" for test in tests)


def patch_section(title: str, patch: str) -> str:
    files = patch_files(patch)
    lines = [f"## {title}", "", f"{len(files)} file(s), {len(patch.splitlines())} lines:", ""]
    lines += [f"- `{name}`" for name in files]
    lines += ["", fenced(patch, "diff")]
    return "\n".join(lines)


def test_scripts_section(task_dir: Path) -> str:
    lines = ["## Test scripts"]
    for script in sorted((task_dir / "tests").glob("*.sh")):
        text = script.read_text(encoding="utf-8")
        lines += ["", "<details>", f"<summary><code>tests/{script.name}</code></summary>", "", fenced(text, "bash")]
        lines += ["", "</details>"]
    return "\n".join(lines)


def task_markdown(task: AcceptanceTask) -> str:
    sections = [
        f"# {task.id}",
        "\n".join(
            [
                "| | |",
                "|---|---|",
                f"| Benchmark | {task.benchmark} |",
                f"| Repository | {task.repo} |",
                f"| Base commit | `{task.base_commit}` |",
                f"| Image | `{task.image}` |",
                f"| Repo dir | `{task.repo_dir}` |",
                f"| Verifier timeout | {task.verifier_timeout_sec:g} s |",
                f"| Verifier offline | {'yes' if task.verifier_offline else 'no'} |",
                f"| Task dir | `{task.dir.as_posix()}` |",
            ]
        ),
        "## Instruction\n\n" + fenced(task.instruction, "markdown"),
        f"## FAIL_TO_PASS ({len(task.f2p)})\n\n" + test_list(task.f2p),
        f"## PASS_TO_PASS ({len(task.p2p)})\n\n" + test_list(task.p2p),
        patch_section("Gold patch", task.gold.text),
        patch_section("Test patch", task.test.text),
        test_scripts_section(task.dir),
    ]
    return "\n\n".join(sections) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task_dirs", nargs="+", type=Path, help="datasets/<dataset>/tasks/<id> dirs")
    parser.add_argument("-o", "--output", type=Path, required=True, help="Markdown file to write")
    args = parser.parse_args()
    try:
        tasks = [load_task(task_dir.resolve()) for task_dir in args.task_dirs]
    except EvalHarnessError as exc:
        raise SystemExit(str(exc)) from None
    text = "\n---\n\n".join(task_markdown(task) for task in tasks)
    temp = args.output.with_name(args.output.name + ".tmp")
    temp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(temp, args.output)
    print(f"{args.output}: {len(tasks)} task(s)")


if __name__ == "__main__":
    main()
