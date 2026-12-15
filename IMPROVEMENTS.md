# Proposed System Improvements (IMPROVEMENTS.md)

While the core rules follow *ICT Master Concepts By Zakaria* strictly, the following system-level and quantitative improvements are proposed for robust automated signal scanning and backtesting:

1. **Multi-Timeframe Confluence Scoring**:
   - Instead of binary signal generation, compute a confluence score (0–100%) based on Daily Bias alignment, Kill Zone timing, FVG/OB quality, and R:R ratio.
2. **Dynamic Volatility-Based Stop Loss**:
   - Incorporate Average True Range (ATR) buffer on top of structural swing points to account for exchange spread and wick spikes.
3. **Partial Take Profit Scaling (TP1 / TP2)**:
   - Close 50% position size at TP1 (1:1.5 R:R) and move Stop Loss to break-even, letting the remaining 50% run to TP2 (opposing liquidity pool).
4. **Session & Spread Filtering**:
   - Automatically filter out signals during low-liquidity hours or excessive exchange spread/slippage conditions in backtesting.
5. **Walk-Forward Optimization**:
   - Implement rolling walk-forward training/testing splits to prevent curve-fitting and over-optimization of swing lookback parameters.
