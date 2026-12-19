"""Tests for the ACC-5 gate (image)."""

from gate_helpers import BASE, GOLD, NOP, evidence, make_probe, make_task, texts, trial

from evalharness.acceptance.gates import image
from evalharness.acceptance.verdict import ends_runs


def test_abbreviated_base_commit() -> None:
    """Abbreviated base (ACC-5): a 7-character base matches the HEAD it starts; another HEAD, or a shorter base, not."""

    def flags(base_commit: str) -> list[str]:
        return texts(image.reasons(make_task(base_commit=base_commit), evidence(*GOLD, NOP, probe=make_probe())))

    assert flags("AAAAAAA") == []
    assert flags("aaaaaa") == [f"Bad image (ACC-5): HEAD {BASE} is not the base aaaaaa"]
    assert flags("bbbbbbb") == [f"Bad image (ACC-5): HEAD {BASE} is not the base bbbbbbb"]


def test_image_edge_cases() -> None:
    """Gate edge cases (ACC-5, 28, 30): an empty probe, an uppercase HEAD, musl, a late healthcheck, a pull error."""
    task = make_task()
    empty = make_probe(head="", glibc="")
    assert texts(image.reasons(task, evidence(*GOLD, NOP, probe=empty))) == [
        f"Bad image (ACC-5): HEAD missing is not the base {BASE}",
        "Bad image (ACC-5): not glibc (no output)",
    ]
    upper = make_probe(head=BASE.upper(), glibc="glibc 2.17")
    assert texts(image.reasons(task, evidence(*GOLD, NOP, probe=upper))) == []
    musl = make_probe(glibc="musl libc (x86_64)")
    assert texts(image.reasons(task, evidence(*GOLD, NOP, probe=musl))) == [
        "Bad image (ACC-5): not glibc (musl libc (x86_64))"
    ]
    healthcheck = trial("nop-1", None, outcome="healthcheck", error="HealthcheckError")
    assert texts(image.reasons(task, evidence(*GOLD, healthcheck))) == [
        "Bad image (ACC-5): healthcheck failed in every try of nop-1"
    ]
    assert ends_runs(task, (*GOLD, healthcheck))
    assert texts(image.reasons(task, evidence(pull_error="manifest unknown"))) == ["Image unavailable (ACC-5)"]
