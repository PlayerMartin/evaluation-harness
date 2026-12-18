# 04 Pi agent

Every trial runs the same Pi with the harness the setup describes, and nothing else. The harness under test is
exactly the Pi agent dir built for the run.

## Requirements

- **AGENT-1** One Pi version is pinned for the whole project; every run and benchmark uses it.
- **AGENT-2** `evalharness prepare` builds the Docker image `evalharness-pi:<version>` from
  `src/evalharness/pi_image/`, unless it exists: Node v22.23.5, checksum-verified, with Pi installed by its npm,
  twice: `/glibc` (official build) and `/musl` (unofficial musl build, plus a libstdc++ new enough for it, since
  Alpine 3.18's is too old). The host needs only Docker, on Linux or Windows. In the trial container the image is
  mounted read-only at `/opt/pi` (a Docker image mount) and its launcher `/opt/pi/pi` runs Pi on that Node: `/musl`
  if the container has the musl loader (Alpine), else `/glibc`; never the image's own Node (too old: NodeBB has
  v18). Nothing is installed during a trial. `run` fails before any trial if the image doesn't exist.
- **AGENT-3** A new run builds `<run-dir>/pi-agent/` (what `PI_CODING_AGENT_DIR` points to), containing only:
  - `models.json`: one provider with id `endpoint`, built from the setup's `endpoint` (API key as an env variable
    reference), and a model from `model` (`id`, context window, `max_tokens`, reasoning on);
  - `settings.json`: provider `endpoint` and the model as default, `thinking` as default thinking level, and a
    retry budget of 10 retries, 2 s base delay, 60 s maximum delay (`retry.maxRetries`, `baseDelayMs`,
    `maxAgentDelayMs`): backoff 2, 4, 8, 16, 32 s then 60 s, about 6 min in all. Pi's default (3 retries, 14 s) gives
    up during the 429 bursts of a shared endpoint, which allows fewer parallel requests than the run's concurrency
    needs whenever others use the key;
  - a copy of each extension in `agent.extensions`, at `extensions/<basename>`.

  Every other Pi setting (compaction, provider-level retries, tools) is Pi's default.
- **AGENT-4** The agent dir works on the host as is: `PI_CODING_AGENT_DIR=<run-dir>/pi-agent pi` starts the same
  harness.
- **AGENT-5** Each attempt gets its own writable copy of the agent dir (Pi writes state files into it).
- **AGENT-6** A resumed run reuses its agent dir; it is not rebuilt from the extension paths.
- **AGENT-7** An extension is a directory (`index.ts`, or `package.json` declaring `pi.extensions`) or a single
  `.ts` file, loaded by Pi's own discovery.
- **AGENT-8** Every extension path exists; no two extensions share a basename (compared without `.ts`).
- **AGENT-9** Extensions are self-contained (needed npm packages inside their directory, as the container has no
  internet) and copied with every symlink replaced by what it points to, so a `node_modules` linked from elsewhere
  works too. A symlink to nothing fails `run` before any trial, naming the extension. EvalHarness installs nothing
  and doesn't interpret them.
- **AGENT-10** A turn is one model reply plus the tool calls it makes; a failed request (`error` reply, e.g. a 429
  Pi retries) is no turn. The built-in extension
  `src/evalharness/extensions/turn_limit.ts` ends the Pi run when 100 turns (a constant in the file) have completed.
  After turn 99 it appends one fixed last-turn notice to the context (a `custom_message` entry, sent to the model as
  a user message after that turn's tool results, so the model reads it while writing turn 100): this turn is the
  last, and its tool calls still run. The notice
  never starts a turn itself: if turn 99 ends the run (no tool call), the run ends there. It adds no other prompt
  text. A setup uses it by listing it in `agent.extensions`, like any extension (default: no limit). Its end is a
  normal end, never an EXEC-6 error.
- **AGENT-11** A run ended by the turn limit is graded like any finished run (EXEC-5).
- **AGENT-12** Pi runs non-interactively in the task's working directory with the task instruction as the prompt,
  verbatim. EvalHarness adds no prompt text; a listed built-in extension adds only what its requirement states
  (AGENT-10, AGENT-16, AGENT-17).
- **AGENT-13** The agent phase uses the task's network policy, plus the hostname of `endpoint.base_url` as the only
  extra allowed host.
- **AGENT-14** Pi's session is the transcript: system prompt, task prompt, every reply with its thinking and tool
  calls, every tool result. One jsonl per attempt, saved as `attempt-<n>-<token>/pi-session.jsonl`; it is the source of
  token and turn counts (RES-4) and of transcript analysis.
- **AGENT-15** Pi's exit code and stderr are saved as `attempt-<n>-<token>/agent/pi-exit-code` and `agent/pi-stderr.txt`
  (EXEC-6, EXEC-20). No exit code means Harbor stopped Pi (agent timeout).
- **AGENT-16** The built-in extension `src/evalharness/extensions/todo.ts` adds one tool, `todo_write`, shaped like
  Claude Code's `TodoWrite`: its argument `todos` is the complete list, each item `{content, status}` with status
  `pending`, `in_progress` or `completed`; each call replaces the previous list. It keeps no state: the result is the
  line `Todo list (<completed>/<total> completed):` followed by one line per item (`[ ]` pending, `[>]` in progress,
  `[x]` completed), or `Todo list cleared.` for an empty list, and carries the list as `details.todos`, so the
  session holds every version (AGENT-14). Prompt text it adds: the tool's description, its one-line prompt snippet
  and one guideline (use it for 3 or more steps or requirements, write the list first, one item in progress, mark
  each completed at once), fixed strings in the file. It sends no messages and never starts a turn. A setup uses it
  by listing it in `agent.extensions` (default: no todo tool).
- **AGENT-17** The built-in extension `src/evalharness/extensions/bash_timeout.ts` gives every `bash` call without
  its own `timeout` argument a timeout of 600 s (a constant in the file); a timeout the model sets is kept. Pi's
  `bash` has none by default, so a command that never ends (a server started in the foreground, an install the
  model wraps in retry loops against the blocked network) holds the agent until the trial's timeout. On timeout Pi
  kills the command's process group and the result is the output so far plus `Command timed out after 600 seconds`;
  the run goes on. A job the command starts in the background (`server &`) returns at once and keeps running. The
  session records the call's arguments as the model wrote them. It adds no prompt text, sends no messages and never
  starts a turn. A setup uses it by listing it in `agent.extensions` (default: no timeout).

## Scenarios

- **Extension loaded** (AGENT-3, 7): setup lists a directory extension → in the attempt, the agent dir copy contains
  it and the Pi session shows it loaded.
- **Built on Windows** (AGENT-2): `prepare` on Windows with Docker Desktop → image `evalharness-pi:<version>`
  exists; a trial on that host starts Pi from it.
- **Alpine task** (AGENT-2): trial of an Alpine (musl) task image → Pi starts on `/opt/pi/musl`.
- **Local reproduction** (AGENT-4): finished run → `PI_CODING_AGENT_DIR=<run-dir>/pi-agent pi` on the host starts
  with the same model, thinking level and extensions.
- **Name clash** (AGENT-8): extensions `a/tools` and `b/tools` → `run` fails before any trial, naming the clash.
- **Turn limit** (AGENT-10, 11): turn limit listed, task unsolved in 100 turns → `turns` = 100 (RES-4), Pi exits 0, the
  verifier grades what's left, request 100 ends with the last-turn notice and no earlier request mentions a limit.
- **Done before the limit** (AGENT-10): the model replies without a tool call in turn 99 → the run ends after 99 turns;
  the notice is in the session but no request 100 is made.
- **Todo tool** (AGENT-16): todo listed → the model calls `todo_write` with 3 items, 1 completed → the result
  starts `Todo list (1/3 completed):` and lists the 3 items; its `details.todos` equals the argument.
- **Rate limited** (AGENT-10): a reply fails with 429 and Pi's retry succeeds → the agent still gets 100 turns.
- **Long rate limit** (AGENT-3): the endpoint answers 5 requests in a row with 429 → Pi waits 2, 4, 8, 16, 32 s and
  the 6th request succeeds; with Pi's default it gives up after the 4th.
- **No network** (AGENT-13): agent phase without network → connecting to any host but the endpoint fails at once
  (HTTP, HTTPS or a raw IP: reset within a second); the endpoint answers.
- **Bash timeout** (AGENT-17): bash timeout listed, the model runs `sleep 30` with the timeout lowered to 5 s → the
  result ends `Command timed out after 5 seconds` after 5 s and no `sleep 30` process is left; a call with
  `timeout: 20` running 8 s finishes; `sleep 1000 &` returns at once and the process keeps running.
