"""A prepared dataset on disk: datasets/<benchmark>/{tasks/, index.jsonl, split.json, excluded.json}."""

import json
from pathlib import Path

from evalharness import EvalHarnessError
from evalharness.files import write_atomic
from evalharness.split import Split, Task, split_problems


def index_path(dataset_dir: Path) -> Path:
    return dataset_dir / "index.jsonl"


def split_path(dataset_dir: Path) -> Path:
    return dataset_dir / "split.json"


def tasks_dir(dataset_dir: Path) -> Path:
    return dataset_dir / "tasks"


def excluded_path(dataset_dir: Path) -> Path:
    return dataset_dir / "excluded.json"


def read_excluded(dataset_dir: Path) -> dict[str, str]:
    """PREP-17: excluded task ids and their reasons; no file means none."""
    path = excluded_path(dataset_dir)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {str(task_id): str(reason) for task_id, reason in data.items()}
    except (ValueError, AttributeError) as exc:
        raise EvalHarnessError(f"{path}: invalid exclusions ({exc})") from exc


def reviewed_path(dataset_dir: Path) -> Path:
    return dataset_dir / "reviewed.json"


def read_reviewed(dataset_dir: Path) -> dict[str, str]:
    """ACC-31: the tasks kept after a manual review, with why; no file means none."""
    path = reviewed_path(dataset_dir)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {str(task_id): str(reason) for task_id, reason in data.items()}
    except (ValueError, AttributeError) as exc:
        raise EvalHarnessError(f"{path}: invalid reviewed tasks ({exc})") from exc


def write_excluded(dataset_dir: Path, excluded: dict[str, str]) -> None:
    write_atomic(excluded_path(dataset_dir), json.dumps(dict(sorted(excluded.items())), indent=2) + "\n")


def index_text(tasks: list[Task]) -> str:
    # PREP-7: sorted by id.
    lines = [json.dumps({"id": t.id, "stratum": t.stratum}) for t in sorted(tasks, key=lambda t: t.id)]
    return "".join(line + "\n" for line in lines)


def split_text(split: Split) -> str:
    data = {"dev_fraction": split.dev_fraction, "seed": split.seed, "dev": list(split.dev), "eval": list(split.eval)}
    return json.dumps(data, indent=2) + "\n"


def read_index(dataset_dir: Path) -> list[str]:
    """The task ids in index.jsonl."""
    return list(read_strata(dataset_dir))


def read_strata(dataset_dir: Path) -> dict[str, str]:
    """The task ids in index.jsonl, in its order, with their strata."""
    path = index_path(dataset_dir)
    if not path.is_file():
        raise EvalHarnessError(f"{path} not found; run `evalharness prepare {dataset_dir.name}` first")
    strata = {}
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        try:
            row = json.loads(line)
            strata[str(row["id"])] = str(row["stratum"])
        except (ValueError, KeyError, TypeError) as exc:
            raise EvalHarnessError(f"{path}:{number}: invalid task row ({exc})") from exc
    return strata


def read_split(dataset_dir: Path) -> Split:
    path = split_path(dataset_dir)
    if not path.is_file():
        raise EvalHarnessError(f"{path} not found; run `evalharness prepare {dataset_dir.name}` first")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return Split(
            dev_fraction=float(data["dev_fraction"]),
            seed=int(data["seed"]),
            dev=tuple(str(t) for t in data["dev"]),
            eval=tuple(str(t) for t in data["eval"]),
        )
    except (ValueError, KeyError, TypeError) as exc:
        raise EvalHarnessError(f"{path}: invalid split ({exc})") from exc


def check_split(split: Split, index_ids: list[str], dataset_dir: Path) -> None:
    problems = split_problems(split, index_ids)
    if problems:
        details = "\n  ".join(problems)
        raise EvalHarnessError(f"{split_path(dataset_dir)} disagrees with {index_path(dataset_dir)}:\n  {details}")


def write_index(dataset_dir: Path, tasks: list[Task]) -> None:
    write_atomic(index_path(dataset_dir), index_text(tasks))


def write_split(dataset_dir: Path, split: Split) -> None:
    write_atomic(split_path(dataset_dir), split_text(split))
