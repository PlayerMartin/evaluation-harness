# Harbor 0.26 (verified 2026-11-17)

- `harbor trials start -c a.yaml -c b.yaml` merges configs in order; with `-c`, `--trial-name` is ignored, so set
  `trial_name` in the YAML.
- The trial dir is always `trials_dir / trial_name`, and `trial_name` is the Docker Compose project name
  (`<trial_name>__env`, `<trial_name>__verifier__...`). Concurrent trials with the same `trial_name` recreate each
  other's containers.
- `harbor task start-env` applies no network policy and by default (`--all`) uploads `solution/` and `tests/`; use
  only with `--no-all`, for inspection.
- `harbor lint` validates a task dir.
- `[verifier] environment_mode = "separate"`: verifier runs in a fresh container from the task image.
- `[[verifier.collect]]` hooks run in the agent container after the agent phase; files written to `/logs/artifacts/`
  reach the verifier. Upstream SWE-bench Pro has `collect = []`, which must be removed first.
- SWE-bench Pro with separate verifier + patch collect: oracle 1.0 on 21/21 tasks (all 11 repos), no-op 0.0.
- `[environment.healthcheck]` runs in the agent container after start, before agent setup, repeated until exit 0
  (else the trial fails after `retries`, default 3) (source read 2026-12-05).
- Collect hooks are best-effort: a failing or timed-out hook is only a warning in `trial.log` (source read
  2026-12-05).
- The verifier ignores the test script's exit code; only the reward file counts (source read 2026-12-05).
- Signals to `harbor trials start` (2026-12-05): SIGINT (Ctrl-C) → trial cancelled, `CancelledError` in
  `result.json`, containers removed. SIGHUP (terminal closed) → Harbor dies at once, no `result.json`, the
  container and the agent in it keep running. A shell's background jobs start with SIGINT ignored.
- Verifier reward goes to `/logs/verifier/reward.txt`. The agent sees `instruction.md`, never `solution/`/`tests/`.
- Custom agent: subclass `BaseInstalledAgent` (options model; mount host dirs; copy dirs with `upload_dir`). Its
  `MODEL_CONNECTION` is `None`, so the endpoint must be in `agent.extra_allowed_hosts`.
- Agent phase `no-network` + `extra_allowed_hosts`: endpoint reachable; GitHub, PyPI, raw IPs blocked. `docker exec`
  into the container inherits the lock.
- `environment.delete: true` removes only images Harbor built (`--rmi local`), not pulled ones.
- The trial dir also gets `config.json` and `lock.json`; artifacts land in `artifacts/logs/artifacts/` (e.g.
  `model.patch`). Config `mounts` apply to the agent container only, never the separate verifier (2026-12-05).
- `dataset.toml` references registry packages (`org/name` + digest): unusable for local splits.
