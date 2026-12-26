"""Sends Sonic a message from this computer, or checks the link: `python home_link/sonnet_say.py "your question"`, or `--check`. The code is in the runner (runner/src/saapp_runner/home/say.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "runner" / "src"))

from saapp_runner.home.say import SayError, Sender, _detail, _send, base_url, check_key, main  # noqa: E402,F401  (cloud_report.py uses these)

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
