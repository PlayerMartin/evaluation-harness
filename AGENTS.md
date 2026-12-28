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

- New runs, `runs/log.jsonl` and the cleanup logs are written to `runs/`; a run stays there while it is unfinished, in
  use or not yet written up in the notes.
- Then move it by hand and fix the paths that cite it (notes, `*.txt` command files, specs):
  - `runs/dev-baselines/<run>`: dev baselines.
  - `runs/features/<feature>/<run>`: dev runs of a feature that a current result rests on.
  - `runs/features/<feature>/sanity/<run>`: the same for its runs on a few tasks (sanity datasets, pilots).
  - `runs/archive/`: every other run (superseded, broken, probes, acceptance, verifier checks).
- `regrade` and resume take a run dir wherever it is.

## Scheduler

One queue for everything that needs the endpoint or loads the machine: EvalHarness runs and local commands, one at a
time. Windows only. Behaviour: `specs/09-scheduler.md`. Every command is
`uv run --no-sync python scripts/scheduler/scheduler.py <command>`, from the main checkout or any worktree that has the
script; from any other folder add `--project <main>` after `--no-sync` and give the script's full path.

| Command | Effect |
|---|---|
| `list` | Running item, queue with estimated ends, last finished items, why the queue is paused or waits |
| `add <setup.yaml \| run-dir>` | Queue a run, or the resume of one; it runs in the checkout the path lies in |
| `add --name <name> [--hours <h>] -- <command>` | Queue a local command; runs in the current folder, without a shell |
| `move <id> <position>` | 1 = next; not for the running item |
| `remove <id>` | Take a waiting item out of the queue; its run dir stays |
| `requeue <id>` | Put a finished or failed item first again; a run resumes in its run dir |
| `stop` | End the running item now, put it first and pause the queue |
| `kill` | The same by force, only if `stop` doesn't work |
| `resume` | Continue a paused queue |
| `work` | Keep the queue going until Ctrl-C; runs in the developer's terminal, a running item survives its end |

- `list` is always fine. Change the queue (every other command) only when the developer asked for it.
- Start real runs and heavy local jobs (grading, analysis) through the queue, not by hand beside it: the scheduler waits
  for a run started by hand, but nothing stops one from starting while an item runs.
- `stop` and `kill` lose the work of the trials in progress; finished trials stay, and the run continues from them. A
  stopped command starts over.
- An item uses its checkout's files as they are while it runs, and every new trial loads `src/` again. So until it is
  finished: no edits to that checkout's `src/` or the item's setup, no `uv sync` there, no `prepare` of its dataset, no
  removal of the worktree, no moving of its run dir.
- Queued commands start Python with `uv run --no-sync python`.
- Output is in `runs/queue/<id>-<name>.log`. A run that ends with `error` trials counts as done; `list` shows how many.
  Nothing is retried.
- If the scheduler itself is broken: `taskkill /T /F /PID <number in runs/queue/<id>.pid>` ends the item, but leaves its
  containers.
- Changes to `scripts/scheduler/` in the main checkout are live within seconds, also for a running item: make them in a
  worktree and merge them alone, without changes to `src/`. Never edit `runs/queue.json` or `tests/scheduler_v1/`.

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
