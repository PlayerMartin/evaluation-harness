"""ACC-22 Dependency change: the gold patch changes a lockfile or a dependency's version in a package.json."""

# Fails: the gold patch bumps `"lodash": "^4.17.20"` to `"^4.17.21"` in package.json, which the offline agent
# can't install. A package's own `"version": "1.2.0"` passes.

import re

from evalharness.acceptance.entity import AcceptanceTask, Evidence, PatchFile, Reason

# How a value starts when it names a package to install. Not listed, so not flagged: `workspace:` and `file:`
# (packages the repo itself holds) and metadata such as `"type": "git"` or `"homepage": "https://..."`.
VERSION_FORMS = (
    r"[\d^~<>=*]",  # a version or range: 1.2, ^1, ~1, >=1, <2, =1, *
    r'latest"',  # a dist-tag
    r'next"',
    r"npm:",  # an alias: npm:other@1
    r"git\+",  # git+https://host/repo.git
    r"git://",
    r"github:",  # github:user/repo
    r'https?://[^"]*\.t(?:ar\.)?gz"',  # an archive: https://host/x.tgz
)
VERSION_LINE = re.compile(rf'^\s*"([^"]+)"\s*:\s*"(?:{"|".join(VERSION_FORMS)})')
# Keys whose value looks like a version, but which aren't dependencies: the package's own version (a new package's
# "0.0.0"), its repository's url and the engines it runs on.
NOT_DEPENDENCIES = ("version", "url", "node", "npm", "yarn", "pnpm")


def reasons(task: AcceptanceTask, evidence: Evidence) -> list[Reason]:
    if any(changes_dependency(f) for f in task.gold.files):
        return [Reason("review", "Dependency change (ACC-22)")]
    return []


def changes_dependency(f: PatchFile) -> bool:
    if f.is_lockfile:
        return True
    return f.name == "package.json" and any(dependency_line(line) for line in (*f.added, *f.removed))


def dependency_line(line: str) -> bool:
    match = VERSION_LINE.match(line)
    return match is not None and match.group(1) not in NOT_DEPENDENCIES
