"""Shell commands and limits every benchmark adapter shares: start checks, git setup, start snapshot, patch collect."""

GIT = "git -c safe.directory='*'"
HEALTHCHECK_TIMEOUT_SEC = 300.0  # Harbor's 30 s default timed out when several containers started at once
COLLECT_TIMEOUT_SEC = 300.0
# Images have no git identity, so the agent's `git commit` would fail; repo-local, so not part of the patch.
GIT_IDENTITY = f"{GIT} config user.name agent && {GIT} config user.email agent@localhost"
# Files untracked at the start come with the image and are in the verifier's fresh container too; as part of the
# patch they would make it fail to apply.
EXCLUDE_UNTRACKED = f"{GIT} ls-files --others --exclude-standard | sed 's|^|/|' >> .git/info/exclude"
# The start as the image ships it: some images ship tracked files changed against the base.
RECORD_START = f'start=$({GIT} stash create) && {GIT} update-ref refs/start "${{start:-HEAD}}"'


def no_newer_history(base: str) -> str:
    """PREP-16: fails while any ref reaches a commit newer than `base` (a commit id, or `HEAD`)."""
    return f'test "$({GIT} rev-list --all --not {base} --count)" = 0'


def start_checks(base: str) -> str:
    """PREP-16: every check that must pass before the agent starts, joined for a healthcheck command."""
    return no_newer_history(base)


def collect_patch(base: str) -> str:
    """All the agent's changes against `base` (a commit id or ref) as /logs/artifacts/model.patch."""
    # Staged, so uncommitted work and commits both count; renamed only once complete, so a failed or cut-off hook
    # leaves no patch for the verifier to miss.
    return (
        f"mkdir -p /logs/artifacts && "
        f"{GIT} add -A && {GIT} diff --cached --binary {base} > /logs/artifacts/model.patch.tmp && "
        "mv /logs/artifacts/model.patch.tmp /logs/artifacts/model.patch"
    )
