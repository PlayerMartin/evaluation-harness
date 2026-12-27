"""Stands in for `docker image inspect <tag>`, `docker build ... -t <tag> <dir>`, `docker pull <image>`,
`docker image rm`, `docker builder prune` and the `docker run` that indexes a task (GRAPH-5).

Called as `fake_docker.py <state-dir> <docker args>`. `<state-dir>/images.json` lists the images that exist; every
build appends its args to `builds.json`. If `<state-dir>/build-fails` exists, a build prints its text and fails.
A pull fails for the images listed in `pull-fails.json`; pulls, removals and prunes append their args to
`calls.jsonl`, one line each (several tasks call it at once). A run is recorded there too and writes `graph.json` into its
bind mount; for the images in `run-fails.json` it writes only half an index and fails.
"""

import json
import sys
from pathlib import Path


def main() -> int:
    state = Path(sys.argv[1])
    args = sys.argv[2:]
    images_file = state / "images.json"
    images = json.loads(images_file.read_text(encoding="utf-8")) if images_file.is_file() else []
    if args[:2] == ["image", "inspect"]:
        return 0 if args[2] in images else 1
    if args[0] == "build":
        builds_file = state / "builds.json"
        builds = json.loads(builds_file.read_text(encoding="utf-8")) if builds_file.is_file() else []
        builds_file.write_text(json.dumps([*builds, args]), encoding="utf-8")
        if (state / "build-fails").is_file():
            print((state / "build-fails").read_text(encoding="utf-8"), file=sys.stderr)
            return 1
        images_file.write_text(json.dumps([*images, args[args.index("-t") + 1]]), encoding="utf-8")
        return 0
    if args[0] == "run":
        with (state / "calls.jsonl").open("a", encoding="utf-8", newline="\n") as calls:
            calls.write(json.dumps(args) + "\n")
        (bind,) = [a for a in args if a.startswith("--mount=type=bind,source=")]
        index = Path(bind.removeprefix("--mount=type=bind,source=").removesuffix(",target=/index"))
        fails_file = state / "run-fails.json"
        if fails_file.is_file() and args[args.index("-c") - 1] in json.loads(fails_file.read_text(encoding="utf-8")):
            (index / "manifest.json").write_text("{}", encoding="utf-8")
            print("healthcheck failed", file=sys.stderr)
            return 1
        (index / "graph.json").write_text("{}", encoding="utf-8")
        return 0
    if args[0] == "pull" or args[:2] in (["image", "rm"], ["builder", "prune"]):
        with (state / "calls.jsonl").open("a", encoding="utf-8", newline="\n") as calls:
            calls.write(json.dumps(args) + "\n")
        fails_file = state / "pull-fails.json"
        fails = json.loads(fails_file.read_text(encoding="utf-8")) if fails_file.is_file() else []
        if args[0] == "pull" and args[1] in fails:
            print(f"Error response from daemon: manifest for {args[1]} not found", file=sys.stderr)
            return 1
        return 0
    print(f"fake docker: unexpected command {args}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
