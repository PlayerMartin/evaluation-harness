# Pi 1.5.2 (verified 2026-11-17, source read 2026-12-05)

- `PI_CODING_AGENT_DIR` = agent dir. Pi writes `trust.json`, `auth.json`, `models-store.json` into it: must be
  writable.
- Extensions auto-load from `extensions/x.ts`, `extensions/d/index.ts`, or `package.json` `pi.extensions`.
- Turn limit as an extension: count `turn_end`, call `ctx.abort()` after N. The session then ends with N replies
  plus one `aborted` reply (0 output tokens); exit code 0 with `--print --mode json`, but 1 (`This operation was
  aborted` on stderr) with plain `--print` (2026-12-05, real trial).
- `turn_end` handler returning `{entries: [...event.entries, {type: "custom_message", customType, content, display}]}`
  (no `continue`): the message is persisted as a `custom_message` entry and sent as a `user` message after that turn's
  tool results in the next request; if the turn had no tool call, no request follows (run ends, `stop`). Tool calls of
  the turn whose `turn_end` calls `ctx.abort()` have already run. Exit 0 with `--print --mode json`. With stdin
  left open (an inherited pipe), `--print` sent no request until killed; `< /dev/null` fixed it (2026-12-07, fake
  endpoint, host Pi 1.5.2 and `evalharness-pi:1.5.2`).
- Exit codes in `--print` mode (2026-12-05): an extension that throws in a handler → `Extension error (...)` on
  stderr, run continues, exit 0; one that calls `process.exit(n)` → exit n; one that fails to load → exit 1, no
  session.
- `errorMessage` of a failed request: `"<status>: <body>"` (e.g. `429: {...}`); connection failures have no status:
  `"Connection error."` plus the cause (source read 2026-12-05).
- Each reply records `provider`, `model`, `api`.
- Session jsonl: each assistant message has `stopReason` and `usage` (`input`, `output`, `cacheRead`, `cacheWrite`,
  `reasoning`, `totalTokens`, `cost`).
- `openai-completions` usage mapping: `cacheRead` = `prompt_tokens_details.cached_tokens` (fallbacks
  `prompt_cache_hit_tokens`, `cached_tokens`); `cacheWrite` = `prompt_tokens_details.cache_write_tokens` only;
  `input` = `prompt_tokens − cacheRead − cacheWrite`; `output` = `completion_tokens` (incl. thinking); `reasoning` =
  `completion_tokens_details.reasoning_tokens`.
- `stopReason`: `stop`/`end` → `stop`, `length` → `length`, `tool_calls` → `toolUse`, other finish reasons and failed
  requests → `error`, cancelled → `aborted`.
- Pi retries provider requests itself before ending a reply as `error`. Each failed try is still saved as an `error`
  reply and fires `turn_end`; a `context_edit` entry then drops it from the context before the retry (2026-12-05,
  real trial: a 429 mid-session).
- `maxTokens` = `contextWindow` = 1,000,000 → Pi sends `max_completion_tokens` 994,406: it lowers the cap so prompt +
  reply fit the context window (captured request, 2026-12-05).
- A reply without a tool call ends the run (`stop`); so does a `length` cut, even a thinking-only reply.
- A thinking budget is sent only if model compat sets `thinkingTokenBudgetField` (default: none). Pi's `high`
  budget is 16384; `xhigh` is clamped to `high`.
- `openai-completions` thinking level → `reasoning_effort` (captured requests, 2026-12-05): without
  `thinkingLevelMap`, `off` sends no field, `minimal`/`low`/`medium`/`high` are sent as is, `xhigh` and `max` are
  sent as `high`. A mapped value is sent verbatim (`off` too, if a string); `null` makes a level unsupported, and
  an unsupported level is clamped to the next supported one up.
- Default thinking level without `defaultThinkingLevel` in settings: `medium` (docs/settings.md, 2026-12-09). With
  deepseek-v4.1-flash on cerit that default fails (HTTP 400, facts/cerit.md).
- Never give a host-run Pi bash/read tools near benchmark data: DeepSeek searched the host for gold patches.
- `bash` takes an optional `timeout` in seconds, no default (`dist/core/tools/bash.js`, 1.5.2). On timeout Pi kills
  the command's process group and the tool result is an error: output so far plus `Command timed out after <n>
  seconds`. A background job (`cmd &`) doesn't hold the call: it returns at once and the job keeps running. Setting
  `event.input.timeout` in a `tool_call` handler applies; the session keeps the arguments as the model wrote them
  (2026-12-18, Pi 1.5.2 from `evalharness-pi:1.5.2` in `debian:12.15-slim`, fake endpoint scripting the calls).

## Extension hooks (source read 2026-12-17: 1.5.2 from `evalharness-pi:1.5.2`, `dist/core/extensions/types.d.ts`, `docs/`)

Every hook the harness-feature designs use exists in 1.5.2. Tried 2026-12-23 in a container with a fake endpoint, not yet
in a real trial: `before_agent_start` message (sent after the task prompt), `tool_result` content, `turn_end` and
`agent_before_settle` with `continue`, `setActiveTools` inside a tool (applies to the next request), a child `pi` with
`--no-extensions -e <file>`; a throwing `agent_before_settle` handler gives `Extension error` on stderr and exit 0. The host's global
`pi` is 0.87.1, not ours: read 1.5.2 from the image.

| Hook | 1.5.2 | Shape | Used by |
|---|---|---|---|
| `pi.on("tool_call")` | ✓ | returns `{block?, reason?, terminate?}`; to rewrite args, mutate `event.input` in place | P3 bash guard |
| `pi.on("tool_result")` | ✓ | returns `{content?, details?, structuredContent?, isError?, usage?}`; replacing `content` without `structuredContent` drops it. Typed events per built-in (`isBashToolResult`, …) | C1, A1, L1 |
| `pi.on("turn_end")` | ✓ | returns `{entries?, continue?}` (boundary result) | turn limit, A1 bash edits |
| `pi.on("agent_before_settle")` | ✓ | same `{entries?, continue?}`: may append entries and request one more run; skipped on abort. `agent_end` is not final (retries, queued messages follow) | V2, S2, H1 |
| `pi.on("session_start")`, `before_agent_start` | ✓ | `before_agent_start` may return `{message?, systemPrompt?}` | L1/L2 server start, prompt guidance |
| `pi.registerTool(def)` | ✓ | same name as a built-in (`read`, `bash`, `edit`, `write`, `grep`, `find`, `ls`) replaces it silently (docs "Overriding Built-in Tools"); `defaultActive: false` registers inactive | P1, T2, T3, L2, X1, P3 `submit_plan` |
| `pi.setActiveTools` / `getActiveTools` | ✓ | on `pi`, not `ctx`; the active set is what the model is told about | P3 |
| `ctx.modelRegistry.complete(model, {messages}, opts)` | ✓ | returns the `AssistantMessage` (with `usage`); example `custom-compaction.ts` | X1, V2, S2 |
| `pi.exec(cmd, args, opts)` | ✓ | runs a process | A1, T3 |
| `pi.appendEntry(customType, data)` | ✓ | writes a custom entry into the session | second-model token logging |
| `pi.sendMessage` / `sendUserMessage` | ✓ | inject a message | P3 "plan accepted" |

- Built-in `grep`, `find`, `ls` exist but are off; default tools `read`, `bash`, `edit`, `write`. Enable via settings
  `defaultTools: ["+grep", "+find", "+ls"]` or `--tools +grep,+find,+ls` (T1).
- `setActiveTools` between two requests of a run drops the endpoint's prompt cache: in 82 real DeepSeek trials the first
  request after it was 97.5% uncached (median), against 1.5% for the one before. Blocking calls in `tool_call` instead
  keeps the requests' prefix: same tools and system prompt, messages only added (2026-12-26, fake endpoint).
- `ModelRegistry` has no session access, so a `complete()` call's tokens are not in `pi-session.jsonl` unless the
  extension writes them (`appendEntry`) (inferred from the types, unverified).
- Agentic second sessions with tools (H1 test writer): no API; example `subagent/` spawns a child `pi` process.
- Examples shipped in 1.5.2: `todo.ts`, `plan-mode/`, `subagent/`, `custom-compaction.ts`, `tool-override.ts`,
  `truncated-tool.ts`.
