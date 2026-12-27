# AGENTS.md

`specs/` defines **what** to build; this file defines **how**.

## Rules

- Implement exactly the spec. Unclear or wrong spec → ask, don't guess. Behaviour changes start in the spec.
- Keep it stupid simple: the simplest code that meets the spec wins, even if longer.
- Code reads top to bottom: any flow is followable via plain function calls, no layers or indirection.
- Abstract only on the second use: one implementation = no interface, base class, factory or option.
- Never stage, commit or push; only the developer does.

## Worktrees

Use one when prompted, or on your own for a large change (e.g. a new extension); otherwise work in the main checkout.

1. Start, in the main checkout: `uv run python scripts/worktree.py add <name>` creates `.worktrees/<name>` on branch
   `<name>`. `runs/`, `.cache/`, `datasets/*/tasks/` and `.env` are links to the main checkout's; `.venv` is its own.
2. Smoke runs need no setup. Rerun `prepare` only if the change affects its output: it replaces the `tasks/` link with
   a local copy. Docker images and `.cache/` are shared by version: a change to how they are built needs a new version.
   Real experiments run only from the main checkout.
3. Hand over: Done means passes → leave changes unstaged, name the worktree path, stop. The developer commits.
4. Merge only when explicitly told to. Uncommitted changes → stop. `git rebase main` in the worktree (conflict →
   `--abort` and report), rerun Done means if it moved the branch (fails → fix, back to 3), then
   `git merge --ff-only <name>` in the main checkout.
5. Clean up after the merge, in the main checkout: `uv run python scripts/worktree.py remove <name>`. Never delete a
   worktree by hand: a recursive delete can follow the links and wipe the main checkout's data.

## Python 3.12

- Use: module-level functions, `pathlib`, f-strings, `json`, `subprocess`, `ThreadPoolExecutor`, `argparse`,
  early returns.
- Entities are `@dataclass(frozen=True)` and may hold logic closely tied to their own data (rich domain model):
  methods and `@property` that compute from their fields, without I/O. No stateful service objects.
- Exception: input files we validate (the run setup) are pydantic `BaseModel`s with
  `ConfigDict(extra="forbid", frozen=True)`, whose types and `Field` constraints replace hand-written checks. Same
  rules otherwise: no validators beyond `Field`/`Annotated` constraints, logic only as `@property` or methods.
- LINQ-style is fine: comprehensions, `sum`/`any`/`all`/`min`/`max`/`sorted` with `key=`. No nested
  comprehensions or chains that read inside out; use a `for` loop instead.
- Avoid: inheritance, ABCs, Protocols (sole exceptions: the Harbor agent subclass and pydantic `BaseModel`, see
  above); decorators beyond `@dataclass`, `@property` and pytest's; metaclasses, descriptors, dunder magic; dynamic
  imports, entry points, registries (sole exception: the extension list, see Design); global mutable state,
  monkeypatching, `functools` tricks, walrus; `asyncio` (unless Harbor's agent interface requires it); `shell=True`.
- Style: PEP 8 names (`snake_case`, `PascalCase` classes, `UPPER_CASE` constants); absolute imports; type hints on
  all signatures and fields, modern syntax (`list[str]`, `X | None`), no `Any` where a real type exists;
  `encoding="utf-8"` on every text read and write, plus `newline="\n"` on every text write.
- Line endings: every file is LF (`.gitattributes`), also on Windows. Python's `write_text` without `newline="\n"`
  writes CRLF there, including in throwaway edit scripts; use the Edit tool, `sed`, or `newline="\n"`.
- Dependencies: stdlib + `pyyaml`, `tomlkit`, `python-dotenv`, `pydantic`, `harbor`, `pyarrow`, `unidiff`. New ones need
  user approval.

## Design

- Pure logic (split, outcome classification, token sums, setup checks) has no I/O; I/O stays at the edges.
- Extensions hook in through `evalharness.extension.Extension`, a dataclass of optional functions (AGENT-19). The
  explicit list in `extensions/__init__.py` is the only registry; only `cli.py` imports it and passes it on. Base code
  never names or imports an extension; extensions import base code. Hooks only for what an extension uses today.
- Data is passed as arguments; no hidden state or singletons. Names use spec terms (trial, attempt, outcome,
  stratum, run dir).

## Harbor

- Attempt = subprocess `harbor trials start -c <config.yaml>`, output logged into the attempt dir; results read
  from Harbor's trial dir.
- The Harbor and Docker commands are parameters (default `["harbor"]`, `["docker"]`) so tests can substitute fakes.

## Run dirs

- New runs, `runs/log.jsonl` and the cleanup logs are written to `runs/`; a run stays there while unfinished or in use.
- When finished, move it by hand: a dev baseline run to `runs/dev-baselines/`, every other run (probes,
  acceptance, verifier checks, pilots) to `runs/archive/`. Fix the paths that cite it (notes, `*.txt` command files,
  specs).
- `regrade` and resume take a run dir wherever it is.

## Errors and output

- Expected failures raise `EvalHarnessError` naming the file, key or task. Validate everything before the first
  trial. The CLI prints the message and exits 1, no traceback.
- Broad `except` only at the attempt boundary, where it becomes an infrastructure error (EXEC-6).
- `print` only: one line per finished trial, one summary line. No logging framework, colours, progress bars.
- `outcome.json`/`summary.json` with `indent=2`, `results.jsonl` one compact line per record. Write to a temp file,
  then `os.replace`.

## Comments

Why, never what. Module docstring: one line max. Cite spec rules where implemented: `# EXEC-6: ...`.

## Tests

- `pytest`; one `test_<scenario>` per spec scenario, requirement IDs in the docstring.
- No network, Docker or real Harbor: `tmp_path` + a fake Harbor script writing what a real trial writes.
- Real Harbor smoke run (one task, one repetition) is manual.

## Done means

`uv run ruff format && uv run ruff check && uv run pyright && uv run pytest` all pass.
