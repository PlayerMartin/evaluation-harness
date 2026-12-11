"""SBL-7: grade the verifier log as upstream's run_instance; runs in the task image with its own python3."""

# The image's python3 may predate 3.10, so annotations stay strings.
from __future__ import annotations

import json
import re
import sys
import traceback
from pathlib import Path

TESTS = Path("/tests")
VERIFIER = Path("/logs/verifier")
# Upstream's regex:
# https://github.com/microsoft/RepoLaunch/blob/c4b623d930f3728e5338664bb634021b98492cbf/launch/core/platforms/base.py#L22
ANSI_ESCAPE = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")


def clean_log(data: bytes) -> str:
    """The log as upstream's parsers got it from the terminal: invalid UTF-8 dropped, ANSI escapes and \\r removed.

    https://github.com/microsoft/RepoLaunch/blob/c4b623d930f3728e5338664bb634021b98492cbf/launch/core/platforms/linux.py#L94-L121
    """
    return ANSI_ESCAPE.sub("", data.decode("utf-8", errors="ignore")).replace("\r", "")


def run_parser(source: str, log: str) -> dict[str, str]:
    """As RepoLaunch's run_parser: exec the task's parser source, call parser(log); a falsy result is {}.

    https://github.com/microsoft/RepoLaunch/blob/c4b623d930f3728e5338664bb634021b98492cbf/launch/scripts/parser.py#L8-L52
    """
    namespace: dict[str, object] = {}
    exec(source, namespace)
    if "parser" not in namespace:
        raise NotImplementedError("Script must define 'parser' function")
    result = namespace["parser"](log)  # pyright: ignore[reportCallIssue]
    return result if result else {}


def resolve_test_case(case: str, statuses: dict[str, str]) -> str | None:
    """Upstream's: the key in ``statuses`` for the expected id ``case`` (exact, or a truncated legacy id).

    https://github.com/microsoft/SWE-bench-Live/blob/f04ca5c17493fea076b3ae0eee7d21916c074bda/evaluation/evaluation.py#L89-L99
    """
    if case in statuses:
        return case
    if case.count("[") > case.count("]"):
        matches = [k for k in statuses if k.split(maxsplit=1)[0] == case]
        if matches and len({statuses[k] for k in matches}) == 1:
            return matches[0]
    return None


def is_resolved(statuses: dict[str, str], fail_to_pass: list[str], pass_to_pass: list[str]) -> bool:
    """Upstream's run_instance decision, unchanged (status words matched by substring).

    https://github.com/microsoft/SWE-bench-Live/blob/f04ca5c17493fea076b3ae0eee7d21916c074bda/evaluation/evaluation.py#L232-L258
    """
    keys = {test: resolve_test_case(test, statuses) for test in set(fail_to_pass) | set(pass_to_pass)}

    def with_status(tests: list[str], word: str) -> list[str]:
        return [t for t in set(tests) if keys[t] is not None and word in statuses[keys[t]].lower()]  # type: ignore[index]

    f2p_success = with_status(fail_to_pass, "pass")
    f2p = set(fail_to_pass).issubset(set(f2p_success)) or len(f2p_success) == len(fail_to_pass)
    p2p = all(keys[t] is not None for t in pass_to_pass)
    return p2p and not with_status(pass_to_pass, "fail") and not with_status(fail_to_pass, "fail") and f2p


def write(path: Path, text: str) -> None:
    # Path.write_text has no newline argument before Python 3.10.
    with open(path, "w", encoding="utf-8", newline="\n") as file:
        file.write(text)


def main(tests: Path, verifier: Path) -> int:
    config = json.loads((tests / "config.json").read_text(encoding="utf-8"))
    log_path = Path(config["log"])
    log = clean_log(log_path.read_bytes()) if log_path.is_file() else ""
    reward = 0
    try:
        statuses = run_parser((tests / "parser.py").read_text(encoding="utf-8"), log)
    except Exception:
        # Upstream gets the traceback instead of statuses, finds no test in it: unresolved.
        # https://github.com/microsoft/RepoLaunch/blob/c4b623d930f3728e5338664bb634021b98492cbf/launch/scripts/parser.py#L19-L23
        traceback.print_exc()
        statuses = None
    if statuses is not None:
        write(verifier / "status.json", json.dumps(statuses, indent=1))
        reward = int(is_resolved(statuses, config["FAIL_TO_PASS"], config["PASS_TO_PASS"]))
    print(f"{config['instance_id']}: {'resolved' if reward else 'not resolved'}")
    write(verifier / "reward.txt", f"{reward}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(TESTS, VERIFIER))
