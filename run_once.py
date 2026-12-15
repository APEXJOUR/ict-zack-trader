"""One-shot scanner run (GitHub Actions / cron).
Runs ONE full scan round with the exact same trusted filter as the 24/7
server (ALL 6 conditions must pass), sends Telegram signals, then exits.
State (sent keys) is kept in SMC_STATE_FILE so repeats are never resent.
"""
import os

os.environ.setdefault("SMC_ONESHOT", "1")
os.environ.setdefault("SMC_STATE_FILE", "state/sent.json")

import backend.main as m  # noqa: E402


def main():
    m.scanner_active = True
    m.scan_loop()
    print("[RunOnce] done, exit.")


if __name__ == "__main__":
    main()
