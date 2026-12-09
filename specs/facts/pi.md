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
