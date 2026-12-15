import sys
import os

# Add parent directory to sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import pytest
import pandas as pd
import numpy as np
from strategies.ict_strategy import ICTStrategyEngine
from backend.backtester import Backtester

@pytest.fixture
def sample_ohlcv():
    np.random.seed(42)
    dates = pd.date_range(start='2026-01-01', periods=100, freq='h')
    close = 50000 + np.cumsum(np.random.randn(100) * 100)
    high = close + np.random.rand(100) * 50
    low = close - np.random.rand(100) * 50
    open_p = close + (np.random.rand(100) - 0.5) * 50
    volume = np.random.rand(100) * 1000

    df = pd.DataFrame({
        'timestamp': dates,
        'open': open_p,
        'high': high,
        'low': low,
        'close': close,
        'volume': volume
    })
    return df

def test_swing_points(sample_ohlcv):
    engine = ICTStrategyEngine(swing_lookback=3)
    df_swings = engine.identify_swing_points(sample_ohlcv)
    assert 'swing_high' in df_swings.columns
    assert 'swing_low' in df_swings.columns
    assert df_swings['swing_high'].dtype == bool
    assert df_swings['swing_low'].dtype == bool

def test_fvg_detection(sample_ohlcv):
    engine = ICTStrategyEngine()
    fvgs = engine.detect_fvg(sample_ohlcv)
    assert isinstance(fvgs, list)
    if len(fvgs) > 0:
        fvg = fvgs[0]
        assert 'type' in fvg
        assert 'top' in fvg
        assert 'bottom' in fvg
        assert 'ce' in fvg

def test_order_blocks(sample_ohlcv):
    engine = ICTStrategyEngine()
    obs = engine.detect_order_blocks(sample_ohlcv)
    assert isinstance(obs, list)

def test_backtester_run(sample_ohlcv):
    bt = Backtester(initial_balance=10000.0)
    result = bt.run(sample_ohlcv, 'BTC/USDT', '1h')
    assert isinstance(result, dict)
    assert 'total_trades' in result
    assert 'win_rate' in result
    assert 'profit_factor' in result
    assert 'max_drawdown' in result
    assert 'final_equity' in result
    assert 'equity_curve' in result
    assert len(result['equity_curve']) >= 1
