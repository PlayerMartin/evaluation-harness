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
- `[environment] docker_image` set: Harbor runs that image as is and ignores `environment/Dockerfile` unless the
  trial forces a build (`force_build`, default false); without it, Harbor builds the Dockerfile. A separate verifier
  without its own image or `tests/Dockerfile` uses the same choice (`environments/definition.py`
  `should_use_prebuilt_docker_image`, `models/task/verifier_mode.py`; source read 2026-12-18).
  - So a Dockerfile that changes a named image has no effect: SWE-bench-Live's history-stripping Dockerfile never
    ran in the dev baselines of 2026-12-13 and 2026-12-17, and agents read the fix from newer commits in up to 158
    of 215 trials. Its acceptance check passed because it built the Dockerfile itself.
- `[[verifier.collect]]` hooks run in the agent container after the agent phase; files written to `/logs/artifacts/`
  reach the verifier. Upstream SWE-bench Pro has `collect = []`, which must be removed first.
- SWE-bench Pro with separate verifier + patch collect: oracle 1.0 on 21/21 tasks (all 11 repos), no-op 0.0.
- `[environment.healthcheck]` runs in the agent container after start, before agent setup, repeated until exit 0
  (else the trial fails after `retries`, default 3) (source read 2026-12-05). Each run is cut at `timeout_sec`
  (default 30 s), and a timeout fails the trial at once, without a retry (source read 2026-12-15).
- `git stash create` in a fresh container can exit 1 the first time (it only refreshes git's file index) and 0 the
  second: SWE-rebench healthchecks then fail once, and Harbor's retry 5 s later passes. Seen in all 5 vue trials
  checked and directly in the image (2026-12-27). Whoever runs a healthcheck outside Harbor has to retry it too.
- Collect hooks are best-effort: a failing or timed-out hook is only a warning in `trial.log` (source read
  2026-12-05).
- The verifier ignores the test script's exit code; only the reward file counts (source read 2026-12-05).
- Signals to `harbor trials start` (2026-12-05): SIGINT (Ctrl-C) → trial cancelled, `CancelledError` in
  `result.json`, containers removed. SIGHUP (terminal closed) → Harbor dies at once, no `result.json`, the
  container and the agent in it keep running. A shell's background jobs start with SIGINT ignored.
- Harbor reads task files without an encoding (`instruction.md` in `models/task/task.py`): on Windows that's cp1252,
  so a UTF-8 instruction crashes Harbor before the trial (`UnicodeDecodeError`, no `result.json`) or, worse, reaches
  the agent garbled. With `PYTHONUTF8=1` it reads UTF-8 (2026-12-06). Dev split: 11 of 45 instructions aren't ASCII.
- Ctrl-C in a Windows console (2026-12-06): every Harbor attached to it cancels its trial (`CancelledError` in
  `result.json`) and removes its containers, as with SIGINT on Linux. In the parent Python process, Ctrl-C can't
  interrupt the main thread while it blocks on a future or lock, only during `time.sleep`.
- Verifier reward goes to `/logs/verifier/reward.txt`. The agent sees `instruction.md`, never `solution/`/`tests/`.
- Custom agent: subclass `BaseInstalledAgent` (options model; mount host dirs; copy dirs with `upload_dir`). Its
  `MODEL_CONNECTION` is `None`, so the endpoint must be in `agent.extra_allowed_hosts`.
- Agent phase `no-network` + `extra_allowed_hosts`: endpoint reachable; GitHub, PyPI, raw IPs blocked. `docker exec`
  into the container inherits the lock.
- How a blocked connection fails (oracle probe in a Live image, agent `no-network` + endpoint allowed, 2026-12-18):
  the egress sidecar redirects all TCP to a transparent proxy (gost) that allows by hostname, so the TCP connect
  succeeds and the proxy resets it: HTTPS and raw-IP HTTPS fail in 0.1 s (curl `SSL_ERROR_SYSCALL`, Node
  `ECONNRESET`), HTTP in 0.0 s (`Empty reply`); a non-HTTP TCP connect (port 22) "connects", then is closed after
  5 s (the proxy's sniffing timeout). DNS resolves every name; the endpoint answers (HTTP 401 without a key). One
  `npm view` takes 71 s to fail with npm's default retries (0.7 s with `--fetch-retries=0`): the slow failures in
  trials are npm's retry backoff per package (a plain `npm install` ~5 min) plus the model's own retry loops, not
  the network.
- Agent setup (`install`) runs under the environment's network policy; Harbor switches to the agent-phase policy
  only for the agent run. Upstream SWE-bench Pro: environment `public`, agent `no-network`, verifier `public`
  (source read 2026-12-06).
- Agent setup is cut at 360 s by default (`AgentSetupTimeoutError`); the trial config raises it with
  `agent.override_setup_timeout_sec` or `agent_setup_timeout_multiplier`. Environment start, build included, has its
  own limit, the task's `build_timeout_sec` (source read 2026-12-27).
- Config `mounts` take `type: bind`, `volume` or `image`; `read_only` can only be `true` or left out
  (`models/trial/config.py` `ServiceVolumeConfig`, source read 2026-12-27).
- A task without `docker_image` is built with `docker compose build` at every trial start, even if its Dockerfile is a
  single `FROM`; its image is named `<trial_name>__env-main` and removed with the trial. So a step outside Harbor that
  needs the task's container has to build the Dockerfile itself (source read, image names seen 2026-12-27).
- `environment.delete: true` removes only images Harbor built (`--rmi local`), not pulled ones.
- The trial dir also gets `config.json` and `lock.json`; artifacts land in `artifacts/logs/artifacts/` (e.g.
  `model.patch`). Config `mounts` apply to the agent container only, never the separate verifier (2026-12-05).
- `dataset.toml` references registry packages (`org/name` + digest): unusable for local splits.
