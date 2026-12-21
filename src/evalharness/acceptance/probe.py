"""ACC-7: the no-op run's solve.sh, which prints the probe, and the probe it printed."""

from pathlib import Path

from evalharness.acceptance.entity import Probe

NOP_FILE = "acceptance-nop"
TEXTS_FILE = "acceptance-texts.txt"  # ACC-8
# ACC-24: /logs/agent is the trial's agent/ dir on the host.
SHIPPED_DIFF = "/logs/agent/acceptance-shipped.diff"
PREFIX = "acceptance-"
# The probe, as prefixed lines on stdout (Harbor's agent/oracle.txt), then the one-file change.
NOP_SOLVE = """#!/bin/bash
cd {repo_dir}
g() {{ git -c safe.directory='*' "$@"; }}
echo "acceptance-head: $(g rev-parse HEAD)"
g status --porcelain --untracked-files=no | sed 's/^/acceptance-status: /'
g diff --binary HEAD -- . {lockfile_excludes} > {shipped_diff}
[ -s {shipped_diff} ] || rm -f {shipped_diff}
g for-each-ref --format='%(refname:short)' refs/heads | sed 's/^/acceptance-branch: /'
echo "acceptance-glibc: $(getconf GNU_LIBC_VERSION 2>&1 | head -1)"
while IFS= read -r text; do
  [ -n "$text" ] || continue
  echo "acceptance-searched: $text"
  if g grep -q -F -e "$text"; then echo "acceptance-found: $text"; fi
done < /solution/{texts_file}
touch {nop_file}
g add -f {nop_file}
"""


def read_probe(nop_dir: Path) -> Probe:
    oracle_log = nop_dir / "agent" / "oracle.txt"
    return parse_probe(oracle_log.read_text(encoding="utf-8", errors="replace") if oracle_log.is_file() else "")


def parse_probe(oracle_log: str) -> Probe:
    values: dict[str, list[str]] = {}
    for line in oracle_log.splitlines():
        if line.startswith(PREFIX) and ": " in line:
            key, value = line[len(PREFIX) :].split(": ", 1)
            values.setdefault(key, []).append(value)
    return Probe(
        head=values.get("head", [""])[0].strip(),
        status=tuple(values.get("status", [])),
        branches=tuple(b.strip() for b in values.get("branch", [])),
        glibc=values.get("glibc", [""])[0],
        found=tuple(values.get("found", [])),
        searched=tuple(values.get("searched", [])),
    )
