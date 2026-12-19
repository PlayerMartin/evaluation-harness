"""ACC-10 Hidden interface: a name or new file the tests need, which the agent can only guess."""

# Fails: the F2P test calls `formatDuration()`, which the gold patch adds and exports, but the instruction never
# names it: the agent would have to guess the name the tests import.

import posixpath
import re

from evalharness.acceptance.entity import AcceptanceTask, Evidence, Reason

NAME = r"[A-Za-z_$][\w$]*"
EXPORT_DECLARATION = re.compile(
    rf"\bexport\s+(?:default\s+)?(?:declare\s+)?(?:abstract\s+)?(?:async\s+)?"
    rf"(?:function\*?|const|let|var|class|interface|type|enum|namespace)\s+({NAME})"
)
EXPORT_LIST = re.compile(r"\bexport\s*(?:type\s*)?\{([^}]*)\}")
# CommonJS: `exports.<name> =`, `module.exports.<name> =`, `module.exports = { ... }`; a default export
# (`module.exports = <name>`) can be imported under any name, so the agent needn't guess it.
CJS_PROPERTY = re.compile(rf"\b(?:module\.)?exports\.({NAME})\s*=")
CJS_OBJECT = re.compile(r"\bmodule\.exports\s*=\s*\{([^}]*)\}")
# `from '...'`, `require('...')`, `import('...')` and a side-effect `import '...'`.
IMPORT = re.compile(r"""(?:\bfrom\s*|\brequire\(\s*|\bimport\s*\(?\s*)['"]([^'"]+)['"]""")
SUITE_TITLE = re.compile(r"""\b(?:describe|it|test)(?:\.\w+)*\(\s*(['"`])(.*?)\1""")
COMMENT_LINE = ("//", "/*", "*")
# What an import may leave out of a file's name: `./a.js` also loads `a.ts`.
EXTENSIONS = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts", ".json")


def reasons(task: AcceptanceTask, evidence: Evidence) -> list[Reason]:
    hidden = hidden_names(task) + hidden_files(task)
    if not hidden:
        return []
    return [Reason("review", f"Hidden interface (ACC-10): {', '.join(hidden)}")]


def hidden_names(task: AcceptanceTask) -> list[str]:
    """Names the gold patch newly exports that the tests use in code, but the instruction never gives."""
    # Every test file counts: an id doesn't always show which file a graded test is in, and P2P tests count too.
    test_code = code_text(task.test.added)
    gold_removed = "\n".join(task.gold.removed)
    hidden = []
    for name in exported_names(task.gold.added):
        if len(name) <= 3 or has_word(gold_removed, name) or not has_word(test_code, name):
            continue
        if not has_word(task.instruction.lower(), name.lower()):
            hidden.append(name)
    return hidden


def hidden_files(task: AcceptanceTask) -> list[str]:
    """Files the gold patch creates that the tests import, but the instruction never names."""
    imports = []
    for f in task.test.files:
        imports += [(f.path, m.group(1)) for m in IMPORT.finditer("\n".join(f.added))]
    hidden = []
    for f in task.gold.files:
        if not f.new or has_word(task.instruction.lower(), import_stem(f.path).lower()):
            continue
        if any(imports_file(test_file, spec, f.path) for test_file, spec in imports):
            hidden.append(f.path)
    return hidden


def imports_file(test_file: str, spec: str, new_file: str) -> bool:
    """Whether the import `spec` in `test_file` can load `new_file`."""
    targets = {strip_extension(new_file), strip_extension(new_file).removesuffix("/index")}
    spec = spec.split("?")[0]  # a bundler's query, e.g. Vite's `./worker?worker`
    if spec.startswith(("./", "../")):  # resolved exactly, as Node and TypeScript resolve it
        return strip_extension(posixpath.normpath(posixpath.join(posixpath.dirname(test_file), spec))) in targets
    # An alias or a package (`~`, `@`, `#x`, `pkg`, `@scope/pkg`) maps to an unknown folder; whatever it maps to, the
    # rest of the import is the end of the file's path.
    parts = spec.split("/")
    rest = strip_extension("/".join(parts[2 if parts[0].startswith("@") and parts[0] != "@" else 1 :]))
    if not rest:  # a package's root, whose entry file is unknown: its name decides
        return import_stem(spec) == import_stem(new_file)
    return any(target == rest or target.endswith(f"/{rest}") for target in targets)


def strip_extension(path: str) -> str:
    for extension in EXTENSIONS:
        if path.endswith(extension):
            return path.removesuffix(extension)
    return path


def code_text(added: list[str]) -> str:
    """The added lines without comment lines and test titles, which name things only in prose."""
    lines = [line for line in added if not line.lstrip().startswith(COMMENT_LINE)]
    return SUITE_TITLE.sub("", "\n".join(lines))


def exported_names(added: list[str]) -> list[str]:
    names = []
    for line in added:
        names += [m.group(1) for m in EXPORT_DECLARATION.finditer(line)]
        names += [m.group(1) for m in CJS_PROPERTY.finditer(line)]
        for m in EXPORT_LIST.finditer(line):
            for item in m.group(1).split(","):
                words = [w for w in item.split() if w != "type"]
                if words:
                    names.append(words[-1])  # `a as b` exports `b`
        for m in CJS_OBJECT.finditer(line):
            for item in m.group(1).split(","):
                key = item.split(":")[0].strip()  # `a: b` exports `a`
                if re.fullmatch(NAME, key):
                    names.append(key)
    return sorted(set(names))


def has_word(text: str, word: str) -> bool:
    return re.search(rf"(?<![\w$]){re.escape(word)}(?![\w$])", text) is not None


def import_stem(path: str) -> str:
    """A path's file name without extensions; for an `index.*` file its folder's name, which imports use."""
    parts = path.rstrip("/").split("/")
    stem = parts[-1].split(".")[0]
    if stem == "index" and len(parts) > 1:
        return parts[-2].split(".")[0]
    return stem
