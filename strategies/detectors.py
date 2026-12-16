"""Lightweight detectors from the user's MT5 monitor spec (pure functions,
work on any OHLCV DataFrame — MT5 or web). /api/monitor runs these against
live data side-by-side with GuideEngine's 6 steps for comparison.

detect_auto_bias: H4 close breaks prev-5 H4 range AND is on the right side of
D1 open (daily DOP). Killzones in UTC per spec snippet (London 07-10,
NY 12:00-15:30, Silver Bullet PM 14:00-15:00 UTC).
"""
from datetime import datetime
from typing import Optional

import pandas as pd


def detect_auto_bias(h4_df, d1_df):
    """AUTO bias from closed H4 + D1 open: last H4 close breaks the previous
    5 H4 range on the DOP side -> BULLISH/BEARISH, else NEUTRAL."""
    if h4_df is None or d1_df is None or len(h4_df) < 10 or len(d1_df) < 1:
        return "NEUTRAL"
    prev_h4 = h4_df.iloc[-6:-1]
    last_h4 = h4_df.iloc[-1]
    dop = float(d1_df.iloc[-1]["open"])
    prev_high = float(prev_h4["high"].max())
    prev_low = float(prev_h4["low"].min())
    last_close = float(last_h4["close"])
    bull = (last_close > prev_high) and (last_close >= dop)
    bear = (last_close < prev_low) and (last_close <= dop)
    if bull and not bear:
        return "BULLISH"
    if bear and not bull:
        return "BEARISH"
    return "NEUTRAL"


def is_in_killzone_utc(now_dt: datetime) -> Optional[str]:
    minutes = now_dt.hour * 60 + now_dt.minute
    if 7 * 60 <= minutes <= 10 * 60:
        return "LONDON_KZ"
    if 12 * 60 <= minutes <= 15 * 60 + 30:
        return "NY_KZ"
    if 14 * 60 <= minutes <= 15 * 60:
        return "SILVER_BULLET_PM"
    return None


def detect_liquidity_sweep(df, bias, lookback=20):
    """Last closed candle grabs the lookback extreme and closes back inside."""
    if df is None or len(df) < lookback + 2 or bias not in ("BULLISH", "BEARISH"):
        return {"ok": False, "level": None}
    recent = df.iloc[-(lookback + 1):-1]
    last_c = df.iloc[-1]
    if bias == "BULLISH":
        lvl = float(recent["low"].min())
        return {"ok": bool(float(last_c["low"]) < lvl and float(last_c["close"]) > lvl), "level": lvl}
    lvl = float(recent["high"].max())
    return {"ok": bool(float(last_c["high"]) > lvl and float(last_c["close"]) < lvl), "level": lvl}


def detect_dop_and_ote(df, d1_df, bias):
    """Price in discount half (LONG) / premium half (SHORT) of last-15 range,
    with DOP = D1 open reported for context."""
    if d1_df is None or len(d1_df) < 1 or df is None or len(df) < 15 or bias not in ("BULLISH", "BEARISH"):
        return {"ok": False, "dop": None}
    dop = float(d1_df.iloc[-1]["open"])
    cur = float(df.iloc[-1]["close"])
    hi = float(df.iloc[-15:]["high"].max())
    lo = float(df.iloc[-15:]["low"].min())
    rng = hi - lo
    if rng <= 0:
        return {"ok": False, "dop": dop}
    mid = lo + rng * 0.5
    ok = cur <= mid if bias == "BULLISH" else cur >= mid
    return {"ok": bool(ok), "dop": dop}


def detect_mss_and_displacement(df, bias):
    """MSS: last close beyond prev-6 range. Displacement: last body >= 1.6x
    average body of prior 14 candles."""
    if df is None or len(df) < 15 or bias not in ("BULLISH", "BEARISH"):
        return {"mss": False, "displacement": False}
    prev = df.iloc[-7:-1]
    last_c = df.iloc[-1]
    avg_body = float((df.iloc[-15:-1]["close"] - df.iloc[-15:-1]["open"]).abs().mean() or 1e-9)
    last_body = abs(float(last_c["close"]) - float(last_c["open"]))
    displacement = last_body >= avg_body * 1.6
    if bias == "BULLISH":
        return {"mss": bool(float(last_c["close"]) > float(prev["high"].max())), "displacement": bool(displacement)}
    return {"mss": bool(float(last_c["close"]) < float(prev["low"].min())), "displacement": bool(displacement)}


def detect_3candle_breakout_no_fvg(df, bias):
    """3 consecutive impulse candles (rising closes in bias direction) with
    no FVG between candle 1 and 3. Zone = candle-1 range when ok."""
    if df is None or len(df) < 5 or bias not in ("BULLISH", "BEARISH"):
        return {"ok": False, "zone": None}
    c1, c2, c3 = df.iloc[-3], df.iloc[-2], df.iloc[-1]
    o = lambda c, k: float(c[k])
    if bias == "BULLISH":
        three = (o(c1, "close") > o(c1, "open") and o(c2, "close") > o(c2, "open")
                 and o(c3, "close") > o(c3, "open") and o(c2, "close") > o(c1, "close")
                 and o(c3, "close") > o(c2, "close"))
        ok = bool(three and o(c3, "low") <= o(c1, "high"))
    else:
        three = (o(c1, "close") < o(c1, "open") and o(c2, "close") < o(c2, "open")
                 and o(c3, "close") < o(c3, "open") and o(c2, "close") < o(c1, "close")
                 and o(c3, "close") < o(c2, "close"))
        ok = bool(three and o(c3, "high") >= o(c1, "low"))
    return {"ok": ok, "zone": (o(c1, "low"), o(c1, "high")) if ok else None}


def run_detectors(entry_df, h4_df, d1_df, bias=None, now_dt=None):
    """Run the full detector set on closed candles and return a status dict
    comparable to the MT5 monitor loop (missing list + ready flag)."""
    now_dt = now_dt or datetime.utcnow()
    b = bias or detect_auto_bias(h4_df, d1_df)
    liq = detect_liquidity_sweep(entry_df, b)
    dop = detect_dop_and_ote(entry_df, d1_df, b)
    struct = detect_mss_and_displacement(entry_df, b)
    bo = detect_3candle_breakout_no_fvg(entry_df, b)
    kz = is_in_killzone_utc(now_dt)
    status = {
        "bias_ok": b in ("BULLISH", "BEARISH"),
        "kz_ok": kz is not None,
        "liq_ok": bool(liq["ok"]),
        "dop_ote_ok": bool(dop["ok"]),
        "mss_ok": bool(struct["mss"]),
        "disp_ok": bool(struct["displacement"]),
        "bo3c_no_fvg_ok": bool(bo["ok"]),
    }
    missing = [k for k, v in status.items() if not v]
    return {"bias": b, "killzone_utc": kz, "status": status, "missing": missing,
            "ready": len(missing) == 0, "liq_level": liq.get("level"), "dop": dop.get("dop"),
            "zone": bo.get("zone")}
