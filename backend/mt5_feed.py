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


# ---------------- chart <-> MT5 price sync (spec snippet, integrated) ----------------
def compute_sync(*, symbol, bid, ask, tick_time, tick_msc, bar_time, bar_close,
                 digits, point, server=None, chart_price=None, chart_ts_utc=None,
                 max_age_sec=1.5, now_ts=None):
    """Pure calculation (unit-testable without MT5):
    freshness (tick age <= max_age_sec) + chart price vs MT5 bid diff."""
    from datetime import datetime, timezone
    now = now_ts if now_ts is not None else datetime.now(timezone.utc).timestamp()
    tick_age = max(0.0, now - float(tick_time))
    point = point if point and point > 0 else 1e-5
    mid = round((bid + ask) / 2.0, digits)
    price_diff = round(chart_price - bid, digits) if chart_price is not None else None
    is_fresh = tick_age <= max_age_sec
    is_price_matched = (price_diff == 0.0) if price_diff is not None else True
    return {
        "synced": bool(is_fresh and is_price_matched),
        "symbol": symbol,
        "broker_server": server,
        "mt5_time_utc": datetime.fromtimestamp(int(tick_time), tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
        "mt5_time_msc": int(tick_msc),
        "tick_age_sec": round(tick_age, 3),
        "is_fresh": bool(is_fresh),
        "mt5_bid": float(bid), "mt5_ask": float(ask), "mt5_mid": mid,
        "spread_points": round((float(ask) - float(bid)) / point, 1),
        "mt5_current_bar_utc": datetime.fromtimestamp(int(bar_time), tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S") if bar_time else None,
        "mt5_current_bar_close": float(bar_close) if bar_close is not None else None,
        "chart_price": chart_price,
        "price_diff_from_bid": price_diff,
        "price_diff_points": round(price_diff / point, 1) if price_diff is not None else None,
        "chart_time_diff_sec": (int(chart_ts_utc) - int(tick_time)) if chart_ts_utc is not None else None,
    }


def sync_and_diff_price(symbol, chart_price=None, chart_ts_utc=None, timeframe="5m",
                        max_age_sec=1.5, feed=None):
    """Compare our chart price with the live MT5 tick (bid) for `symbol`
    (canonical or broker symbol). Returns synced=False with reason when MT5
    is unavailable instead of raising."""
    f = feed
    if f is None:
        try:
            f = MT5Feed()
        except Exception:
            f = None
    if f is None or not f.available():
        return {"synced": False, "reason": "MetaTrader5 غير مثبت/غير متصل في بيئة Python"}
    sym = f.resolve(symbol) or symbol
    try:
        mt5.symbol_select(sym, True)
        info = mt5.symbol_info(sym)
        tick = mt5.symbol_info_tick(sym)
        rates = mt5.copy_rates_from_pos(sym, TF_MAP.get(timeframe, mt5.TIMEFRAME_M5), 0, 2)
        if info is None or tick is None or rates is None or len(rates) < 1:
            return {"synced": False, "reason": f"لا توجد بيانات حية أو شموع لـ {sym}"}
        acct = mt5.account_info()
        bar = rates[-1]
        return compute_sync(
            symbol=sym, bid=float(tick.bid), ask=float(tick.ask),
            tick_time=int(tick.time), tick_msc=int(getattr(tick, "time_msc", int(tick.time) * 1000)),
            bar_time=int(bar["time"]), bar_close=float(bar["close"]),
            digits=int(getattr(info, "digits", 5)), point=float(getattr(info, "point", 1e-5)),
            server=(acct.server if acct else None),
            chart_price=chart_price, chart_ts_utc=chart_ts_utc, max_age_sec=max_age_sec)
    except Exception as e:
        return {"synced": False, "reason": f"خطأ MT5: {e}"}
