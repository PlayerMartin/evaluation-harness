"""Tests for the ACC-14 gate (duplicates)."""

from gate_helpers import BASE, evidence, make_task, texts

from evalharness.acceptance.gates import duplicates


def test_duplicates() -> None:
    """ACC-14: the same repo, base commit and F2P set -> both flagged, each naming the other."""
    tasks = (make_task(id="t1"), make_task(id="t2"), make_task(id="t3", f2p=("other",)))
    tasks += (make_task(id="t4", base_commit="b" * 40),)  # a later fix graded by the same test
    assert duplicates.find(tasks) == {"t1": ["t2"], "t2": ["t1"]}


def test_duplicates_edge_cases() -> None:
    """Gate edge cases (ACC-14): F2P order doesn't matter, three alike name each other; no F2P is no duplicate."""
    tasks = (
        make_task(id="t1", f2p=("a", "b")),
        make_task(id="t2", f2p=("b", "a")),
        make_task(id="t3", f2p=("a", "b"), base_commit=BASE),
        make_task(id="t4", f2p=()),
        make_task(id="t5", f2p=()),
    )
    found = duplicates.find(tasks)
    assert found == {"t1": ["t2", "t3"], "t2": ["t1", "t3"], "t3": ["t1", "t2"]}
    assert texts(duplicates.reasons(make_task(), evidence(duplicates=tuple(found["t1"])))) == [
        "Duplicates (ACC-14): t2, t3"
    ]
