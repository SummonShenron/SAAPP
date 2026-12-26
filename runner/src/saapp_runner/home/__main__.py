"""The home worker as the runner starts it: `python -m saapp_runner.home --managed --url ... --project ...`, with the key and the sign-in on standard input (manage.py)."""
import sys

from ..lock import InstanceLock
from .worker import main

ALREADY_RUNNING = 5          # a worker the runner started is still going: two would answer the same threads


def run(argv) -> int:
    lock = InstanceLock("-sonnet")
    if not lock.acquire():
        print("Home Sonnet is already running on this computer, so this one did not start.", file=sys.stderr, flush=True)
        return ALREADY_RUNNING
    try:
        return main(argv)
    finally:
        lock.release()


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
