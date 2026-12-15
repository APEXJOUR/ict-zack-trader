import pandas as pd
import numpy as np
try:
    from strategies.ict_strategy import ICTStrategyEngine
except ImportError:
    import sys, os
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    from strategies.ict_strategy import ICTStrategyEngine

class Backtester:
    def __init__(self, initial_balance: float = 10000.0, risk_pct: float = 1.0, fee_pct: float = 0.00075, slippage_pct: float = 0.0005):
        self.initial_balance = initial_balance
        self.risk_pct = risk_pct
        self.fee_pct = fee_pct
        self.slippage_pct = slippage_pct
        self.strategy = ICTStrategyEngine()

    def run(self, df: pd.DataFrame, pair: str, timeframe: str) -> dict:
        """
        Run backtest on historical OHLCV data.
        Simulates trades based on strategy signals, tracking equity, drawdown, win rate, etc.
        """
        if df.empty or len(df) < 50:
            return {
                'total_trades': 0,
                'win_rate': 0.0,
                'profit_factor': 0.0,
                'max_drawdown': 0.0,
                'expectancy': 0.0,
                'final_equity': self.initial_balance,
                'equity_curve': [self.initial_balance]
            }

        equity = self.initial_balance
        peak_equity = equity
        max_dd = 0.0
        equity_curve = [equity]

        trades = []

        # Walk-forward split: use first 70% for in-sample / calibration context, test on last 30%
        split_idx = int(len(df) * 0.7)
        test_df = df.iloc[split_idx:].reset_index(drop=True)
        if len(test_df) < 20:
            test_df = df # Fallback if small dataset

        # Simulate bar by bar
        i = 30
        while i < len(test_df) - 5:
            window = test_df.iloc[:i+1]
            signal = self.strategy.evaluate_signal(window, pair, timeframe)

            if signal:
                entry = signal['entry']
                sl = signal['sl']
                tp1 = signal['tp1']
                tp2 = signal['tp2']
                direction = signal['direction']

                # Apply slippage
                if direction == 'LONG':
                    entry *= (1 + self.slippage_pct)
                    sl *= (1 - self.slippage_pct)
                    tp1 *= (1 - self.slippage_pct)
                else:
                    entry *= (1 - self.slippage_pct)
                    sl *= (1 + self.slippage_pct)
                    tp1 *= (1 + self.slippage_pct)

                risk_amount = equity * (self.risk_pct / 100.0)
                risk_per_unit = abs(entry - sl)
                if risk_per_unit == 0:
                    i += 1
                    continue

                position_size = risk_amount / risk_per_unit

                # Check future candles for outcome (TP1 hit, TP2 hit, or SL hit)
                trade_result = 'OPEN'
                pnl = 0.0
                exit_price = entry

                for j in range(i+1, min(i+25, len(test_df))):
                    c_high = test_df['high'].iloc[j]
                    c_low = test_df['low'].iloc[j]
                    c_close = test_df['close'].iloc[j]

                    if direction == 'LONG':
                        if c_low <= sl:
                            trade_result = 'SL_HIT'
                            exit_price = sl
                            break
                        elif c_high >= tp1:
                            trade_result = 'TP1_HIT'
                            exit_price = tp1
                            break
                    else: # SHORT
                        if c_high >= sl:
                            trade_result = 'SL_HIT'
                            exit_price = sl
                            break
                        elif c_low <= tp1:
                            trade_result = 'TP1_HIT'
                            exit_price = tp1
                            break

                if trade_result == 'OPEN':
                    # Close at current close if neither hit within window
                    exit_price = test_df['close'].iloc[min(i+20, len(test_df)-1)]
                    trade_result = 'EXPIRED'

                # Calculate PnL
                if direction == 'LONG':
                    pnl = (exit_price - entry) * position_size
                else:
                    pnl = (entry - exit_price) * position_size

                # Apply fees
                fees = (entry + exit_price) * position_size * self.fee_pct
                pnl -= fees

                equity += pnl
                equity_curve.append(equity)

                if equity > peak_equity:
                    peak_equity = equity
                dd = (peak_equity - equity) / peak_equity * 100.0
                if dd > max_dd:
                    max_dd = dd

                trades.append({
                    'pnl': pnl,
                    'result': trade_result,
                    'win': pnl > 0
                })

                # Jump index forward after trade execution
                i += 10
            else:
                i += 1

        total_trades = len(trades)
        if total_trades > 0:
            wins = [t for t in trades if t['win']]
            losses = [t for t in trades if not t['win']]
            win_rate = (len(wins) / total_trades) * 100.0
            gross_profits = sum([t['pnl'] for t in wins]) if wins else 0.0
            gross_losses = abs(sum([t['pnl'] for t in losses])) if losses else 1.0
            profit_factor = gross_profits / gross_losses if gross_losses > 0 else gross_profits
            avg_win = sum([t['pnl'] for t in wins]) / len(wins) if wins else 0.0
            avg_loss = abs(sum([t['pnl'] for t in losses]) / len(losses)) if losses else 1.0
            expectancy = (win_rate / 100.0 * avg_win) - ((1.0 - win_rate / 100.0) * avg_loss)
        else:
            win_rate = 0.0
            profit_factor = 0.0
            expectancy = 0.0

        return {
            'total_trades': total_trades,
            'win_rate': round(win_rate, 2),
            'profit_factor': round(profit_factor, 2),
            'max_drawdown': round(max_dd, 2),
            'expectancy': round(expectancy, 2),
            'final_equity': round(equity, 2),
            'equity_curve': equity_curve
        }

if __name__ == '__main__':
    from data_feed import DataFeed
    feed = DataFeed()
    df = feed.fetch_ohlcv('BTC/USDT', '1h', 500)
    bt = Backtester()
    res = bt.run(df, 'BTC/USDT', '1h')
    print("Backtest Results:", res)
