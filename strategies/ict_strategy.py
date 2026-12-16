import pandas as pd
import numpy as np

class ICTStrategyEngine:
    def __init__(self, swing_lookback: int = 5, fvg_threshold: float = 0.001):
        self.swing_lookback = swing_lookback
        self.fvg_threshold = fvg_threshold

    def identify_swing_points(self, df: pd.DataFrame) -> pd.DataFrame:
        df = df.copy()
        df['swing_high'] = False
        df['swing_low'] = False

        n = self.swing_lookback
        for i in range(n, len(df) - n):
            high_window = df['high'].iloc[i-n:i+n+1]
            low_window = df['low'].iloc[i-n:i+n+1]

            if df['high'].iloc[i] == high_window.max():
                df.at[df.index[i], 'swing_high'] = True
            if df['low'].iloc[i] == low_window.min():
                df.at[df.index[i], 'swing_low'] = True

        return df

    def detect_liquidity_pools(self, df: pd.DataFrame) -> dict:
        """
        Identify Buy-Side Liquidity (BSL) near recent swing highs and Equal Highs (EQH),
        and Sell-Side Liquidity (SSL) near recent swing lows and Equal Lows (EQL).
        """
        df = self.identify_swing_points(df)
        swing_highs = df[df['swing_high']]['high'].tolist()
        swing_lows = df[df['swing_low']]['low'].tolist()

        bsl = swing_highs[-1] if swing_highs else df['high'].max()
        ssl = swing_lows[-1] if swing_lows else df['low'].min()

        return {
            'bsl': bsl,
            'ssl': ssl,
            'equal_highs': len(swing_highs) > 1 and abs(swing_highs[-1] - swing_highs[-2]) / swing_highs[-1] < 0.002,
            'equal_lows': len(swing_lows) > 1 and abs(swing_lows[-1] - swing_lows[-2]) / swing_lows[-1] < 0.002
        }

    def detect_fvg(self, df: pd.DataFrame) -> list:
        """
        Detect Fair Value Gaps across 3 consecutive candles.
        Bullish Fvg: Low of candle 3 > High of candle 1
        Bearish Fvg: High of candle 3 < Low of candle 1
        """
        fvgs = []
        for i in range(2, len(df)):
            c1_high = df['high'].iloc[i-2]
            c1_low = df['low'].iloc[i-2]
            c3_high = df['high'].iloc[i]
            c3_low = df['low'].iloc[i]

            # Bullish FVG
            if c3_low > c1_high:
                fvgs.append({
                    'type': 'bullish',
                    'index': i,
                    'timestamp': df['timestamp'].iloc[i],
                    'top': c3_low,
                    'bottom': c1_high,
                    'ce': (c3_low + c1_high) / 2
                })
            # Bearish FVG
            elif c3_high < c1_low:
                fvgs.append({
                    'type': 'bearish',
                    'index': i,
                    'timestamp': df['timestamp'].iloc[i],
                    'top': c1_low,
                    'bottom': c3_high,
                    'ce': (c1_low + c3_high) / 2
                })
        return fvgs

    def detect_order_blocks(self, df: pd.DataFrame) -> list:
        """
        Detect Order Blocks: last opposite candle before an impulse break of structure.
        """
        obs = []
        df = self.identify_swing_points(df)
        for i in range(3, len(df)):
            # Check for strong bullish impulse
            if df['close'].iloc[i] > df['open'].iloc[i] and (df['close'].iloc[i] - df['open'].iloc[i]) > (df['high'].iloc[i] - df['low'].iloc[i]) * 0.6:
                # Look for last down candle in preceding 3 candles
                for j in range(i-1, max(0, i-4), -1):
                    if df['close'].iloc[j] < df['open'].iloc[j]:
                        obs.append({
                            'type': 'bullish_ob',
                            'index': j,
                            'timestamp': df['timestamp'].iloc[j],
                            'high': df['high'].iloc[j],
                            'low': df['low'].iloc[j]
                        })
                        break
            # Check for strong bearish impulse
            elif df['close'].iloc[i] < df['open'].iloc[i] and (df['open'].iloc[i] - df['close'].iloc[i]) > (df['high'].iloc[i] - df['low'].iloc[i]) * 0.6:
                for j in range(i-1, max(0, i-4), -1):
                    if df['close'].iloc[j] > df['open'].iloc[j]:
                        obs.append({
                            'type': 'bearish_ob',
                            'index': j,
                            'timestamp': df['timestamp'].iloc[j],
                            'high': df['high'].iloc[j],
                            'low': df['low'].iloc[j]
                        })
                        break
        return obs

    def zones(self, df: pd.DataFrame) -> list:
        """Chart-ready OB/FVG zones with validity flags (pro rendering):
        [{kind:'ob'|'fvg', type, top, bottom, ce, timestamp, status:'valid'|'mitigated'}]
        Latest valid + latest mitigated per direction (max 8)."""
        if df is None or len(df) < 10:
            return []
        out = []

        def c(x):
            return {k: (str(v) if k == "timestamp" else (self._fmt(v) if isinstance(v, (int, float)) and k != "index" else v))
                    for k, v in x.items() if k != "index"}

        closes = df["close"].tolist()
        # OBs
        ob_seen = {"bullish": {"valid": None, "mitigated": None},
                   "bearish": {"valid": None, "mitigated": None}}
        for ob in reversed(self.detect_order_blocks(df)):
            kind = "bullish" if "bullish" in str(ob["type"]) else "bearish"
            tail = closes[int(ob["index"]) + 1:]
            dead = (kind == "bullish" and any(x < ob["low"] for x in tail)) or \
                   (kind == "bearish" and any(x > ob["high"] for x in tail))
            slot = "mitigated" if dead else "valid"
            if ob_seen[kind][slot] is None:
                ob_seen[kind][slot] = {**c(ob), "kind": "ob", "top": self._fmt(ob["high"]),
                                      "bottom": self._fmt(ob["low"]), "ce": None, "status": slot,
                                      "type": kind}
            if all(v is not None for d in ob_seen.values() for v in d.values()):
                break
        for d in ob_seen.values():
            out += [v for v in d.values() if v]
        # FVGs
        fv_seen = {"bullish": {"valid": None, "mitigated": None},
                   "bearish": {"valid": None, "mitigated": None}}
        for fv in reversed(self.detect_fvg(df)):
            kind = fv["type"]
            tail = closes[int(fv["index"]) + 1:]
            dead = (kind == "bullish" and any(x < fv["ce"] for x in tail)) or \
                   (kind == "bearish" and any(x > fv["ce"] for x in tail))
            slot = "mitigated" if dead else "valid"
            if fv_seen[kind][slot] is None:
                fv_seen[kind][slot] = {**c(fv), "kind": "fvg", "status": slot}
            if all(v is not None for d in fv_seen.values() for v in d.values()):
                break
        for d in fv_seen.values():
            out += [v for v in d.values() if v]
        return out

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

    def analyze(self, df: pd.DataFrame) -> dict:
        """Snapshot for the dashboard: bias, zone, liquidity, latest FVG/OB."""
        if df is None or len(df) < 30:
            return {"bias": "NEUTRAL", "zone": "-", "equilibrium": None, "bsl": None, "ssl": None,
                    "latest_fvg": None, "latest_ob": None, "price": None}
        sw = self.identify_swing_points(df)
        liq = self.detect_liquidity_pools(df)
        highs = sw.loc[sw["swing_high"], "high"].tolist()
        lows = sw.loc[sw["swing_low"], "low"].tolist()
        bias = "NEUTRAL"
        if len(highs) >= 2 and len(lows) >= 2:
            if highs[-1] > highs[-2] and lows[-1] > lows[-2]:
                bias = "BULLISH"
            elif highs[-1] < highs[-2] and lows[-1] < lows[-2]:
                bias = "BEARISH"
        hi, lo = float(df["high"].max()), float(df["low"].min())
        eq = (hi + lo) / 2
        price = float(df["close"].iloc[-1])
        zone = "DISCOUNT" if price < eq else ("PREMIUM" if price > eq else "EQUILIBRIUM")
        fvgs = self.detect_fvg(df)
        obs = self.detect_order_blocks(df)
        def conv(x):
            return {k: (str(v) if k == "timestamp" else (self._fmt(v) if isinstance(v, (int, float)) and k not in ("index",) else v)) for k, v in x.items()}
        # Recent swing points for chart overlays
        swings = []
        sw_idx = sw.reset_index(drop=True)
        for i, r in sw_idx.iterrows():
            if r["swing_high"]:
                swings.append({"t": str(r["timestamp"]), "price": self._fmt(r["high"]), "kind": "H"})
            elif r["swing_low"]:
                swings.append({"t": str(r["timestamp"]), "price": self._fmt(r["low"]), "kind": "L"})
        swings = swings[-14:]

        def _valid_obs(frame):
            """Latest UNMITIGATED bullish + bearish OBs of a frame (ICT: OB dies once mitigated)."""
            def pick(kind):
                for ob in reversed(self.detect_order_blocks(frame)):
                    if kind not in str(ob["type"]):
                        continue
                    tail = frame.iloc[int(ob["index"]) + 1:]
                    if kind == "bullish" and (tail["close"] < ob["low"]).any():
                        continue
                    if kind == "bearish" and (tail["close"] > ob["high"]).any():
                        continue
                    return conv(ob)
                return None
            return {"bullish": pick("bullish"), "bearish": pick("bearish")}

        return {
            "bias": bias, "zone": zone, "equilibrium": self._fmt(eq),
            "bsl": self._fmt(liq["bsl"]), "ssl": self._fmt(liq["ssl"]),
            "equal_highs": bool(liq["equal_highs"]), "equal_lows": bool(liq["equal_lows"]),
            "latest_fvg": conv(fvgs[-1]) if fvgs else None,
            "latest_ob": conv(obs[-1]) if obs else None,
            "zones": self.zones(df),
            "obs_valid": _valid_obs(df),
            "obs_htf": {},
            "price": self._fmt(price),
            "swings": swings,
        }

    def evaluate_conditions(self, df: pd.DataFrame, bias_h4: str = "NEUTRAL", bias_h1: str = "NEUTRAL") -> dict:
        """Pro-trader checklist: every condition must be met before a trade is trusted."""
        a = self.analyze(df)
        if df is None or len(df) < 30 or a.get("price") is None:
            empty = [{"name": n, "met": False, "detail": "no data"} for n in
                     ["H4 Bias aligned", "H1 Bias aligned", "Zone Premium/Discount", "Liquidity Sweep", "MSS / CHoCH", "POI (FVG / OB)"]]
            return {"long": {"conditions": empty, "met_count": 0, "passed": False},
                    "short": {"conditions": empty, "met_count": 0, "passed": False}, "analysis": a}

        sw = self.identify_swing_points(df)
        liq = self.detect_liquidity_pools(df)
        recent_low = float(df["low"].iloc[-5:-1].min())
        recent_high = float(df["high"].iloc[-5:-1].max())
        sh = sw.loc[sw["swing_high"], "high"]
        sl_ = sw.loc[sw["swing_low"], "low"]
        last_sh = float(sh.iloc[-1]) if len(sh) else float(df["high"].max())
        last_sl = float(sl_.iloc[-1]) if len(sl_) else float(df["low"].min())
        close = float(df["close"].iloc[-1])

        sweep_long = recent_low <= float(liq["ssl"]) * 1.002
        sweep_short = recent_high >= float(liq["bsl"]) * 0.998
        mss_long = close > last_sh
        mss_short = close < last_sl

        fvg = a.get("latest_fvg") or {}
        ob = a.get("latest_ob") or {}
        poi_long = (fvg.get("type") == "bullish") or ("bullish" in str(ob.get("type", "")))
        poi_short = (fvg.get("type") == "bearish") or ("bearish" in str(ob.get("type", "")))

        def build(direction):
            if direction == "LONG":
                conds = [
                    {"name": "H4 Bias = BULLISH", "met": bias_h4 == "BULLISH", "detail": f"H4: {bias_h4}"},
                    {"name": "H1 Bias = BULLISH", "met": bias_h1 == "BULLISH", "detail": f"H1: {bias_h1}"},
                    {"name": "Price in DISCOUNT (< EQ)", "met": a["zone"] == "DISCOUNT", "detail": f"Zone: {a['zone']}"},
                    {"name": "Liquidity Sweep (SSL grab)", "met": bool(sweep_long), "detail": f"SSL {liq['ssl']}"},
                    {"name": "MSS / CHoCH (close > swing high)", "met": bool(mss_long), "detail": f"SH {self._fmt(last_sh)}"},
                    {"name": "POI nearby (Bullish FVG / OB)", "met": bool(poi_long), "detail": (fvg.get("type") or ob.get("type") or "none")},
                ]
            else:
                conds = [
                    {"name": "H4 Bias = BEARISH", "met": bias_h4 == "BEARISH", "detail": f"H4: {bias_h4}"},
                    {"name": "H1 Bias = BEARISH", "met": bias_h1 == "BEARISH", "detail": f"H1: {bias_h1}"},
                    {"name": "Price in PREMIUM (> EQ)", "met": a["zone"] == "PREMIUM", "detail": f"Zone: {a['zone']}"},
                    {"name": "Liquidity Sweep (BSL grab)", "met": bool(sweep_short), "detail": f"BSL {liq['bsl']}"},
                    {"name": "MSS / CHoCH (close < swing low)", "met": bool(mss_short), "detail": f"SL {self._fmt(last_sl)}"},
                    {"name": "POI nearby (Bearish FVG / OB)", "met": bool(poi_short), "detail": (fvg.get("type") or ob.get("type") or "none")},
                ]
            met = sum(1 for c in conds if c["met"])
            return {"conditions": conds, "met_count": met, "passed": met == len(conds)}

        return {"long": build("LONG"), "short": build("SHORT"), "analysis": a}

    def evaluate_signal(self, df: pd.DataFrame, pair: str, timeframe: str) -> dict:
        """
        Evaluate full ICT rules on closed candles:
        1. Liquidity Sweep / Grab check
        2. Market Structure Shift (MSS) / CHoCH check
        3. Premium / Discount check
        4. Generate Entry, SL, TP1, TP2, R:R
        """
        if len(df) < 30:
            return None

        df = self.identify_swing_points(df)
        liq = self.detect_liquidity_pools(df)
        fvgs = self.detect_fvg(df)
        obs = self.detect_order_blocks(df)

        current_price = df['close'].iloc[-1]
        high_range = df['high'].max()
        low_range = df['low'].min()
        equilibrium = (high_range + low_range) / 2

        # Check recent sweep (e.g. low pierced SSL and bounced, or high pierced BSL and dropped)
        recent_low = df['low'].iloc[-5:-1].min()
        recent_high = df['high'].iloc[-5:-1].max()

        signal = None

        # Bullish setup: Price swept SSL (below low_range or recent low) and is in Discount zone (< equilibrium)
        if recent_low <= liq['ssl'] * 1.002 and current_price < equilibrium:
            # Check for bullish MSS / CHoCH (closing above recent swing high)
            recent_swing_high = df[df['swing_high']]['high'].tail(1)
            sh_val = recent_swing_high.values[0] if not recent_swing_high.empty else high_range

            if df['close'].iloc[-1] > sh_val:
                entry = current_price
                sl = recent_low - (current_price * 0.002) # SL below sweep low
                risk = entry - sl
                tp1 = entry + (risk * 1.5)
                tp2 = entry + (risk * 3.0)
                rr = round((tp1 - entry) / risk, 2)

                signal = {
                    'timestamp': str(df['timestamp'].iloc[-1]),
                    'pair': pair,
                    'direction': 'LONG',
                    'entry': self._fmt(entry),
                    'sl': self._fmt(sl),
                    'tp1': self._fmt(tp1),
                    'tp2': self._fmt(tp2),
                    'risk_reward': rr,
                    'timeframe': timeframe,
                    'strategy_name': 'ICT Master Concepts - Liquidity Sweep & MSS'
                }

        # Bearish setup: Price swept BSL (above high_range) and is in Premium zone (> equilibrium)
        elif recent_high >= liq['bsl'] * 0.998 and current_price > equilibrium:
            recent_swing_low = df[df['swing_low']]['low'].tail(1)
            sl_val = recent_swing_low.values[0] if not recent_swing_low.empty else low_range

            if df['close'].iloc[-1] < sl_val:
                entry = current_price
                sl = recent_high + (current_price * 0.002) # SL above sweep high
                risk = sl - entry
                tp1 = entry - (risk * 1.5)
                tp2 = entry - (risk * 3.0)
                rr = round((entry - tp1) / risk, 2)

                signal = {
                    'timestamp': str(df['timestamp'].iloc[-1]),
                    'pair': pair,
                    'direction': 'SHORT',
                    'entry': self._fmt(entry),
                    'sl': self._fmt(sl),
                    'tp1': self._fmt(tp1),
                    'tp2': self._fmt(tp2),
                    'risk_reward': rr,
                    'timeframe': timeframe,
                    'strategy_name': 'ICT Master Concepts - Liquidity Sweep & MSS'
                }

        return signal

if __name__ == '__main__':
    from data_feed import DataFeed
    feed = DataFeed()
    df = feed.fetch_ohlcv('BTC/USDT', '1h', 100)
    engine = ICTStrategyEngine()
    sig = engine.evaluate_signal(df, 'BTC/USDT', '1h')
    print("Test Signal Evaluation:", sig)
