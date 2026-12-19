"""Tests for the ACC-8 gate (time-dependent test ids)."""

from gate_helpers import GOLD, NOP, diff, evidence, make_probe, make_task, texts

from evalharness.acceptance.gates import time_ids
from evalharness.acceptance.probe import parse_probe

UNCHECKED = "(repo not searched; a new run checks it)"


def flags(p2p: tuple[str, ...], test_patch: str, found: tuple[str, ...], searched: tuple[str, ...] = ()) -> list[str]:
    """With a probe that searched every time text of the ids, unless `searched` says which."""
    task = make_task(p2p=p2p, test_patch=test_patch)
    probe = make_probe(found=found, searched=searched or tuple(time_ids.all_time_texts(task)))
    return texts(time_ids.reasons(task, evidence(*GOLD, NOP, probe=probe)))


def test_duration_in_an_id() -> None:
    """Duration in an id (ACC-8): `(102ms)` in no source -> flagged; `500ms` in the test patch -> not."""
    p2p = ("suite > writes a file (102ms)", "suite > retries after 500ms", "log 2026-12-18 10:00 x")
    test_patch = diff("test/a.test.js", added=("it('retries after 500ms', () => {});",))
    assert flags(p2p, test_patch, found=("2026-12-18",)) == ["Time-dependent id (ACC-8): suite > writes a file (102ms)"]


def test_time_ids_edge_cases() -> None:
    """Gate edge cases (ACC-8): a duration or date anywhere in the id; not a count, a version or a stable text."""
    p2p = (
        "a > renders [102ms]",
        "b > took 1.5 s to load",
        "c (2s)",
        "d at 2026-12-18T10:00:00Z",
        "e handles 5 items",
        "f since 2020-01-01",
        "g waits 30ms",
        "h builds v1.2s",
    )
    test_patch = diff("test/a.test.js", added=("it('waits 30ms', () => {});",))
    assert flags(p2p, test_patch, found=("2020-01-01",)) == [
        "Time-dependent id (ACC-8): a > renders [102ms]",
        "Time-dependent id (ACC-8): b > took 1.5 s to load",
        "Time-dependent id (ACC-8): c (2s)",
        "Time-dependent id (ACC-8): d at 2026-12-18T10:00:00Z",
    ]


def test_time_ids_unknown_repo() -> None:
    """Gate edge cases (ACC-8): with no probe (the runs ended before the no-op) or a text the probe never searched
    (a probe from before the pattern matched it), the repo is unknown: flagged as unchecked; the test patch still
    clears a text."""
    p2p = ("x > compiles reference 803ms", "y > retries after 60s")
    test_patch = diff("test/a.test.js", added=("it('retries after 60s', () => {});",))
    task = make_task(p2p=p2p, test_patch=test_patch)
    assert texts(time_ids.reasons(task, evidence(*GOLD))) == [
        f"Time-dependent id (ACC-8): x > compiles reference 803ms {UNCHECKED}"
    ]
    old_probe = make_probe(found=(), searched=())
    assert texts(time_ids.reasons(task, evidence(*GOLD, NOP, probe=old_probe))) == [
        f"Time-dependent id (ACC-8): x > compiles reference 803ms {UNCHECKED}"
    ]
    one_searched = ("a > 3600s, then 5ms",)
    assert flags(one_searched, diff("test/a.test.js", added=("x",)), found=(), searched=("5ms",)) == [
        "Time-dependent id (ACC-8): a > 3600s, then 5ms"  # one searched and missing is enough
    ]
    assert flags(one_searched, diff("test/a.test.js", added=("x",)), found=("3600s", "5ms")) == []


def test_probe_searched_texts() -> None:
    """ACC-7, 8: the probe records each text it searched, and each it found."""
    probe = parse_probe("acceptance-searched: 60s\nacceptance-found: 60s\nacceptance-searched: 803ms\n")
    assert probe.searched == ("60s", "803ms")
    assert probe.found == ("60s",)
