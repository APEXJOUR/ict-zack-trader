import sys, os, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "backend"))

import pandas as pd
from mt5_feed import MT5Feed
from orchestrator import lot_size, decision_json, run_orchestrator
from strategies.guide_engine import GuideEngine
from tests.test_guide_engine import _setup


def test_mt5_unavailable_falls_back_gracefully():
    f = MT5Feed()
    # package/terminal may or may not exist on this machine: either way no crash
    assert f.fetch_ohlcv("XAUUSD", "15m", 10) is None or f.available()
    assert f.tick("XAUUSD") is None or f.available()


def test_tick_freshness_gate():
    now_ms = int(time.time() * 1000)
    assert MT5Feed.is_fresh({"time_msc": now_ms, "bid": 1, "ask": 1.1}) is True
    assert MT5Feed.is_fresh({"time_msc": now_ms - 120_000, "bid": 1, "ask": 1.1}) is False  # 120s > 30s
    assert MT5Feed.is_fresh(None) is False
    assert MT5Feed.is_fresh({"bid": 1}) is False


def test_lot_size_by_risk():
    # 10000 balance, 1% risk = $100; XAUUSD: entry 3670 SL 3660 (10$) contract 100 -> loss/lot 1000 -> 0.10 lots
    r = lot_size(10000, 1.0, 3670, 3660, contract_size=100)
    assert r["valid"] is True and r["lots"] == 0.1 and r["risk_amount"] == 100.0
    # tiny risk that floors below min lot -> 0 / invalid
    r2 = lot_size(100, 0.5, 3670, 3660, contract_size=100)
    assert r2["lots"] == 0.0 and r2["valid"] is False
    # EURUSD-sized contract
    r3 = lot_size(10000, 1.0, 1.0850, 1.0800, contract_size=100000)
    assert r3["lots"] == 0.2  # dist 0.005 * 100000 = $500/lot; $100 risk -> 0.20 lots


def test_orchestrator_structured_json():
    out = run_orchestrator(GuideEngine(), _setup(), manual_bias="BULLISH",
                           bias_auto="NEUTRAL", pair="TEST", timeframe="15m")
    assert out["pair"] == "TEST"
    assert out["decision"] in ("TRADE_LONG", "WAIT")
    steps = out["sides"]["long"]["steps"]
    assert set(steps) == {f"step{i}" for i in range(1, 7)}
    assert out["risk_rules"]["daily_cut_r"] == -2.0
    d = decision_json(GuideEngine().evaluate(_setup(), manual_bias="BULLISH"), "T", "15m")
    assert d["sides"]["long"]["core_steps_2_5_6_met"] is True


def test_data_is_fresh_gate():
    from data_feed import DataFeed
    fresh = pd.DataFrame({"timestamp": [str(pd.Timestamp.utcnow() - pd.Timedelta(minutes=5))]})
    stale = pd.DataFrame({"timestamp": ["2026-01-01 00:00"]})
    assert DataFeed.data_is_fresh(fresh, "15m") is True
    assert DataFeed.data_is_fresh(stale, "15m") is False
