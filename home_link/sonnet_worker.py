"""The home worker, run by hand from a checkout. The code is in the runner (runner/src/saapp_runner/home/worker.py), which can also run it for you: Settings, Home Sonnet."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "runner" / "src"))

from saapp_runner.home.worker import carry_over, main  # noqa: E402

if __name__ == "__main__":
    carry_over(Path(__file__).resolve().parent)
    sys.exit(main(sys.argv[1:]))
