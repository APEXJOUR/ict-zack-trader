import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pandas as pd
from strategies.guide_engine import GuideEngine


def _setup():
    """SR bullish setup ending Tue 07:45 UTC (=02:45 NY, London KZ).
    DOP (Tue 00:00 NY open ~105.5) < price 108.4, so for LONG the DOP step
    fails -> core steps (2 sweep, 5 reversal, 6 SR) carry it, context waived."""
    rows = []
    def add(o, h, l, c):
        rows.append((o, h, l, c))
    for i in range(50):
        base = 103 + (1 if i % 4 in (1, 2) else -1)
        add(base, base + 1.2, base - 1.2, base + (0.6 if i % 4 in (1, 2) else -0.6))
    rows[40] = (103.0, 104.0, 98.0, 102.5)   # SSL sweep spike
    rows[10] = (103.0, 120.0, 102.0, 103.0)  # lifts EQ to 109 -> DISCOUNT
    add(104, 105.5, 103.5, 104.5); add(104.5, 106, 104, 105); add(105, 106.5, 104.5, 105.5)
    add(105.5, 110, 105, 108)                # 53 Point A
    add(107, 108.5, 105.5, 106); add(106, 107, 104.5, 105.5); add(106.5, 109, 106, 106.8)  # 56 Point B
    add(106.8, 107.5, 106, 107)
    add(107, 112, 106.8, 109.5); add(109.5, 112.5, 109, 111.5); add(111.5, 114, 111, 113.5)  # breakout
    add(113.5, 115, 112.5, 114.5); add(114.5, 116, 113.5, 115.5)
    add(108.2, 110.5, 107.4, 108.8)          # 63 pullback rejection (entry)
    add(108.8, 109.2, 108.0, 108.6); add(108.6, 109.0, 108.1, 108.5); add(108.5, 108.9, 108.2, 108.4)
    df = pd.DataFrame(rows, columns=["open", "high", "low", "close"])
    df["volume"] = 100.0
    df["timestamp"] = pd.date_range("2026-12-07 15:15", periods=len(df), freq="15min").astype(str)
    return df


def test_killzones_are_new_york_time():
    kz = GuideEngine.killzone_at
    assert kz("2026-12-08 08:00") == "London KZ (02-05 NY)"     # 03:00 NY
    assert kz("2026-12-08 13:00") == "New York KZ (07-10 NY)"   # 08:00 NY
    assert kz("2026-12-08 15:30") == "Silver Bullet"            # 10:30 NY
    assert kz("2026-12-08 03:00") == "Asia Killzone"            # 22:00 NY prev day, Asia UTC
    assert kz("2026-12-08 03:00", "LNY") is None
    assert kz("2026-12-08 18:00", "ALL24") == "Off-hours (24h)"
    assert kz("2026-12-08 18:00") is None                        # outside windows


def test_dop_is_ny_day_open():
    df = pd.DataFrame({
        "open": [100.0, 101.0, 102.0, 103.0], "high": [101.0] * 4,
        "low": [99.0] * 4, "close": [100.5] * 4,
        "timestamp": ["2026-12-08 04:00", "2026-12-08 05:00",  # 05:00 UTC = 00:00 NY
                      "2026-12-08 06:00", "2026-12-08 07:00"],
    })
    assert GuideEngine.dop_of(df) == 101.0


def test_guide_core_pass_long_context_partial():
    res = GuideEngine().evaluate(_setup(), manual_bias="BULLISH", bias_auto="NEUTRAL",
                                 pair="TEST", timeframe="15m", killzone_only=True)
    long = res["long"]
    conds = long["conditions"]
    assert len(conds) == 6
    assert conds[1]["met"] is True            # Step 2 sweep
    assert conds[4]["met"] is True            # Step 5 reversal
    assert conds[5]["met"] is True            # Step 6 SR entry
    assert long["passed"] is True
    sig = long["signal"]
    assert sig["direction"] == "LONG" and sig["score_total"] == 6
    assert sig["risk_reward"] >= 2.0
    assert "Guide 6 Confirmations" in sig["strategy_name"]


def test_no_sweep_no_trade():
    df = _setup()
    # strictly rising first 50 candles: no wick ever grabs a prior pool -> no sweep
    for i in range(50):
        b = 100.0 + i * 0.5
        df.loc[i, ["open", "high", "low", "close"]] = [b, b + 0.8, b + 0.2, b + 0.6]
    df.loc[10, "high"] = 145.0  # keep EQ high (DISCOUNT) like the main setup
    res = GuideEngine().evaluate(df, manual_bias="BULLISH", bias_auto="BULLISH",
                                 pair="TEST", timeframe="15m", killzone_only=True)
    assert res["long"]["conditions"][1]["met"] is False
    assert res["long"]["passed"] is False


def test_backtest_smoke_no_crash():
    import numpy as np
    rng = np.random.default_rng(7)
    close = 100 + np.cumsum(rng.normal(0, 1, 400))
    df = pd.DataFrame({"open": close - 0.5, "high": close + 1, "low": close - 1,
                       "close": close, "volume": 100.0,
                       "timestamp": pd.date_range("2026-12-07 00:00", periods=400, freq="15min").astype(str)})
    out = GuideEngine().backtest(df.tail(300).reset_index(drop=True), timeframe="15m")
    assert out["daily_cut_r"] == -2.0
    assert "win_rate" in out and "net_r" in out and isinstance(out["trades"], list)
