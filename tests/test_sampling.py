import pytest

from evalharness.core.sampling import (
    SplitError,
    check_split_matches,
    create_split,
    load_split,
    save_split,
    subset,
)

TASKS = [f"t{i:03d}" for i in range(100)]


def test_split_is_deterministic_and_disjoint():
    a = create_split("b", "1", TASKS, 0.2, seed=7)
    b = create_split("b", "1", list(reversed(TASKS)), 0.2, seed=7)
    assert a.dev == b.dev and a.eval == b.eval
    assert len(a.dev) == 20 and not set(a.dev) & set(a.eval)
    assert sorted(a.dev + a.eval) == TASKS


def test_stratified_split_keeps_group_proportions():
    groups = {t: ("big" if i < 80 else "small") for i, t in enumerate(TASKS)}
    split = create_split("b", "1", TASKS, 0.25, seed=0, groups=groups)
    assert sum(groups[t] == "big" for t in split.dev) == 20
    assert sum(groups[t] == "small" for t in split.dev) == 5


def test_split_is_never_overwritten_silently(tmp_path):
    split = create_split("b", "1", TASKS, 0.2, seed=0)
    save_split(split, tmp_path)
    with pytest.raises(SplitError, match="already exists"):
        save_split(split, tmp_path)
    assert load_split(tmp_path, "b", "1") == split


def test_subset_is_deterministic():
    assert subset(TASKS, 10, seed=1) == subset(list(reversed(TASKS)), 10, seed=1)
    assert subset(TASKS, 10, seed=1) != subset(TASKS, 10, seed=2)
    assert subset(TASKS, 500, seed=1) == TASKS


def test_split_mismatch_is_reported():
    split = create_split("b", "1", TASKS, 0.2, seed=0)
    assert check_split_matches(split, TASKS) is None
    assert "1 new" in check_split_matches(split, [*TASKS, "extra"])


def test_small_groups_get_their_share_of_dev():
    names = [f"t{i}" for i in range(10)]
    groups = {n: ("A" if i < 2 else "B" if i < 4 else "C") for i, n in enumerate(names)}
    assert len(create_split("b", "1", names, 0.2, 0, groups).dev) == 2


@pytest.mark.parametrize("n,fraction", [(2, 0.2), (1, 0.5)])
def test_empty_dev_or_eval_is_rejected(n, fraction):
    with pytest.raises(SplitError, match="non-empty"):
        create_split("b", "1", [f"t{i}" for i in range(n)], fraction, 0)
