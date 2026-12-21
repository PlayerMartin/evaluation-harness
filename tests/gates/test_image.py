"""Tests for the ACC-5 gate (image)."""

from gate_helpers import BASE, GOLD, NOP, evidence, make_task, texts, trial

from evalharness.acceptance.gates import image


def test_abbreviated_base_commit() -> None:
    """Abbreviated base (ACC-5): a 7-character base matches the HEAD it starts; another HEAD, or a shorter base, not."""

    def flags(base_commit: str) -> list[str]:
        return texts(image.reasons(make_task(base_commit=base_commit), evidence(*GOLD, NOP, head=BASE)))

    assert flags("AAAAAAA") == []
    assert flags("aaaaaa") == [f"Bad image (ACC-5): HEAD {BASE} is not the base aaaaaa"]
    assert flags("bbbbbbb") == [f"Bad image (ACC-5): HEAD {BASE} is not the base bbbbbbb"]


def test_image_edge_cases() -> None:
    """Gate edge cases (ACC-5, 30): no HEAD printed, an uppercase HEAD, a late healthcheck, a pull error; every one
    but the uppercase HEAD a drop."""
    task = make_task()
    assert texts(image.reasons(task, evidence(*GOLD, NOP, head=""))) == [
        f"Bad image (ACC-5): HEAD missing is not the base {BASE}"
    ]
    assert texts(image.reasons(task, evidence(*GOLD, NOP, head=BASE.upper()))) == []
    healthcheck = trial("nop-1", None, outcome="healthcheck", error="HealthcheckError")
    assert texts(image.reasons(task, evidence(*GOLD, healthcheck))) == [
        "Bad image (ACC-5): healthcheck failed in every try of nop-1"
    ]
    pulled = image.reasons(task, evidence(pull_error="manifest unknown"))
    assert [(r.verdict, r.text) for r in pulled] == [("drop", "Image unavailable (ACC-5)")]
