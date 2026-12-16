import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pandas as pd
from strategies.sr_strategy import SRBreakoutEngine


def _bullish_setup():
    """Flat base -> swing high (Point A) -> rejection Point B -> 3-candle clean
    breakout (no FVG) -> pullback retest with rejection candle."""
    rows = []
    def add(o, h, l, c):
        rows.append((o, h, l, c))
    # flat base 0..49 around 103 (gentle oscillation, no big swings)
    for i in range(50):
        base = 103 + (1 if i % 4 in (1, 2) else -1)
        add(base, base + 1.2, base - 1.2, base + (0.6 if i % 4 in (1, 2) else -0.6))
    # Point A: swing high at idx 53, BODY close = 108 -> resistance level
    add(104, 105.5, 103.5, 104.5)   # 50
    add(104.5, 106, 104, 105)       # 51
    add(105, 106.5, 104.5, 105.5)   # 52
    add(105.5, 110, 105, 108)       # 53  Point A candle (close 108)
    add(107, 108.5, 105.5, 106)     # 54
    add(106, 107, 104.5, 105.5)     # 55
    # Point B at 56: wick tests 108, body rejects below
    add(106.5, 109, 106, 106.8)     # 56  Point B
    add(106.8, 107.5, 106, 107)     # 57
    # Breakout: 3 consecutive bullish candles 58,59,60 crossing 108, NO FVG
    add(107, 112, 106.8, 109.5)     # 58 candle1 (long upper wick to 112)
    add(109.5, 112.5, 109, 111.5)   # 59 candle2
    add(111.5, 114, 111, 113.5)     # 60 candle3 (low 111 <= high1 112 -> clean)
    add(113.5, 115, 112.5, 114.5)   # 61 moves away
    add(114.5, 116, 113.5, 115.5)   # 62 moves away more
    # Pullback at 63: touches 108 zone, rejection bullish close above level
    add(109, 110.5, 107.5, 108.8)   # 63 retest + rejection -- slip below then close above
    # fix pullback candle: low 107.5<=108+tol, close 108.8 > level & > open? open must be < close
    rows[63] = (108.2, 110.5, 107.4, 108.8)
    for i in range(64, 67):
        add(109, 110, 108, 109.5)
    df = pd.DataFrame(rows, columns=["open", "high", "low", "close"])
    df["volume"] = 100.0
    df["timestamp"] = pd.date_range("2026-12-01", periods=len(df), freq="15min").astype(str)
    return df


def test_sr_bullish_breakout_retracement_setup():
    df = _bullish_setup()
    eng = SRBreakoutEngine()
    res = eng.evaluate(df, bias_h4="BULLISH", pair="TEST", timeframe="15m")
    long = res["long"]
    assert long["met_count"] == 5, long["conditions"]
    assert long["passed"] is True
    sig = long["signal"]
    assert sig is not None and sig["direction"] == "LONG"
    assert sig["sl"] < sig["entry"] < sig["tp1"] < sig["tp2"]
    assert sig["risk_reward"] >= 2.0


def test_sr_blocked_when_h4_bias_opposite():
    df = _bullish_setup()
    eng = SRBreakoutEngine()
    res = eng.evaluate(df, bias_h4="BEARISH", pair="TEST", timeframe="15m")
    assert res["long"]["passed"] is False
    assert res["long"]["signal"] is None
