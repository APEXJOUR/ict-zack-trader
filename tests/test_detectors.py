import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pandas as pd
from datetime import datetime
from strategies.detectors import (detect_auto_bias, is_in_killzone_utc, detect_liquidity_sweep,
                                  detect_mss_and_displacement, detect_3candle_breakout_no_fvg,
                                  run_detectors)


def _df(rows):
    df = pd.DataFrame(rows, columns=["open", "high", "low", "close"])
    df["volume"] = 100.0
    df["timestamp"] = pd.date_range("2026-12-07 00:00", periods=len(df), freq="15min").astype(str)
    return df


def test_auto_bias_breakout_with_dop():
    # prev 5 H4 range 100..110, D1 open 105; last H4 closes 112 -> BULLISH
    rows = [(105, 106, 104, 105)] * 5 + [(100, 110, 100, 105)] * 5 + [(105, 113, 104, 112)]
    h4 = _df(rows)
    d1 = _df([(105, 106, 104, 105.5)])
    assert detect_auto_bias(h4, d1) == "BULLISH"
    # same break but close below D1 open -> NEUTRAL
    rows[-1] = (105, 106, 103, 104)
    assert detect_auto_bias(_df(rows), _df([(105, 106, 104, 104.5)])) == "NEUTRAL"
    assert detect_auto_bias(_df(rows)[:5], d1) == "NEUTRAL"


def test_killzone_utc_windows():
    assert is_in_killzone_utc(datetime(2026, 12, 8, 8, 0)) == "LONDON_KZ"
    assert is_in_killzone_utc(datetime(2026, 12, 8, 13, 0)) == "NY_KZ"
    assert is_in_killzone_utc(datetime(2026, 12, 8, 14, 30)) == "NY_KZ"  # NY checked first
    assert is_in_killzone_utc(datetime(2026, 12, 8, 20, 0)) is None


def test_sweep_mss_breakout():
    rows = [(100 + i * 0.1, 101 + i * 0.1, 99.5 + i * 0.1, 100.5 + i * 0.1) for i in range(25)]
    # bullish sweep: last wicks below prior-20 low min, closes back above
    rows.append((100.0, 101.0, 98.0, 100.8))
    df = _df(rows)
    sw = detect_liquidity_sweep(df, "BULLISH")
    assert sw["ok"] is True and sw["level"] == 100.0  # min low of prior-20 window (rows 5..24)
    # 3-candle bullish breakout no FVG (c3 low <= c1 high), rising closes
    bo = _df([(99, 100, 98, 99.5), (99.5, 100.5, 98.5, 100), (100, 102, 99, 101), (101, 103, 100, 102), (102, 104, 101.5, 103.5)])
    r = detect_3candle_breakout_no_fvg(bo, "BULLISH")
    assert r["ok"] is True and r["zone"] == (99.0, 102.0)
    # gap up (FVG between c1 and c3) -> blocked
    bo2 = _df([(99, 100, 98, 99.5), (99.5, 100.5, 98.5, 100), (100, 102, 99, 101), (103, 105, 102, 104), (104, 106, 103, 105.5)])
    assert detect_3candle_breakout_no_fvg(bo2, "BULLISH")["ok"] is False
    # MSS: close beyond prev-6 high with big body
    rows2 = [(100, 101, 99, 100.2)] * 20 + [(100, 105, 99.5, 104)]
    m = detect_mss_and_displacement(_df(rows2), "BULLISH")
    assert m["mss"] is True and m["displacement"] is True


def test_run_detectors_status_shape():
    rows = [(100 + i * 0.1, 101 + i * 0.1, 99.5 + i * 0.1, 100.5 + i * 0.1) for i in range(30)]
    out = run_detectors(_df(rows), _df(rows), _df([(100, 101, 99, 100)]),
                        now_dt=datetime(2026, 12, 8, 8, 0))
    assert set(out["status"]) == {"bias_ok", "kz_ok", "liq_ok", "dop_ote_ok", "mss_ok", "disp_ok", "bo3c_no_fvg_ok"}
    assert out["killzone_utc"] == "LONDON_KZ"
    assert out["missing"] == [k for k, v in out["status"].items() if not v]
