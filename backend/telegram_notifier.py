import os
import requests
from dotenv import load_dotenv

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
load_dotenv(os.path.join(_ROOT, ".env"))

class TelegramNotifier:
    def __init__(self, token: str = None, chat_id: str = None):
        self.token = token or os.getenv("TELEGRAM_TOKEN")
        self.chat_id = chat_id or os.getenv("TELEGRAM_CHAT_ID")
        self.api_url = f"https://api.telegram.org/bot{self.token}" if self.token else None

    def is_configured(self) -> bool:
        return bool(self.token and self.chat_id and self.token != "your_telegram_bot_token_here")

    def send_message(self, message: str) -> bool:
        if not self.is_configured():
            print(f"[Telegram Notifier] Mock Send (Not configured): {message}")
            return False

        try:
            url = f"{self.api_url}/sendMessage"
            payload = {
                "chat_id": self.chat_id,
                "text": message,
                "parse_mode": "Markdown"
            }
            resp = requests.post(url, json=payload, timeout=10)
            return resp.status_code == 200
        except Exception as e:
            print(f"Error sending Telegram message: {e}")
            return False

    def send_signal(self, signal: dict) -> bool:
        """
        Signal format sent to Telegram: pair, direction, entry, SL, TP1/TP2, risk:reward, timeframe, strategy name, time, position size.
        """
        direction_emoji = "🟢 LONG" if signal.get('direction') == 'LONG' else "🔴 SHORT"
        score = signal.get('score')
        reasons = signal.get('reasons') or []
        pos = signal.get('position_size')
        strat = signal.get('strategy_name') or "ICT Master Concepts — Liquidity Sweep + MSS"
        score_total = signal.get('score_total') or (6 if ("Guide" in str(strat) or "Pipeline" in str(strat)) else (5 if "SR Breakout" in str(strat) else 6))
        msg = (
            f"🚨 *NEW TRADING SIGNAL* 🚨\n\n"
            f"📈 *Strategy*: {strat}\n"
            f"🔀 *Pair*: `{signal.get('pair')}`\n"
            f"📊 *Timeframe*: {signal.get('timeframe')}\n"
            f"🎯 *Direction*: {direction_emoji}\n"
            + (f"⭐ *Conditions*: `{score}/{score_total} ALL MET` ✅ PRO Setup\n" if score and not signal.get('context_waived') and not signal.get('s1_waived')
               else f"⭐ *Conditions*: `{score}/{score_total} — CONTEXT WAIVED` ⚠️ (Sweep+MSS+SR met; Bias/DOP/KZ partial)\n" if (signal.get('context_waived') or signal.get('s1_waived')) else "")
            + (f"✔️ *Why*: {', '.join(reasons)}\n" if reasons else "")
            + (f"🕐 *Killzone*: {signal.get('killzone')} • 🧭 *Bias*: {signal.get('bias_used')}\n" if signal.get('killzone') or signal.get('bias_used') else "")
            + f"\n💵 *Entry*: `{signal.get('entry')}`\n"
            f"🛑 *Stop Loss (SL)*: `{signal.get('sl')}`\n"
            f"🎯 *Take Profit 1 (TP1)*: `{signal.get('tp1')}`\n"
            f"🚀 *Take Profit 2 (TP2)*: `{signal.get('tp2')}`\n"
            f"⚖️ *Risk/Reward*: `1:{signal.get('risk_reward')}`\n"
            + (f"💰 *Position Size*: `{pos}` units (risk ≤1%)\n" if pos else "💰 *Suggested Risk*: `1.0%` of account equity\n")
            + f"\n⏰ *Time*: {signal.get('timestamp')}\n"
            f"⚠️ *Signals only — manage your risk. No Sweep = No Trade • No MSS = No Trade.*"
        )
        return self.send_message(msg)

if __name__ == "__main__":
    notifier = TelegramNotifier()
    print("Telegram Configured:", notifier.is_configured())
