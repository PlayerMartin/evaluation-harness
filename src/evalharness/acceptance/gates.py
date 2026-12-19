"""Pure acceptance gates: patch and instruction checks, the no-op probe, label agreement, the verdict (ACC)."""

import re
from dataclasses import dataclass

from evalharness.acceptance.task import AcceptanceTask

# ACC-8: a runtime duration, or a timestamp.
TIME_PATTERNS = (
    re.compile(r"\((\d+(?:\.\d+)?\s?m?s)\)"),
    re.compile(r"\s(\d+(?:\.\d+)?\s?ms)$"),
    re.compile(r"(\d{4}-\d\d-\d\d[T ]\d\d:\d\d)"),
)
# ACC-25
BRANCH_PATTERNS = (
    re.compile(r"\b(?:branch|checkout|switch)\b[^.\n]{0,40}?\b(main|master|develop|trunk)\b", re.IGNORECASE),
    re.compile(r"\b(main|master|develop|trunk)\s+branch\b", re.IGNORECASE),
)
# ACC-10
EXPORT_DECLARATION = re.compile(
    r"\bexport\s+(?:default\s+)?(?:async\s+)?(?:function\*?|const|let|var|class|interface|type|enum)\s+([A-Za-z_$][\w$]*)"
)
EXPORT_LIST = re.compile(r"\bexport\s*(?:type\s*)?\{([^}]*)\}")
IMPORT = re.compile(r"""(?:\bfrom\s*|\brequire\(\s*)['"]([^'"]+)['"]""")
SUITE_TITLE = re.compile(r"""\b(?:describe|it|test)(?:\.\w+)*\(\s*(['"`])(.*?)\1""")
COMMENT_LINE = ("//", "/*", "*")
# ACC-11
EMBEDDED_MEDIA = re.compile(
    r"!\[[^\]]*\]\(|<img\b|<video\b|https?://\S+\.(?:png|gif|jpe?g|webp|svg|mp4|mov|webm)\b"
    # GitHub's uploads (images, videos) have no extension.
    r"|https?://github\.com/user-attachments/assets/",
    re.IGNORECASE,
)
# Markdown shows code (fenced blocks, inline spans) as text: an image there is an example, not an image.
MARKDOWN_CODE = re.compile(r"```.*?```|`[^`\n]*`", re.DOTALL)
# ACC-19
# A suite's title counts: some runners name a test only by its suite. An escaped quote doesn't end a title.
TEST_TITLE = re.compile(r"""\b(?:describe|it|test)(?:\.(?:only|each|concurrent|skip))?\(\s*(['"`])((?:\\.|.)*?)\1""")
ESCAPE = re.compile(r"\\(.)")
ESCAPED = {"n": "\n", "t": "\t"}
# ACC-20
CAPITAL_STRING = re.compile(r"""(['"])([A-Z][A-Za-z0-9_ .\-]{6,})\1""")
# ACC-22
LOCKFILES = ("package-lock.json", "yarn.lock", "pnpm-lock.yaml")
VERSION_LINE = re.compile(r'^\s*"([^"]+)"\s*:\s*"[\d^~]')
# ACC-13, ACC-21: test paths.
TEST_SEGMENTS = {
    "__tests__",
    "__tests",
    "__snapshots__",
    "__mocks__",
    "__fixtures__",
    "test",
    "tests",
    "spec",
    "specs",
    "e2e",
    "fixture",
    "fixtures",
    "testdata",
    "test-data",
}
TEST_NAME = re.compile(
    r"(?:[.\-_]test|\.spec)\.(?:js|jsx|ts|tsx|mjs|cjs|mts|cts)$|\.test-d\.ts$|\.snap$|^test\."
    # Test runner configs: they choose which tests run and how, not the code under test.
    r"|^(?:vitest|jest|playwright)(?:\.[\w-]+)?\.config\.\w+$|^karma\.conf\.\w+$|^\.mocharc"
)
PROBE_PREFIX = "acceptance-"


@dataclass(frozen=True)
class PatchFile:
    path: str
    new: bool
    added: tuple[str, ...]
    removed: tuple[str, ...]


@dataclass(frozen=True)
class Probe:
    """ACC-7: what the no-op run's solve.sh printed."""

    head: str
    status: tuple[str, ...]
    branches: tuple[str, ...]
    glibc: str
    found: tuple[str, ...]


def parse_patch(patch: str) -> list[PatchFile]:
    """Each file a git diff changes: one `diff --git` chunk, its header up to the first `@@`, then its lines."""
    files = []
    # At a line start only: a content line starts with `+`, `-` or a space, so it never splits a file.
    for chunk in ("\n" + patch).split("\ndiff --git ")[1:]:
        header, _, body = chunk.partition("\n@@")
        lines = header.splitlines()
        # The new path, or for a deleted file the old one (git quotes a path with unusual characters); a file
        # without hunks (binary, a pure rename) has only the `diff --git a/<old> b/<new>` line.
        paths = [line[4:].strip().strip('"') for line in lines if line.startswith(("+++ ", "--- "))]
        paths = [p for p in paths if p != "/dev/null"]
        path = paths[-1][2:] if paths else lines[0].rsplit(" b/", 1)[-1]
        body_lines = body.splitlines()[1:]  # the first is the rest of the `@@` line
        files.append(
            PatchFile(
                path=path,
                new="new file mode" in header,
                added=tuple(line[1:] for line in body_lines if line.startswith("+")),
                removed=tuple(line[1:] for line in body_lines if line.startswith("-")),
            )
        )
    return files


def is_test_path(path: str) -> bool:
    parts = path.split("/")
    return bool(TEST_SEGMENTS & set(parts[:-1])) or bool(TEST_NAME.search(parts[-1]))


def parse_probe(oracle_log: str) -> Probe:
    values: dict[str, list[str]] = {}
    for line in oracle_log.splitlines():
        if line.startswith(PROBE_PREFIX) and ": " in line:
            key, value = line[len(PROBE_PREFIX) :].split(": ", 1)
            values.setdefault(key, []).append(value)
    return Probe(
        head=values.get("head", [""])[0].strip(),
        status=tuple(values.get("status", [])),
        branches=tuple(b.strip() for b in values.get("branch", [])),
        glibc=values.get("glibc", [""])[0],
        found=tuple(values.get("found", [])),
    )


def time_texts(test_id: str) -> list[str]:
    """ACC-8: the durations and timestamps a test id holds."""
    texts = []
    for pattern in TIME_PATTERNS:
        texts += [m.group(1) for m in pattern.finditer(test_id)]
    return texts


def all_time_texts(task: AcceptanceTask) -> list[str]:
    texts: set[str] = set()
    for test_id in (*task.f2p, *task.p2p):
        texts.update(time_texts(test_id))
    return sorted(texts)


def image_reasons(task: AcceptanceTask, probe: Probe) -> list[str]:
    """ACC-5, ACC-24, ACC-25 from the no-op run's probe."""
    reasons = []
    if probe.head != task.base_commit:
        reasons.append(f"Bad image (ACC-5): HEAD {probe.head or 'missing'} is not the base {task.base_commit}")
    if not probe.glibc.startswith("glibc"):
        reasons.append(f"Bad image (ACC-5): not glibc ({probe.glibc or 'no output'})")
    # ACC-24: `git status --porcelain` puts a 2-letter code and a space before the path; package managers rewrite
    # lockfiles on most installs, so a changed lockfile says nothing about the task.
    shipped = [line.strip() for line in probe.status if line[3:].split("/")[-1] not in LOCKFILES]
    if shipped:
        reasons.append(f"Shipped changes (ACC-24): {', '.join(shipped)}")
    missing = sorted(set(named_branches(task.instruction)) - set(probe.branches))
    if missing:
        reasons.append(f"Missing branch (ACC-25): {', '.join(missing)} not in the image")
    return reasons


def named_branches(instruction: str) -> list[str]:
    names: set[str] = set()
    for pattern in BRANCH_PATTERNS:
        names.update(m.group(1).lower() for m in pattern.finditer(instruction))
    return sorted(names)


def time_dependent_reasons(task: AcceptanceTask, found: tuple[str, ...]) -> list[str]:
    """ACC-8: ids holding a duration or timestamp that neither the test patch nor the repo contains."""
    flagged = []
    for test_id in (*task.f2p, *task.p2p):
        if any(text not in task.test_patch and text not in found for text in time_texts(test_id)):
            flagged.append(test_id)
    return [f"Time-dependent id (ACC-8): {test_id}" for test_id in flagged]


def label_reasons(task: AcceptanceTask, nop_results: dict[str, bool] | None) -> list[str]:
    """ACC-18: in the no-op run every F2P test fails and every P2P test passes."""
    if nop_results is None:
        return ["Wrong labels (ACC-18): no per-test results in the no-op run"]
    reasons = [f"Wrong labels (ACC-18): F2P passes without the fix: {t}" for t in task.f2p if nop_results[f"f2p:{t}"]]
    return reasons + [
        f"Wrong labels (ACC-18): P2P fails without the fix: {t}" for t in task.p2p if not nop_results[f"p2p:{t}"]
    ]


def headroom_reasons(task: AcceptanceTask, verifier_seconds: list[float]) -> list[str]:
    """ACC-9: the slowest online gold run's verifier at most half the verifier timeout."""
    slowest = max(verifier_seconds, default=0.0)
    if slowest <= task.verifier_timeout_sec / 2:
        return []
    return [f"Slow verifier (ACC-9): {slowest:.0f} s of {task.verifier_timeout_sec:.0f} s"]


def definition_reasons(task: AcceptanceTask) -> list[str]:
    """ACC-10–13, 19–22: what the task files alone show; every one only flags."""
    gold = parse_patch(task.gold_patch)
    test = parse_patch(task.test_patch)
    gold_added = [line for f in gold for line in f.added]
    gold_removed = "\n".join(line for f in gold for line in f.removed)
    test_added = "\n".join(line for f in test for line in f.added)
    instruction = task.instruction.lower()
    reasons = []

    # ACC-10: only the test files an F2P test belongs to decide the reward, so only they can need a name.
    graded_added = "\n".join(line for f in test if has_f2p_test(f, task.f2p) for line in f.added)
    test_code = code_text(graded_added)
    hidden = [n for n in exported_names(gold_added) if hidden_name(n, gold_removed, test_code, instruction)]
    imported_stems = {import_stem(m.group(1)) for m in IMPORT.finditer(graded_added)}
    for f in gold:
        stem = import_stem(f.path)
        if f.new and stem != "index" and stem in imported_stems and stem.lower() not in instruction:
            if not in_named_package(f.path, gold, instruction):
                hidden.append(f.path)
    if hidden:
        reasons.append(f"Hidden interface (ACC-10): {', '.join(hidden)}")

    if EMBEDDED_MEDIA.search(MARKDOWN_CODE.sub("", task.instruction)):
        reasons.append("Embedded media (ACC-11)")

    long_lines = [line.strip() for line in gold_added if len(line.strip()) > 25]
    if long_lines and 2 * sum(line in task.instruction for line in long_lines) >= len(long_lines):
        reasons.append("Solution in the instruction (ACC-12)")

    test_paths = {f.path for f in test}
    not_tests = sorted(p for p in test_paths if not is_test_path(p))
    if not_tests:
        reasons.append(f"Patch scope (ACC-13): test patch changes {', '.join(not_tests)}")
    shared = sorted(f.path for f in gold if f.path in test_paths)
    if shared:
        reasons.append(f"Patch scope (ACC-13): gold patch changes {', '.join(shared)}")

    raw_titles = [m.group(2) for m in TEST_TITLE.finditer(test_added)]
    titles = {title_text(t) for t in raw_titles if "${" not in t and "%" not in t} - {""}
    graded_ids = "\n".join(task.f2p)
    if titles and not any(title in graded_ids for title in titles):
        reasons.append("New tests not graded (ACC-19)")

    strings = {m.group(2) for m in CAPITAL_STRING.finditer("\n".join(gold_added))}
    defined = sorted(text for text in strings if fix_defined(text, task, instruction))
    if defined:
        reasons.append(f"Ids defined by the fix (ACC-20): {', '.join(defined)}")

    snapshots = sorted(p for p in test_paths if snapshot_path(p))
    if snapshots:
        reasons.append(f"Snapshots (ACC-21): {', '.join(snapshots)}")

    if any(dependency_change(f) for f in gold):
        reasons.append("Dependency change (ACC-22)")
    return reasons


def exported_names(added: list[str]) -> list[str]:
    names = []
    for line in added:
        names += [m.group(1) for m in EXPORT_DECLARATION.finditer(line)]
        for m in EXPORT_LIST.finditer(line):
            for item in m.group(1).split(","):
                words = item.split()
                if words and words[0] == "type":
                    words = words[1:]
                if words:
                    names.append(words[-1])  # `a as b` exports `b`
    return sorted(set(names))


def hidden_name(name: str, gold_removed: str, test_added: str, instruction: str) -> bool:
    word = re.compile(rf"(?<![\w$]){re.escape(name)}(?![\w$])")
    return (
        len(name) > 3
        and not word.search(gold_removed)
        and bool(word.search(test_added))
        and name.lower() not in instruction
    )


def has_f2p_test(f: PatchFile, f2p: tuple[str, ...]) -> bool:
    """ACC-10: an F2P id names the test file, or holds a suite or test title the file adds."""
    ids = "\n".join(f2p)
    titles = {m.group(2) for m in SUITE_TITLE.finditer("\n".join(f.added)) if len(m.group(2)) > 3}
    return f.path.split("/")[-1] in ids or any(title in ids for title in titles)


def title_text(literal: str) -> str:
    """ACC-19: a title literal as test ids show it: escapes decoded, ends trimmed."""
    return ESCAPE.sub(lambda m: ESCAPED.get(m.group(1), m.group(1)), literal).strip()


def code_text(added: str) -> str:
    """ACC-10: the added lines without comment lines and test titles, which name things only in prose."""
    lines = [line for line in added.splitlines() if not line.lstrip().startswith(COMMENT_LINE)]
    return SUITE_TITLE.sub("", "\n".join(lines))


def in_named_package(path: str, gold: list[PatchFile], instruction: str) -> bool:
    """ACC-10: the instruction names a folder above `path` (its last 2+ segments) where the gold only adds files."""
    folders = path.split("/")[:-1]
    for end in range(len(folders), 0, -1):
        folder = "/".join(folders[:end]) + "/"
        if not all(f.new for f in gold if f.path.startswith(folder)):
            continue
        for start in range(end - 1):
            if "/".join(folders[start:end]).lower() in instruction:
                return True
    return False


def import_stem(path: str) -> str:
    name = path.rstrip("/").split("/")[-1]
    return name.split(".")[0]


def fix_defined(text: str, task: AcceptanceTask, instruction: str) -> bool:
    lowered = text.lower()
    return (
        any(text in test_id for test_id in task.f2p)
        and lowered not in task.test_patch.lower()
        and lowered not in instruction
    )


def snapshot_path(path: str) -> bool:
    return path.endswith((".snap", ".svg", ".html")) or "__snapshots__/" in path


def dependency_change(f: PatchFile) -> bool:
    name = f.path.split("/")[-1]
    if name in LOCKFILES:
        return True
    return name == "package.json" and any(dependency_line(line) for line in (*f.added, *f.removed))


def dependency_line(line: str) -> bool:
    match = VERSION_LINE.match(line)
    # ACC-22: `version` is the package's own version, e.g. a new package's "0.0.0".
    return match is not None and match.group(1) != "version"


def duplicates(tasks: list[AcceptanceTask]) -> dict[str, list[str]]:
    """ACC-14: per task, the other tasks of the same repo and base commit with the same F2P set."""
    groups: dict[tuple[str, str, frozenset[str]], list[str]] = {}
    for task in tasks:
        if task.f2p:
            groups.setdefault((task.repo, task.base_commit, frozenset(task.f2p)), []).append(task.id)
    found: dict[str, list[str]] = {}
    for ids in groups.values():
        for task_id in ids:
            others = [other for other in ids if other != task_id]
            if others:
                found[task_id] = others
    return found


@dataclass(frozen=True)
class Verdict:
    verdict: str
    reasons: tuple[str, ...]


def verdict(drop: list[str], undecided: list[str], review: list[str]) -> Verdict:
    """ACC-3: the first that applies of drop, undecided, review, pass; every reason kept."""
    reasons = (*drop, *undecided, *review)
    if drop:
        return Verdict("drop", reasons)
    if undecided:
        return Verdict("undecided", reasons)
    if review:
        return Verdict("review", reasons)
    return Verdict("pass", reasons)
