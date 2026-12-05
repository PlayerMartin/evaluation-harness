# 04 Pi agent

Every trial runs the same Pi with the harness the setup describes, and nothing else. The harness under test is
exactly the Pi agent dir built for the run.

## Requirements

- **AGENT-1** One Pi version is pinned for the whole project; every run and benchmark uses it.
- **AGENT-2** Pi is built once on the host by `evalharness build-pi` and made available read-only in the trial
  container; never installed during a trial. `run` fails before any trial if it isn't built.
- **AGENT-3** A new run builds `<run-dir>/pi-agent/` (what `PI_CODING_AGENT_DIR` points to), containing only:
  - `models.json`: one provider with id `endpoint`, built from the setup's `endpoint` (API key as an env variable
    reference), and a model from `model` (`id`, context window, `max_tokens`, reasoning on);
  - `settings.json`: provider `endpoint` and the model as default, `thinking` as default thinking level;
  - a copy of each extension in `agent.extensions`, at `extensions/<basename>`;
  - the turn-limit extension if `agent.max_turns` is set (AGENT-10).

  Every other Pi setting (compaction, retries, tools) is Pi's default.
- **AGENT-4** The agent dir works on the host as is: `PI_CODING_AGENT_DIR=<run-dir>/pi-agent pi` starts the same
  harness.
- **AGENT-5** Each attempt gets its own writable copy of the agent dir (Pi writes state files into it).
- **AGENT-6** A resumed run reuses its agent dir; it is not rebuilt from the extension paths.
- **AGENT-7** An extension is a directory (`index.ts`, or `package.json` declaring `pi.extensions`) or a single
  `.ts` file, loaded by Pi's own discovery.
- **AGENT-8** Every extension path exists; no two extensions share a basename (compared without `.ts`).
- **AGENT-9** Extensions are self-contained (needed npm packages inside their directory) and copied as is.
  EvalHarness installs nothing and doesn't interpret them.
- **AGENT-10** A turn is one model reply plus the tool calls it makes. With `agent.max_turns` set, a built-in
  extension ends the Pi run when that many turns have completed, adding no prompt text. This is a normal end,
  never an EXEC-6 error.
- **AGENT-11** A run ended by the turn limit is graded like any finished run (EXEC-5).
- **AGENT-12** Pi runs non-interactively in the task's working directory with the task instruction as the prompt,
  verbatim. EvalHarness adds no prompt text.
- **AGENT-13** The agent phase uses the task's network policy, plus the hostname of `endpoint.base_url` as the only
  extra allowed host.
- **AGENT-14** Pi's session is the transcript: system prompt, task prompt, every reply with its thinking and tool
  calls, every tool result. One jsonl per attempt, saved as `attempt-<n>/pi-session.jsonl`; it is the source of
  token and turn counts (RES-4) and of transcript analysis.
- **AGENT-15** Pi's exit code and stderr are saved as `attempt-<n>/agent/pi-exit-code` and `agent/pi-stderr.txt`
  (EXEC-6, EXEC-20). No exit code means Harbor stopped Pi (agent timeout).

## Scenarios

- **Extension loaded** (AGENT-3, 7): setup lists a directory extension → in the attempt, the agent dir copy contains
  it and the Pi session shows it loaded.
- **Local reproduction** (AGENT-4): finished run → `PI_CODING_AGENT_DIR=<run-dir>/pi-agent pi` on the host starts
  with the same model, thinking level and extensions.
- **Name clash** (AGENT-8): extensions `a/tools` and `b/tools` → `run` fails before any trial, naming the clash.
- **Turn limit** (AGENT-10, 11): `max_turns: 5`, task unsolved in 5 turns → `turns` = 5 (RES-4), Pi exits 0, the
  verifier grades what's left, the prompt never mentions a limit.
- **No network** (AGENT-13): agent phase without network → connecting to any host but the endpoint fails.
