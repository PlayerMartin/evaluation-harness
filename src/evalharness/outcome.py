"""A trial's outcome and record from its attempt dir (EXEC-5, EXEC-6, EXEC-19, EXEC-20, RES-3, RES-4)."""

import json
import re
from dataclasses import dataclass
from pathlib import Path

HTTP_STATUS = re.compile(r"(\d{3}): ")  # Pi's errorMessage: "<status>: <body>"
COLLECT_FAILED = re.compile(r"Collect hook in service '[^']*' (exited with code|failed)")
MESSAGE_LENGTH = 300
# RES-4: the turn limit's empty reply and failed requests (AGENT-10) are no turns
NO_TURN = ("aborted", "error")


@dataclass(frozen=True)
class Reply:
    """One model reply in Pi's session."""

    stop_reason: str
    error_message: str
    input: int
    output: int
    cache_read: int
    cache_write: int


@dataclass(frozen=True)
class Counts:
    """RES-4: token and turn counts of one or more Pi sessions."""

    input_tokens: int
    cache_read_tokens: int
    output_tokens: int
    turns: int


@dataclass(frozen=True)
class AttemptFiles:
    """What classification reads from an attempt dir (RES-1)."""

    result: dict[str, object] | None  # Harbor's result.json
    replies: tuple[Reply, ...] | None  # None: no Pi session
    pi_exit_code: int | None  # None: Pi didn't end on its own (AGENT-15)
    pi_stderr: str
    trial_log: str

    @property
    def exception_type(self) -> str | None:
        info = self.result.get("exception_info") if self.result else None
        return str(info["exception_type"]) if isinstance(info, dict) else None

    @property
    def exception_message(self) -> str:
        info = self.result.get("exception_info") if self.result else None
        return str(info["exception_message"]) if isinstance(info, dict) else ""

    @property
    def agent_started(self) -> bool:
        return bool(self.result and self.result.get("agent_execution"))

    @property
    def reward(self) -> float | None:
        verifier_result = self.result.get("verifier_result") if self.result else None
        rewards = verifier_result.get("rewards") if isinstance(verifier_result, dict) else None
        reward = rewards.get("reward") if isinstance(rewards, dict) else None
        return float(reward) if isinstance(reward, int | float) else None

    @property
    def cancelled(self) -> bool:
        """EXEC-15: Ctrl-C reached Harbor, so the attempt has no outcome."""
        return self.exception_type == "CancelledError"


@dataclass(frozen=True)
class TrialRecord:
    """RES-3; outcome.json and one line of results.jsonl."""

    trial_id: str
    task: str
    reward: float | None
    input_tokens: int | None
    cache_read_tokens: int | None
    output_tokens: int | None
    turns: int | None
    error: str | None

    @property
    def outcome(self) -> str:
        if self.error is not None:
            return "error"
        return "passed" if self.reward == 1.0 else "failed"

    @property
    def needs_rerun(self) -> bool:
        # EXEC-6: every error class is an infrastructure error, listed for a re-run (RES-10).
        return self.error is not None


def classify(files: AttemptFiles) -> tuple[float | None, str | None]:
    """(reward, None) for passed/failed, (None, "<class>: <message>") for error; first EXEC-6 match wins."""
    if files.result is None:
        return None, "harbor: Harbor wrote no result.json (see harbor.log)"
    if files.exception_type and not files.agent_started:
        return None, f"environment: {files.exception_type}: {short(files.exception_message)}"
    last = files.replies[-1] if files.replies else None
    if last and last.stop_reason == "error":
        status = HTTP_STATUS.match(last.error_message)
        # A connection failure has no status.
        provider = status is None or status.group(1) == "429" or status.group(1).startswith("5")
        return None, f"{'provider' if provider else 'request'}: {short(last.error_message)}"
    if files.pi_exit_code not in (None, 0):
        stderr = files.pi_stderr.strip().splitlines()[-1:] or ["no stderr"]
        return None, f"extension: Pi exited with code {files.pi_exit_code} ({short(stderr[0])})"
    reward = files.reward
    if reward not in (0.0, 1.0):
        return None, "verifier: no reward" if reward is None else f"verifier: reward {reward} is neither 0.0 nor 1.0"
    if files.exception_type and files.exception_type != "AgentTimeoutError":
        return None, f"harbor: {files.exception_type}: {short(files.exception_message)}"
    return reward, None


def count(replies: tuple[Reply, ...]) -> Counts:
    """RES-4"""
    return Counts(
        input_tokens=sum(r.input + r.cache_read + r.cache_write for r in replies),
        cache_read_tokens=sum(r.cache_read for r in replies),
        output_tokens=sum(r.output for r in replies),
        turns=sum(1 for r in replies if r.stop_reason not in NO_TURN),
    )


def trial_record(trial_id: str, task: str, files: AttemptFiles) -> TrialRecord:
    reward, error = classify(files)
    if files.replies is None:  # RES-5
        return TrialRecord(trial_id, task, reward, None, None, None, None, error)
    counts = count(files.replies)
    return TrialRecord(
        trial_id=trial_id,
        task=task,
        reward=reward,
        input_tokens=counts.input_tokens,
        cache_read_tokens=counts.cache_read_tokens,
        output_tokens=counts.output_tokens,
        turns=counts.turns,
        error=error,
    )


def warnings(files: AttemptFiles) -> list[str]:
    """EXEC-20: problems that don't change the outcome."""
    found = [
        f"collect hook failed: {short(line)}" for line in files.trial_log.splitlines() if COLLECT_FAILED.search(line)
    ]
    found += [f"Pi: {short(line)}" for line in files.pi_stderr.splitlines() if "Extension error" in line]
    last = files.replies[-1] if files.replies else None
    if last and last.stop_reason == "length":
        # A cut reply ends Pi's run; graded as failed (EXEC-5), it would otherwise pass for a plain wrong solution.
        found.append(f"last reply cut at max_tokens (stop reason length, {last.output} output tokens)")
    return found


def short(text: str) -> str:
    lines = text.strip().splitlines()
    line = lines[0] if lines else ""
    return line if len(line) <= MESSAGE_LENGTH else line[:MESSAGE_LENGTH] + "..."


def read_attempt(attempt_dir: Path) -> AttemptFiles:
    """EXEC-19: everything classification needs comes from the attempt dir."""
    result_path = attempt_dir / "result.json"
    session_path = attempt_dir / "pi-session.jsonl"
    exit_code_path = attempt_dir / "agent" / "pi-exit-code"
    result = None
    if result_path.is_file():
        try:
            result = json.loads(result_path.read_text(encoding="utf-8"))
        except ValueError:
            result = None  # half-written: Harbor was stopped while writing it
    exit_code = None
    if exit_code_path.is_file():
        text = exit_code_path.read_text(encoding="utf-8").strip()
        exit_code = int(text) if text.isdigit() else None
    return AttemptFiles(
        result=result if isinstance(result, dict) else None,
        replies=read_replies(session_path) if session_path.is_file() else None,
        pi_exit_code=exit_code,
        pi_stderr=read_text(attempt_dir / "agent" / "pi-stderr.txt"),
        trial_log=read_text(attempt_dir / "trial.log"),
    )


def read_messages(session_path: Path) -> list[dict[str, object]]:
    messages = []
    # Not splitlines(): it also splits at U+2028 and the like, which Pi writes unescaped inside a line.
    for line in session_path.read_text(encoding="utf-8").split("\n"):
        try:
            entry = json.loads(line)
        except ValueError:
            continue  # the last line can be cut off when Pi was stopped mid-write
        message = entry.get("message") if isinstance(entry, dict) else None
        if isinstance(message, dict):
            messages.append(message)
    return messages


def read_replies(session_path: Path) -> tuple[Reply, ...]:
    replies = []
    for message in read_messages(session_path):
        if message.get("role") != "assistant":
            continue
        usage = message.get("usage")
        usage = usage if isinstance(usage, dict) else {}
        replies.append(
            Reply(
                stop_reason=str(message.get("stopReason", "")),
                error_message=str(message.get("errorMessage") or ""),
                input=int(usage.get("input", 0)),
                output=int(usage.get("output", 0)),
                cache_read=int(usage.get("cacheRead", 0)),
                cache_write=int(usage.get("cacheWrite", 0)),
            )
        )
    return tuple(replies)


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
