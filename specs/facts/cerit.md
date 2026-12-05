# cerit endpoint (`https://llm.ai.e-infra.cz/v1`, key `E_INFRA_API_TOKEN`)

- Max 3 parallel requests per key, across all processes (2026-11-17). The 4th gets HTTP 429 `max_parallel_requests`
  within ~1 s, although the server reports a limit of 4.
- Prefix caching (2026-12-05): `usage.prompt_tokens_details.cached_tokens` (hit) and cerit-only
  `created_cache_tokens` (written); `prompt_tokens` is the full prompt. Cached counts are multiples of 128. Pi
  ignores `created_cache_tokens` (`cacheWrite` = 0). Real 113/121-turn glm-5.3-flash trials: 93% cache hits.
- Thinking cap: only `thinking_token_budget` (vLLM) works, exactly. `enable_thinking`, `thinking: {type: disabled}`,
  `budget_tokens`, `chat_template_kwargs.thinking_budget` do nothing (2026-11-17).
- `reasoning_effort` (2026-12-05, direct and through Pi): glm-5.3-flash accepts any value; `low` thinks least, `max`
  most, `none` is ignored (thinks as much as with no field). deepseek-v4.1-flash accepts `none`, `low`, `high`,
  `xhigh`, `max` (`none` = no thinking) and rejects `minimal`/`medium` with HTTP 400. Pi run at each allowed level
  (SETUP-8): both models exit 0 with `stop`.
- Max effort, no budget: glm-5.3-flash and deepseek-v4.1-flash think a median ~39k tokens, so thinking-only replies
  can hit `max_tokens` 64000 (2026-12-04).
- `max_tokens` up to 1M accepted; honouring >64k unverified.
