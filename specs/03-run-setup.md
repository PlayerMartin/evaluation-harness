# 03 Run setup

One file describes one experiment completely: what to run, against which model, with which harness.

```yaml
name: glm-baseline-dev
dataset: deepswe                # a prepared dataset
split: dev                      # dev | eval
repetitions: 3                  # trials per task
concurrency: 3                  # attempts running at once
endpoint:
  base_url: https://llm.ai.e-infra.cz/v1
  api: openai-completions       # Pi provider API type
  api_key_env: E_INFRA_API_TOKEN
model:
  id: glm-5.3-flash
  context_window: 1000000
  max_tokens: 64000             # per model reply
  thinking: high                # off | low | high | xhigh | max
agent:
  extensions:                   # default: none
    - ../src/evalharness/extensions/turn_limit   # built-in (AGENT-10)
    - ../src/evalharness/extensions/bash_timeout # built-in (AGENT-17)
    - ../extensions/my-extension
    - ../extensions/single-file.ts
  features:                     # default: none (SETUP-11)
    my-extension: true
```

## Requirements

- **SETUP-1** A run setup is one self-contained YAML file. It MUST NOT include or reference other config files;
  extensions are its only external paths.
- **SETUP-2** All fields are required except `agent.extensions` and `agent.features` (defaults above).
- **SETUP-3** An unknown key is an error.
- **SETUP-4** Relative paths resolve against the setup file's directory.
- **SETUP-5** `name` is usable in a directory name. Each new run gets `runs/<name>-<YYYYMMDD-HHMMSS>/` (local start
  time), so a setup can be run many times.
- **SETUP-6** `split` ∈ {`dev`, `eval`}; `repetitions`, `concurrency` ≥ 1.
- **SETUP-7** The API key is read from the env variable `api_key_env`; `.env` in the project root is loaded if
  present, and the real environment wins over it. The key reaches the container only as an environment variable
  and MUST NOT appear in any file in the run dir.
- **SETUP-8** `thinking` is passed to Pi as its thinking level and reaches the endpoint verbatim as
  `reasoning_effort` (`off` as `none`), via the model's `thinkingLevelMap`. Only levels every cerit model accepts
  are allowed (facts/cerit.md). No separate thinking budget is sent, so `max_tokens` is the only limit on a reply.
- **SETUP-9** The setup MUST NOT set the Pi version (AGENT-1), task timeouts, resources or network policy.
- **SETUP-10** The whole setup, including the extension checks of AGENT-8, is validated before any trial starts.
- **SETUP-11** `agent.features` maps an extension's name to `true` or `false` (default `false`). It is only for the
  extensions that need something prepared before a run (AGENT-19): those must be listed in `agent.extensions` and set
  to `true`. One without the other is an error, as is a name no such extension has.

## Scenarios

- **Typo** (SETUP-3, 10): key `repetitons` → `run` fails before any trial, naming the key.
- **Run twice** (SETUP-5): `name: baseline` run twice → `runs/baseline-<t1>/` and `runs/baseline-<t2>/`.
- **List and key** (SETUP-11): an extension that needs preparation is only listed, or only set to `true` → `run` fails
  before any trial, naming both places.
- **Missing key** (SETUP-7, 10): `api_key_env` set neither in env nor `.env` → fails before any trial, naming it.
- **No secret on disk** (SETUP-7): finished run → the key's value occurs nowhere in the run dir.
