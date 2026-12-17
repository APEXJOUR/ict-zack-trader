"""Support & Resistance Breakout + Retracement strategy (ZTC Bootcamp doc).

Mechanical entry model fused with the ICT/ZTC context filter:
  Point A : horizontal level anchored on the BODY (close) of a swing candle.
  Point B : second wick contact that RESPECTS the level (no closing break).
  Breakout: >= 3 consecutive impulse candles in breakout direction with
            NO Fair Value Gap between candle 1 and candle 3
            (bullish: low[i+2] <= high[i] | bearish: high[i+2] >= low[i]).
  Pullback: price comes back and TOUCHES the broken level (polarity flip)
            with a rejection candle -> entry.
Risk: SL beyond the pullback extreme (+0.2% buffer), TP1 >= 2R, TP2 = 3R.
Only emitted when the direction aligns with the HTF (H4) bias — the
"ztc_approved" gate from the LangChain orchestration blueprint.
"""
import pandas as pd


class SRBreakoutEngine:
    def __init__(self, swing_n=3, tol_pct=0.0015, buffer_pct=0.002, min_rr=2.0,
                 atr_sl_mult=0.75, max_risk_atr=2.5):
        self.swing_n = swing_n
        self.tol_pct = tol_pct
        self.buffer_pct = buffer_pct
        self.min_rr = min_rr
        self.atr_sl_mult = atr_sl_mult      # SL buffer = max(pct*entry, atr*mult)
        self.max_risk_atr = max_risk_atr     # cap SL width so it can't run away on a wick

    # ---------- helpers ----------
    @staticmethod
    def _fmt(v):
        v = float(v)
        if abs(v) >= 100:
            return round(v, 2)
        if abs(v) >= 10:
            return round(v, 3)
        if abs(v) >= 1:
            return round(v, 4)
        return round(v, 5)

    @staticmethod
    def _atr(df, period=14):
        """Wilder-style ATR on close-to-close ranges, last value."""
        if df is None or len(df) < period + 1:
            return None
        c = df["close"].astype(float).tolist()
        h = df["high"].astype(float).tolist()
        l = df["low"].astype(float).tolist()
        trs = []
        for i in range(1, len(c)):
            tr = max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1]))
            trs.append(tr)
        if not trs:
            return None
        return sum(trs[-period:]) / period

    # ---------- helpers ----------
    @staticmethod
    def _fmt(v):
        v = float(v)
        if abs(v) >= 100:
            return round(v, 2)
        if abs(v) >= 10:
            return round(v, 3)
        if abs(v) >= 1:
            return round(v, 4)
        return round(v, 5)

    def _swings(self, df):
        """Fractal swings with N=3 (ZTC lesson 14). Returns list of dicts."""
        n = self.swing_n
        out = []
        highs, lows = df["high"].tolist(), df["low"].tolist()
        for i in range(n, len(df) - n):
            if highs[i] == max(highs[i - n:i + n + 1]) and highs[i] > highs[i - 1]:
                out.append({"idx": i, "kind": "H", "price": highs[i]})
            elif lows[i] == min(lows[i - n:i + n + 1]) and lows[i] < lows[i - 1]:
                out.append({"idx": i, "kind": "L", "price": lows[i]})
        return out

    def _find_point_b(self, df, level, after_idx, resistance=True, tol=0.0):
        """Second contact respecting the level (wick touch, no closing break)."""
        o, h, l, c = df["open"].tolist(), df["high"].tolist(), df["low"].tolist(), df["close"].tolist()
        for j in range(after_idx + 1, min(len(df), after_idx + 60)):
            if resistance:
                if h[j] >= level - tol and c[j] <= level + tol:
                    return j
            else:
                if l[j] <= level + tol and c[j] >= level - tol:
                    return j
        return None

    def _find_breakout(self, df, level, after_idx, bullish=True):
        """3 consecutive impulse candles crossing the level, no FVG between 1st and 3rd."""
        o, h, l, c = df["open"].tolist(), df["high"].tolist(), df["low"].tolist(), df["close"].tolist()
        for k in range(after_idx + 1, len(df) - 2):
            if bullish:
                if not (c[k] > o[k] and c[k + 1] > o[k + 1] and c[k + 2] > o[k + 2]):
                    continue
                if not (c[k - 1] <= level and c[k + 2] > level):
                    continue
                if l[k + 2] > h[k]:      # FVG gap between candle1 high and candle3 low
                    continue
                return k
            else:
                if not (c[k] < o[k] and c[k + 1] < o[k + 1] and c[k + 2] < o[k + 2]):
                    continue
                if not (c[k - 1] >= level and c[k + 2] < level):
                    continue
                if h[k + 2] < l[k]:
                    continue
                return k
        return None

    def _find_pullback(self, df, level, after_idx, bullish=True, tol=0.0):
        """Return to the broken level after moving away, with a rejection candle."""
        o, h, l, c = df["open"].tolist(), df["high"].tolist(), df["low"].tolist(), df["close"].tolist()
        moved_away = False
        for m in range(after_idx + 1, min(len(df), after_idx + 40)):
            if bullish:
                if h[m] > level + 3 * tol:
                    moved_away = True
                if moved_away and l[m] <= level + tol and c[m] > level and c[m] > o[m]:
                    return m
            else:
                if l[m] < level - 3 * tol:
                    moved_away = True
                if moved_away and h[m] >= level - tol and c[m] < level and c[m] < o[m]:
                    return m
        return None

    # ---------- main evaluation ----------
    def evaluate(self, df, bias_h4="NEUTRAL", pair="", timeframe=""):
        """Returns {long: {...}, short: {...}} checklists; each side carries a
        'signal' dict only when ALL 5 doc conditions pass + H4 bias aligns."""
        result = {}
        if df is None or len(df) < 60:
            empty = [{"name": n, "met": False, "detail": "no data"} for n in
                     ["Point A anchor", "Point B validation", "3-candle impulse breakout",
                      "No FVG in impulse", "Pullback retest + rejection"]]
            for side in ("long", "short"):
                result[side] = {"conditions": empty, "met_count": 0, "passed": False, "signal": None}
            return result

        df = df.reset_index(drop=True)
        swings = self._swings(df)
        o, h, l, c = df["open"].tolist(), df["high"].tolist(), df["low"].tolist(), df["close"].tolist()

        for direction in ("long", "short"):
            bullish = direction == "long"
            want_bias = "BULLISH" if bullish else "BEARISH"
            conds = [
                {"name": "Point A anchor", "met": False, "detail": ""},
                {"name": "Point B validation", "met": False, "detail": ""},
                {"name": "3-candle impulse breakout", "met": False, "detail": ""},
                {"name": "No FVG in impulse", "met": False, "detail": ""},
                {"name": "Pullback retest + rejection", "met": False, "detail": ""},
            ]
            signal = None
            # Most recent swings first; level = BODY close of the swing candle (Point A)
            cands = [s for s in swings if (s["kind"] == "H") == bullish][::-1]
            best = None
            for s in cands[:12]:
                i = s["idx"]
                level = float(c[i])
                tol = abs(level) * self.tol_pct
                # Point B after A
                b = self._find_point_b(df, level, i, resistance=bullish, tol=tol)
                if b is None:
                    continue
                # Breakout after B
                k = self._find_breakout(df, level, b, bullish=bullish)
                if k is None:
                    if best is None:
                        best = (level, i, b, None, None)
                    continue
                # At this point impulse exists by construction and is FVG-clean
                m = self._find_pullback(df, level, k + 2, bullish=bullish, tol=tol)
                # Freshness (LIVE rule): the pullback rejection must be within the
                # last 3 closed candles — older retests are expired, the entry
                # price no longer exists in the live market.
                if m is not None and not (len(df) - 4 <= m <= len(df) - 2):
                    m = None
                if m is None:
                    if best is None:
                        best = (level, i, b, k, None)
                    continue
                best = (level, i, b, k, m)
                break

            if best is not None:
                level, ia, ib, k, m = best
                conds[0]["met"] = True
                conds[0]["detail"] = f"level {self._fmt(level)}"
                conds[1]["met"] = True
                conds[1]["detail"] = str(df['timestamp'].iloc[ib])[:16]
                if k is not None:
                    conds[2]["met"] = True
                    conds[2]["detail"] = "3 candles"
                    conds[3]["met"] = True
                    conds[3]["detail"] = "clean (no FVG)"
                if m is not None:
                    conds[4]["met"] = True
                    conds[4]["detail"] = str(df['timestamp'].iloc[m])[:16]
                    entry = float(c[m])
                    atr = self._atr(df.iloc[:m + 1])
                    buf = max(abs(entry) * self.buffer_pct,
                              atr * self.atr_sl_mult if atr else abs(entry) * self.buffer_pct)
                    if bullish:
                        sl_raw = min(l[k:m + 1])
                        sl = sl_raw - buf
                    else:
                        sl_raw = max(h[k:m + 1])
                        sl = sl_raw + buf
                    risk = abs(entry - sl)
                    # Cap SL width so a single long wick can't blow out the risk (XAUUSD 36pt case)
                    if atr and risk > self.max_risk_atr * atr:
                        shrink = self.max_risk_atr * atr / risk
                        sl = entry - (entry - sl) * shrink if bullish else entry + (sl - entry) * shrink
                        risk = abs(entry - sl)
                    if risk > 0:
                        sgn = 1 if bullish else -1
                        tp1 = entry + sgn * max(self.min_rr * risk, risk * 1.5)
                        tp2 = entry + sgn * max(3 * risk, tp1 - entry if bullish else entry - tp1)
                        if bullish:
                            tp2 = max(tp2, tp1 + risk)
                        else:
                            tp2 = min(tp2, tp1 - risk)
                        signal = {
                            "pair": pair,
                            "direction": "LONG" if bullish else "SHORT",
                            "entry": self._fmt(entry),
                            "sl": self._fmt(sl),
                            "tp1": self._fmt(tp1),
                            "tp2": self._fmt(tp2),
                            "risk_reward": round(abs(tp1 - entry) / risk, 2),
                            "timestamp": str(df["timestamp"].iloc[m]),
                            "timeframe": timeframe,
                            "strategy_name": "SR Breakout + Retracement (ZTC)",
                            "score": 5,
                            "reasons": ["SR Point A/B", "3-candle clean breakout", "Pullback retest"],
                            "sr_level": self._fmt(level),
                            "atr": round(atr, 4) if atr else None,
                        }

            met = sum(1 for x in conds if x["met"])
            passed = met == 5 and signal is not None and bias_h4 == want_bias
            if met == 5 and not passed and signal is not None:
                conds[4]["detail"] += f" | H4 bias {bias_h4} (need {want_bias})"
            result[direction] = {
                "conditions": conds,
                "met_count": met,
                "passed": passed,
                "signal": signal if passed else None,
            }
        return result
