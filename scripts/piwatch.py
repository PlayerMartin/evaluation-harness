"""Follow a running Pi agent as a readable transcript: thinking, messages, tool calls, short results.

    python3 scripts/piwatch.py                  # newest running trial container
    python3 scripts/piwatch.py vuls             # first running container whose name contains "vuls"
    python3 scripts/piwatch.py --all vuls       # from the start of the log, not the last 50 events
    python3 scripts/piwatch.py --list           # list running trial containers
    cat <trial>/agent/pi.txt | python3 scripts/piwatch.py -   # a finished trial's log

Works for agent trials and judge trials alike (both write /logs/agent/pi.txt).
"""

import argparse
import json
import subprocess
import sys

MAX_CHARS = 400  # per printed item


def cut(s: str) -> str:
    s = s.strip()
    return s if len(s) <= MAX_CHARS else s[:MAX_CHARS] + f" …[{len(s) - MAX_CHARS} more]"


def render(lines) -> None:
    for line in lines:
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        t = e.get("type")
        if t == "turn_end":
            for c in e.get("message", {}).get("content", []):
                if c.get("type") == "thinking":
                    print(f"\033[2m[think] {cut(c.get('thinking', ''))}\033[0m")
                elif c.get("type") == "text":
                    print(f"\033[1m[say] {cut(c.get('text', ''))}\033[0m")
        elif t == "tool_execution_start":
            args = e.get("args", {})
            arg = args.get("command") or args.get("path") or json.dumps(args)
            print(f"\033[36m[{e.get('toolName')}] {cut(str(arg))}\033[0m")
        elif t == "tool_execution_end":
            res = e.get("result", {}) or {}
            text = "".join(c.get("text", "") for c in res.get("content", []) if isinstance(c, dict))
            print(f"  -> {cut(text)}{' ERROR' if e.get('isError') else ''}")
        elif t == "agent_end":
            print("[agent finished]")
        sys.stdout.flush()


def containers() -> list[str]:
    out = subprocess.run(["docker", "ps", "--format", "{{.Names}}"], capture_output=True, text=True, check=True).stdout
    return [n for n in out.split() if n.endswith("env-main-1")]  # newest first


def main() -> int:
    p = argparse.ArgumentParser(description="Follow a running Pi agent's log readably.")
    p.add_argument("match", nargs="?", help="part of the container name; '-' reads stdin")
    p.add_argument("--all", action="store_true", help="show the whole log, not just the last 50 events")
    p.add_argument("--list", action="store_true", help="list running trial containers")
    args = p.parse_args()

    if args.match == "-":
        render(sys.stdin)
        return 0
    names = containers()
    if args.list:
        print("\n".join(names) or "no running trial containers")
        return 0
    matches = [n for n in names if args.match is None or args.match.lower() in n.lower()]
    if not matches:
        print(f"no running trial container{' matching ' + repr(args.match) if args.match else ''}", file=sys.stderr)
        return 1
    name = matches[0]
    print(f"\033[2m== {name}  (Ctrl-C to stop watching; the trial keeps running)\033[0m", file=sys.stderr)
    tail = ["tail", "-n", "+1" if args.all else "50", "-F", "/logs/agent/pi.txt"]
    proc = subprocess.Popen(["docker", "exec", name, *tail], stdout=subprocess.PIPE, text=True)
    try:
        render(proc.stdout)
    except KeyboardInterrupt:
        pass
    finally:
        proc.terminate()
    return 0


if __name__ == "__main__":
    sys.exit(main())
