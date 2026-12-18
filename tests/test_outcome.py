import pytest

from evalharness.outcome import AttemptFiles, Reply, classify, trial_record, warnings

TRIAL = "instance_NodeBB__NodeBB-00c7-vnan__r1"
TASK = "instance_NodeBB__NodeBB-00c7-vnan"


def reply(stop: str = "toolUse", error: str = "", output: int = 50) -> Reply:
    return Reply(stop_reason=stop, error_message=error, input=1000, output=output, cache_read=800, cache_write=0)


def attempt(
    reward: float | None = 1.0,
    replies: list[Reply] | None = None,
    exception: str | None = None,
    agent_started: bool = True,
    exit_code: int | None = 0,
    stderr: str = "",
    trial_log: str = "",
) -> AttemptFiles:
    """An attempt as Harbor and Pi leave it; by default a passed one."""
    result: dict[str, object] = {"verifier_result": {"rewards": {"reward": reward}} if reward is not None else None}
    if agent_started:
        result["agent_execution"] = {"started_at": "2026-12-05T10:00:00"}
    if exception:
        result["exception_info"] = {"exception_type": exception, "exception_message": f"{exception} happened\ndetails"}
    return AttemptFiles(
        result=result,
        replies=tuple(replies if replies is not None else [reply(), reply("stop")]),
        pi_exit_code=exit_code,
        pi_stderr=stderr,
        trial_log=trial_log,
    )


def test_solved() -> None:
    """EXEC-5, RES-3, RES-4: reward 1.0 -> passed; counts summed over the session."""
    record = trial_record(TRIAL, TASK, attempt())
    assert record.outcome == "passed"
    assert (record.reward, record.error) == (1.0, None)
    assert (record.input_tokens, record.cache_read_tokens, record.output_tokens, record.turns) == (
        3600,
        1600,
        100,
        2,
    )  # input = input + cacheRead + cacheWrite


def test_turn_limit() -> None:
    """EXEC-5, AGENT-11, RES-4: turn limit with a wrong patch -> failed; the aborted reply is no turn."""
    replies = [reply(), reply(), reply(), reply("aborted", output=0)]
    record = trial_record(TRIAL, TASK, attempt(reward=0.0, replies=replies))
    assert (record.outcome, record.turns, record.error) == ("failed", 3, None)


def test_rate_limited() -> None:
    """RES-4, AGENT-10: a 429 error reply mid-session, then Pi's retry succeeds -> not counted in turns."""
    replies = [reply(), reply("error", error="429: rate limit exceeded", output=0), reply(), reply("stop")]
    record = trial_record(TRIAL, TASK, attempt(replies=replies))
    assert (record.outcome, record.turns, record.error) == ("passed", 3, None)


def test_agent_timeout() -> None:
    """EXEC-5, AGENT-15: Harbor stopped Pi (no exit code) and the verifier graded 0.0 -> failed, not error."""
    files = attempt(reward=0.0, exception="AgentTimeoutError", exit_code=None)
    assert classify(files) == (0.0, None)


@pytest.mark.parametrize(
    ("files", "expected"),
    [
        (AttemptFiles(None, None, None, "", ""), "harbor: Harbor wrote no result.json"),
        (attempt(reward=None, exception="DockerPullError", agent_started=False), "environment: DockerPullError: "),
        (attempt(reward=0.0, replies=[reply("error", "503: overloaded")]), "provider: 503: overloaded"),
        (attempt(reward=0.0, replies=[reply("error", "429: slow down")]), "provider: 429"),
        (attempt(reward=0.0, replies=[reply("error", "Connection error.: reset")]), "provider: Connection error."),
        (attempt(reward=0.0, replies=[reply("error", "400: context too long")]), "request: 400: context too long"),
        (attempt(reward=0.0, exit_code=1, stderr="Failed to load extension x"), "extension: Pi exited with code 1"),
        (attempt(reward=None), "verifier: no reward"),
        (attempt(reward=0.5), "verifier: reward 0.5 is neither 0.0 nor 1.0"),
        (attempt(reward=1.0, exception="RuntimeError"), "harbor: RuntimeError: RuntimeError happened"),
    ],
)
def test_error_classes(files: AttemptFiles, expected: str) -> None:
    """EXEC-6: each class, even when the verifier gave a reward; messages are one line."""
    reward, error = classify(files)
    assert reward is None
    assert error is not None and error.startswith(expected) and "\n" not in error


def test_first_match_wins() -> None:
    """EXEC-6: a provider error before an extension crash and a missing reward -> provider."""
    files = attempt(reward=None, replies=[reply("error", "502: bad gateway")], exit_code=1)
    assert classify(files)[1] == "provider: 502: bad gateway"


def test_provider_error() -> None:
    """EXEC-6 scenario: session ended on HTTP 503 after Pi's retries, verifier gave 0.0 -> error, rerun listed."""
    record = trial_record(TRIAL, TASK, attempt(reward=0.0, replies=[reply(), reply("error", "503: down")]))
    assert (record.outcome, record.reward, record.needs_rerun) == ("error", None, True)
    assert record.turns == 1  # RES-5: counts kept for an error with a session; RES-4: the 503 reply is no turn


def test_thinking_only_reply() -> None:
    """EXEC-5 scenario, EXEC-20: a reply spends max_tokens on thinking, verifier gives 0.0 -> failed, no re-run,
    one warning naming the cut."""
    files = attempt(reward=0.0, replies=[reply(), reply("length", output=64000)])
    record = trial_record(TRIAL, TASK, files)
    assert (record.outcome, record.reward, record.needs_rerun) == ("failed", 0.0, False)
    assert warnings(files) == ["last reply cut at max_tokens (stop reason length, 64000 output tokens)"]


def test_error_before_agent() -> None:
    """RES-5: failed at image pull, no session -> reward, tokens and turns null; error names the environment."""
    files = AttemptFiles(
        result={"exception_info": {"exception_type": "ImagePullError", "exception_message": "manifest unknown"}},
        replies=None,
        pi_exit_code=None,
        pi_stderr="",
        trial_log="",
    )
    record = trial_record(TRIAL, TASK, files)
    assert (record.reward, record.input_tokens, record.output_tokens, record.turns) == (None, None, None, None)
    assert record.error == "environment: ImagePullError: manifest unknown"


def test_warnings() -> None:
    """EXEC-20: a failed collect hook and an extension error are warnings; the outcome stays passed."""
    log = (
        "DEBUG Running collect hook in service 'main': 'git diff'\n"
        "WARNING Collect hook in service 'main' exited with code 128: 'git diff'. stdout:  stderr: bad ref\n"
    )
    files = attempt(stderr="Extension error (tools.ts): boom\n", trial_log=log)
    assert classify(files) == (1.0, None)
    assert [w.split(":")[0] for w in warnings(files)] == ["collect hook failed", "Pi"]
