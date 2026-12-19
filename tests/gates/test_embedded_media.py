"""Tests for the ACC-11 gate (embedded media)."""

from gate_helpers import evidence, make_task, texts

from evalharness.acceptance.gates import embedded_media

FLAGGED = ["Embedded media (ACC-11)"]


def flags(instruction: str) -> list[str]:
    return texts(embedded_media.reasons(make_task(instruction=instruction), evidence()))


def test_embedded_media_in_code() -> None:
    """ACC-11: an image only inside Markdown code is text, not flagged; outside it is flagged."""
    code = "Remove embeds (`![alt](x.png)`).\n\n```jsx\n<img src={a} />\n```\n"
    assert flags(code) == []
    assert flags(code + "See ![shot](x.png).") == FLAGGED


def test_embedded_media_edge_cases() -> None:
    """Gate edge cases (ACC-11): any case, a link with a query, an unclosed fence; not a bare file name or a link to a
    page."""
    assert flags("![](a.PNG)") == FLAGGED
    assert flags("<IMG src=x>") == FLAGGED
    assert flags("See https://x.example/a.gif?raw=true") == FLAGGED
    assert flags("```\n![a](b.png)\n") == FLAGGED
    assert flags("The `<img>` tags are stripped.") == []
    assert flags("logo.svg is missing from the build.") == []
    assert flags("Repro: https://stackblitz.com/edit/x") == []
