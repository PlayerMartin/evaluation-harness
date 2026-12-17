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
- deepseek-v4.1-flash `reasoning_effort: medium` (2026-12-09): HTTP 400 `DeepSeek V4.1 reasoning_effort must be low,
  high, xhigh, max, or an integer within [1, 100] in chat_template_kwargs`. An integer as `reasoning_effort` (`"50"`)
  is rejected by the request schema (HTTP 400, literal error): the numeric effort is reachable only via
  `chat_template_kwargs`, which Pi does not send.
- Max effort, no budget: glm-5.3-flash and deepseek-v4.1-flash think a median ~39k tokens, so thinking-only replies
  can hit `max_tokens` 64000 (2026-12-04).
- `max_completion_tokens` 1,000,000 with a ~20k-token prompt and `reasoning_effort: max`: HTTP 200 for glm-5.3-flash
  and deepseek-v4.1-flash (2026-12-05). Whether a reply really runs past 64k tokens is unverified: the proxy config
  sets 64000 (below), and the largest reply in real trials was 41,455 tokens (glm-5.3-flash, no `length` stop in
  ~5,600 replies, 2026-12-09).
- Served deployments (`/v1/model/info`, 2026-12-09; `scripts/cerit_models.py`): LiteLLM proxy in front of
  `hosted_vllm`. glm-5.3-flash: `model_source` `https://huggingface.co/nvidia/GLM-5.3-Flash-NVFP4`, `quantization`
  `fp4`, `litellm_params.extra_body` `{max_tokens: 64000, max_completion_tokens: 64000, temperature: 1}`.
  deepseek-v4.1-flash: `https://huggingface.co/deepseek-ai/DeepSeek-V4.1-Flash-1017`, `fp8`, `extra_body`
  `{max_tokens: 64000, max_completion_tokens: 64000}`. Whether `extra_body` overrides a client's larger value is
  unverified. `deepseek-v4.1-flash-thinking` is the same backend with `chat_template_kwargs: {thinking: true}`.
- 2026-12-17: deepseek-v4.1-flash `model_source` is now `.../DeepSeek-V4.1-Flash-1214` (same name, same `fp8`,
  same `extra_body`); the docs still list 1017. `supported_openai_params` lacks `reasoning_effort` (glm-5.3-flash
  lists it), but replies still think, ~1.3–1.6× more per reply at `max` than with 1017, in fewer turns.
- Context window of glm-5.3-flash and deepseek-v4.1-flash: 1,048,576 tokens (2026-12-05). The server rejects a
  longer prompt with HTTP 400 `This model's maximum context length is 1048576 tokens`; `/v1/models` and
  `/v1/model/info` report `max_input_tokens` and `max_output_tokens` 1048576. The docs' model table
  (docs.cerit-sc.cz/en/docs/ai-as-a-service/llm-models) says Context 1M, Max output 64k for both.
