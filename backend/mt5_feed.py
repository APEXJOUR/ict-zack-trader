"""MT5 primary data adapter (optional — requires MetaTrader5 terminal installed
and logged in; Windows only). Falls back gracefully when unavailable.

Zero-lag contract:
  * Ticks (bid/ask/spread/time_msc) for live entry monitoring.
  * OHLCV via copy_rates_from_pos for M1/M5/M15/H1/H4/D1, timestamps -> UTC.
  * Freshness Check: any tick older than MAX_TICK_AGE_SEC is REJECTED.
Closed-candle rule stays in the scanner (strategies see closed candles only);
ticks only monitor entry/retracement/SL/TP liveness.
"""
import os
import time

try:
    import MetaTrader5 as mt5
except Exception:  # package missing (non-Windows / not installed)
    mt5 = None

TF_MAP = {}
if mt5 is not None:
    TF_MAP = {"1m": mt5.TIMEFRAME_M1, "5m": mt5.TIMEFRAME_M5, "15m": mt5.TIMEFRAME_M15,
              "1h": mt5.TIMEFRAME_H1, "4h": mt5.TIMEFRAME_H4, "1d": mt5.TIMEFRAME_D1}

# canonical -> MT5 broker symbol (override via MT5_<SYMBOL> env if broker differs,
# e.g. MT5_XAUUSD='XAUUSD.a'); first match wins.
CANDIDATES = {
    "XAUUSD": ["XAUUSD", "GOLD", "XAUUSD.a", "XAUUSDm"],
    "EURUSD": ["EURUSD", "EURUSD.a"],
    "GBPUSD": ["GBPUSD", "GBPUSD.a"],
    "NAS100": ["NAS100", "USTEC", "NAS100.a", "NDX100"],
    "US30":   ["US30", "US30.a", "DJ30"],
    "WTI":    ["WTI", "USOIL", "WTI.a"],
    "BTC/USDT": ["BTCUSD", "BTCUSDT"],
    "ETH/USDT": ["ETHUSD", "ETHUSDT"],
}

MAX_TICK_AGE_SEC = float(os.getenv("MT5_MAX_TICK_AGE_SEC", "30"))


class MT5Feed:
    def __init__(self):
        self.ok = False
        self._resolved = {}
        if mt5 is None:
            return
        try:
            path = os.getenv("MT5_PATH") or None
            self.ok = bool(mt5.initialize(path=path) if path else mt5.initialize())
        except Exception:
            self.ok = False

    def available(self):
        return mt5 is not None and self.ok

    def resolve(self, canonical):
        if canonical in self._resolved:
            return self._resolved[canonical]
        env_sym = os.getenv("MT5_" + canonical.replace("/", ""))
        cand = ([env_sym] if env_sym else []) + CANDIDATES.get(canonical, [canonical])
        for c in cand:
            try:
                if mt5.symbol_info(c) is not None:
                    self._resolved[canonical] = c
                    return c
            except Exception:
                continue
        return None

    def fetch_ohlcv(self, canonical, timeframe="15m", limit=300):
        if not self.available() or timeframe not in TF_MAP:
            return None
        sym = self.resolve(canonical)
        if not sym:
            return None
        try:
            rates = mt5.copy_rates_from_pos(sym, TF_MAP[timeframe], 0, int(limit))
            if rates is None or len(rates) == 0:
                return None
            import pandas as pd
            df = pd.DataFrame(rates)
            df["timestamp"] = pd.to_datetime(df["time"], unit="s", utc=True).dt.tz_localize(None)
            df = df.rename(columns={"tick_volume": "volume"})
            return df[["timestamp", "open", "high", "low", "close", "volume"]].reset_index(drop=True)
        except Exception as e:
            print(f"MT5 error {canonical}: {e}")
            return None

    def tick(self, canonical):
        """Live tick dict or None. Freshness enforced by caller via is_fresh()."""
        if not self.available():
            return None
        sym = self.resolve(canonical)
        if not sym:
            return None
        try:
            t = mt5.symbol_info_tick(sym)
            if t is None:
                return None
            return {"bid": float(t.bid), "ask": float(t.ask),
                    "spread": float(t.ask - t.bid), "time_msc": int(t.time_msc),
                    "last": float(getattr(t, "last", 0.0))}
        except Exception:
            return None

    @staticmethod
    def is_fresh(tick, max_age_sec=None):
        """Freshness Check: reject ticks older than the allowed age (seconds)."""
        if not tick or not tick.get("time_msc"):
            return False
        age = time.time() - tick["time_msc"] / 1000.0
        return 0 <= age <= (max_age_sec or MAX_TICK_AGE_SEC)
