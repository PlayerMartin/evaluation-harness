"""ACC-11 Embedded media: the agent reads the instruction as text, so it can't see an image or video it shows."""

# Fails: the instruction shows the bug only as `![screenshot](https://example.com/bug.png)`.
# The same syntax inside inline code (`` `![alt](x.png)` ``) passes.

import re

from evalharness.acceptance.entity import AcceptanceTask, Evidence, Reason

MEDIA = re.compile(
    r"!\[[^\]]*\]\(|<img\b|<video\b|https?://\S+\.(?:png|gif|jpe?g|webp|svg|mp4|mov|webm)\b"
    # GitHub's uploads (images, videos) have no extension.
    r"|https?://github\.com/user-attachments/assets/",
    re.IGNORECASE,
)
# Markdown shows code (fenced blocks, inline spans) as text: an image there is an example, not an image.
MARKDOWN_CODE = re.compile(r"```.*?```|`[^`\n]*`", re.DOTALL)


def reasons(task: AcceptanceTask, evidence: Evidence) -> list[Reason]:
    if MEDIA.search(MARKDOWN_CODE.sub("", task.instruction)):
        return [Reason("review", "Embedded media (ACC-11)")]
    return []
