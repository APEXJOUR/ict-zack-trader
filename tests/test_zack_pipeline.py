import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pandas as pd
from strategies.zack_pipeline import ZackPipelineEngine
from strategies.ict_strategy import ICTStrategyEngine


def _setup(last_ts_killzone=True):
    """SR bullish setup (same shape as test_sr_strategy) + SSL sweep spike at
    idx40 + trailing drop so price ends in DISCOUNT. Timestamps end inside
    London killzone (Tue 07:45 UTC) unless last_ts_killzone=False."""
    rows = []
    def add(o, h, l, c):
        rows.append((o, h, l, c))
    for i in range(50):
        base = 103 + (1 if i % 4 in (1, 2) else -1)
        add(base, base + 1.2, base - 1.2, base + (0.6 if i % 4 in (1, 2) else -0.6))
    # SSL sweep at idx40: wick spikes to 98, closes back above the pool (~101.8)
    rows[40] = (103.0, 104.0, 98.0, 102.5)
    add(104, 105.5, 103.5, 104.5)   # 50
    add(104.5, 106, 104, 105)       # 51
    add(105, 106.5, 104.5, 105.5)   # 52
    add(105.5, 110, 105, 108)       # 53  Point A (close 108)
    add(107, 108.5, 105.5, 106)     # 54
    add(106, 107, 104.5, 105.5)     # 55
    add(106.5, 109, 106, 106.8)     # 56  Point B
    add(106.8, 107.5, 106, 107)     # 57
    add(107, 112, 106.8, 109.5)     # 58  breakout 1
    add(109.5, 112.5, 109, 111.5)   # 59  breakout 2
    add(111.5, 114, 111, 113.5)     # 60  breakout 3 (no FVG)
    add(113.5, 115, 112.5, 114.5)   # 61
    add(114.5, 116, 113.5, 115.5)   # 62
    add(108.2, 110.5, 107.4, 108.8) # 63  pullback retest + rejection
    add(108.5, 109, 106.2, 106.8)   # 64  drift down (DISCOUNT)
    add(106.8, 107.5, 106.0, 106.6) # 65
    add(106.6, 107.2, 105.8, 106.5) # 66  last close 106.5 < EQ 107 -> DISCOUNT
    df = pd.DataFrame(rows, columns=["open", "high", "low", "close"])
    df["volume"] = 100.0
    start = "2026-12-07 15:15" if last_ts_killzone else "2026-12-07 10:30"  # ends Tue 03:00 UTC (Asia)
    df["timestamp"] = pd.date_range(start, periods=len(df), freq="15min").astype(str)
    return df


def test_killzone_windows():
    kz = ZackPipelineEngine.killzone_at
    assert kz("2026-12-08 08:00") == "London Killzone"
    assert kz("2026-12-08 13:00") == "New York Killzone"
    assert kz("2026-12-08 15:30") == "Silver Bullet"
    assert kz("2026-12-08 07:05") == "ORB (Open Range)"
    assert kz("2026-12-08 03:00") == "Asia Killzone"          # Asia session counts
    assert kz("2026-12-08 03:00", "LNY") is None               # strict L/NY only
    assert kz("2026-12-08 18:00", "ALL24") == "Off-hours (24h)"  # 24h mode: always on
    assert kz("2026-12-12 08:00") is None  # Saturday (modes except ALL24)


def test_pipeline_full_pass_long():
    df = _setup()
    eng = ZackPipelineEngine()
    res = eng.evaluate(df, manual_bias="BULLISH", bias_auto="NEUTRAL",
                       pair="TEST", timeframe="15m", killzone_only=True)
    long = res["long"]
    assert long["met_count"] == 4, [(c["stage"], c["name"], c["met"], c["detail"]) for c in long["conditions"]]
    assert long["passed"] is True
    sig = long["signal"]
    assert sig["direction"] == "LONG" and sig["score"] == 4 and sig["score_total"] == 4
    assert sig["risk_reward"] >= 2.0
    assert sig["killzone"] == "London Killzone"


def test_pipeline_neutral_bias_blocks_everything():
    df = _setup()
    eng = ZackPipelineEngine()
    res = eng.evaluate(df, manual_bias="NEUTRAL", bias_auto="BULLISH",
                       pair="TEST", timeframe="15m", killzone_only=True)
    assert res["long"]["passed"] is False and res["long"]["signal"] is None
    assert res["long"]["met_count"] == 3  # only condition 1 (Time & Bias) fails


def test_zones_have_validity_flags():
    df = _setup()
    zones = ICTStrategyEngine().zones(df)
    assert zones, "zones list empty"
    for z in zones:
        assert z["kind"] in ("ob", "fvg")
        assert z["status"] in ("valid", "mitigated")
        assert z["top"] >= z["bottom"]


def test_pipeline_asia_session_passes_time_condition():
    #_last candle at 03:00 UTC (Asia) — with ASIA_LNY the time part passes;
    # with LNY it must fail. (Bias/zone/sweep/MSS/SR setup identical.)
    df = _setup(last_ts_killzone=False)
    eng = ZackPipelineEngine()
    res = eng.evaluate(df, manual_bias="BULLISH", bias_auto="BULLISH",
                       pair="TEST", timeframe="15m", killzone_only=True,
                       time_mode="ASIA_LNY")
    assert res["killzone"] == "Asia Killzone"
    assert res["long"]["passed"] is True
    res2 = eng.evaluate(df, manual_bias="BULLISH", bias_auto="BULLISH",
                        pair="TEST", timeframe="15m", killzone_only=True,
                        time_mode="LNY")
    assert res2["long"]["passed"] is False


def test_pipeline_outside_killzone_blocked():
    df = _setup(last_ts_killzone=False)
    eng = ZackPipelineEngine()
    res = eng.evaluate(df, manual_bias="BULLISH", bias_auto="BULLISH",
                       pair="TEST", timeframe="15m", killzone_only=True,
                       time_mode="LNY")
    long = res["long"]
    assert long["conditions"][0]["met"] is False
    assert long["passed"] is False
