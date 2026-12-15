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
    if os.getenv("SMC_TEST_TELEGRAM", "") == "1":
        notifier = m.TelegramNotifier()
        if not notifier.is_configured():
            print("[Test] ❌ Telegram NOT configured — check GitHub Secrets names/values "
                  "(TELEGRAM_TOKEN, TELEGRAM_CHAT_ID)")
            raise SystemExit(1)
        ok = notifier.send_message(
            "🧪 *SMC Terminal TEST* — GitHub Actions ✅\n"
            "الـ Secrets صحيحة والبوت كيوصل ميساجات من السحابة.\n"
            "من دابا الـ Signals الموثوقة (6/6) غادي توصلك هنا تلقائياً كل 10 دقائق.")
        print("[Test] Telegram sent:", ok)
        if not ok:
            print("[Test] ❌ Send failed — token or chat_id wrong, or bot blocked (send /start to the bot first)")
            raise SystemExit(1)
        return
    m.scanner_active = True
    m.scan_loop()
    print("[RunOnce] done, exit.")


if __name__ == "__main__":
    main()
