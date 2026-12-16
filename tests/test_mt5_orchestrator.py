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


def test_compute_sync_freshness_and_diff():
    from mt5_feed import compute_sync
    now = 1_700_000_000
    base = dict(symbol="XAUUSD", bid=3670.0, ask=3670.3, tick_time=now, tick_msc=now * 1000,
                bar_time=now - 300, bar_close=3669.5, digits=2, point=0.01, server="Broker-Live",
                now_ts=now)
    r = compute_sync(**base, chart_price=3670.0, chart_ts_utc=now)
    assert r["synced"] is True and r["is_fresh"] is True
    assert r["price_diff_from_bid"] == 0.0 and r["spread_points"] == 30.0
    assert r["mt5_mid"] == 3670.15 and r["broker_server"] == "Broker-Live"
    # stale tick > 1.5s -> not fresh, not synced even if price matches
    r2 = compute_sync(**{**base, "tick_time": now - 5}, chart_price=3670.0)
    assert r2["is_fresh"] is False and r2["synced"] is False and r2["tick_age_sec"] == 5.0
    # price drift vs bid -> not synced, diff in points reported
    r3 = compute_sync(**base, chart_price=3672.0)
    assert r3["synced"] is False and r3["price_diff_points"] == 200.0


def test_sync_and_diff_without_mt5_graceful():
    from mt5_feed import sync_and_diff_price
    r = sync_and_diff_price("XAUUSD", chart_price=3670.0)
    # on a machine without MT5 terminal: graceful reason; with MT5: full dict
    assert r["synced"] is False or "mt5_bid" in r
    if not r["synced"]:
        assert "reason" in r


def test_data_is_fresh_gate():
    from data_feed import DataFeed
    fresh = pd.DataFrame({"timestamp": [str(pd.Timestamp.utcnow() - pd.Timedelta(minutes=5))]})
    stale = pd.DataFrame({"timestamp": ["2026-01-01 00:00"]})
    assert DataFeed.data_is_fresh(fresh, "15m") is True
    assert DataFeed.data_is_fresh(stale, "15m") is False
