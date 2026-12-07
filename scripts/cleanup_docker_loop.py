"""Run cleanup_docker.py --images every 3 minutes beside a run, so pulled task images don't fill the disk."""

import subprocess
import time
from datetime import datetime

from cleanup_docker import DOCKER, cleanup

INTERVAL_SECONDS = 360


def main() -> None:
    try:
        while True:
            try:
                summary = "; ".join(cleanup(DOCKER, remove_running=False, remove_images=True))
            except subprocess.CalledProcessError as exc:
                # A failed round (e.g. Docker restarting) must not end the loop; the next round tries again.
                summary = f"docker failed: {exc}"
            print(f"{datetime.now():%H:%M:%S} {summary}", flush=True)
            time.sleep(INTERVAL_SECONDS)
    except KeyboardInterrupt:
        return


if __name__ == "__main__":
    main()
