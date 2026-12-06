"""Atomic text file writes."""

import os
from pathlib import Path


def write_atomic(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")  # PREP-15: the same bytes on every OS
    os.replace(tmp, path)
