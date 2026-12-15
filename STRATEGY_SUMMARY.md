# ICT Master Concepts Strategy Summary

Based on *ICT Master Concepts By Zakaria*, this document outlines the core trading strategy rules, framework, and workflow for the automated signal scanner and backtester.

---

## 1. Core Framework & Top-Down Analysis (TDA)
The strategy follows a strict top-down multi-timeframe approach to align macro bias with micro execution:
- **D1 (Daily) & H4 (4-Hour)**: 
  - Determine **Daily Bias**: Examine market structure (Higher Highs, Higher Lows / Lower Highs, Lower Lows).
  - Identify target liquidity pools (BSL, SSL, EQH, EQL) and whether price is in **Premium** (above 0.5 Equilibrium) or **Discount** (below 0.5 Equilibrium).
- **H1 (1-Hour)**:
  - Connect session liquidity with market structure (`BOS`, `CHoCH`, `MSS`).
- **M15 (15-Minute)**:
  - Monitor lower timeframe structure shift and immediate liquidity sweeps.
- **M5 (5-Minute)**:
  - Pinpoint exact entry, Stop Loss (SL), and Take Profit (TP) levels using refined Order Blocks (OB) or Fair Value Gaps (FVG) following an MSS.

---

## 2. Key Concepts & Definitions

1. **Market Structure (BOS, CHoCH, MSS)**:
   - **Swing High / Low**: Candlestick swing points.
   - **BOS (Break of Structure)**: Continuation of the current trend (breaking a prior high in uptrend or prior low in downtrend with a candle close).
   - **CHoCH (Change of Character)**: Early warning sign of trend change (breaking the last structural low/high).
   - **MSS (Market Structure Shift)**: Confirmed institutional shift in market structure, often following a liquidity sweep.
     - *Bullish MSS*: Sweeps sell-side liquidity (SSL/EQL) $\rightarrow$ breaks prior structural high with impulse $\rightarrow$ seek long entries in **Discount** zone at Bullish OB or FVG.
     - *Bearish MSS*: Sweeps buy-side liquidity (BSL/EQH) $\rightarrow$ breaks prior structural low with impulse $\rightarrow$ seek short entries in **Premium** zone at Bearish OB or FVG.

2. **Liquidity**:
   - **BSL (Buy-Side Liquidity)**: Resting stop losses above previous highs / equal highs (EQH). Target for shorts or liquidity grab before bearish reversal.
   - **SSL (Sell-Side Liquidity)**: Resting stop losses below previous lows / equal lows (EQL). Target for longs or liquidity grab before bullish reversal.
   - **Liquidity Sweep / Grab**: Temporary piercing or absorption of liquidity levels followed by a rapid reversal.

3. **POI (Points of Interest) - FVG & Order Block**:
   - **FVG (Fair Value Gap)**: Price imbalance created by rapid movement across 3 consecutive candles where wicks do not overlap. **Consequent Encroachment (CE)** is the 50% midpoint of the FVG.
   - **Order Block (OB)**: The last opposite candle (e.g., last down candle before a strong up move for Bullish OB) preceding an impulse break of structure.

4. **Kill Zones (Timing)**:
   - **Asian Session**: Range-bound, establishing initial high/low and liquidity.
   - **London Session**: Expansion, liquidity sweeps, and trend establishment.
   - **New York Session**: Continuation, retracement, or reversal of London movement.

---

## 3. Entry & Risk Management Rules (The Golden Rules)

1. **No Sweep = No Trade**: Price must first sweep or grab recognized liquidity (BSL/SSL/EQH/EQL) before any entry setup is considered.
2. **No MSS = No Trade**: Following the liquidity sweep, there must be a confirmed Market Structure Shift (MSS) in the intended direction.
3. **Premium / Discount Alignment**:
   - For Longs: Price must be in the **Discount** zone ($< 0.5$ Fib).
   - For Shorts: Price must be in the **Premium** zone ($> 0.5$ Fib).
4. **Risk per Trade**: Risk must be strictly $\le 1\%$ of account equity per trade.
5. **Stop Loss & Take Profit**:
   - **SL**: Placed beyond the sweep extreme (swing high/low or OB boundary).
   - **TP1 / TP2**: Set at opposing liquidity pools (EQH/EQL or higher timeframe FVG/OB).

---

## 4. Identified Ambiguities & Technical Notes for Implementation
- *Automating Liquidity Sweeps*: Defining exact algorithmic detection of swing highs/lows and liquidity sweeps (e.g., price piercing a rolling N-period high/low by a small buffer and closing back inside).
- *MSS Confirmation*: In automated backtesting, MSS is defined as a candle close breaking the most recent opposing swing high/low after a sweep event within a specified lookback window.
- *Timeframe Alignment*: Live scanner evaluates closed candles on configurable timeframes (e.g. H1/M15/M5).
