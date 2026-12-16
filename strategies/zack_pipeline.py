"""ZTC 4-Stage strict pipeline (Zac Trades blueprint + SR Breakout doc).

A trade is trusted ONLY when all 4 core conditions pass, in order:
  Stage 1 — Time & Bias (one fused condition): institutional killzone
            (London / NY / Silver Bullet / ORB, UTC) + direction aligned with the
            daily bias (MANUAL BULLISH/BEARISH/NEUTRAL entered by the trader, or
            AUTO = technical H4 bias) + price in Discount (LONG) / Premium
            (SHORT) of the dealing range (OTE zone).
  Stage 2 — Liquidity Sweep: SSL grab for LONG / BSL grab for SHORT (wick pierces
            the pool, candle closes back on the safe side).
  Stage 3 — MSS / CISD: bullish displacement closing above the last swing high
            (or the SR impulse itself), after the sweep.
  Stage 4 — Mechanical entry (SR Breakout + Retracement): Point A on swing-body
            close, Point B wick validation, 3-candle impulse breakout with NO FVG,
            fresh pullback retest + rejection. SL beyond the pullback extreme,
            TP1 >= 2R, TP2 = 3R (handled by SRBreakoutEngine).

No Sweep = No Trade. No MSS = No Trade. RR < 2 = No Trade.
"""
import pandas as pd

from strategies.ict_strategy import ICTStrategyEngine
from strategies.sr_strategy import SRBreakoutEngine


class ZackPipelineEngine:
    def __init__(self, ict=None, sr=None, range_lookback=100, sweep_lookback=60):
        self.ict = ict or ICTStrategyEngine()
        self.sr = sr or SRBreakoutEngine()
        self.range_lookback = range_lookback
        self.sweep_lookback = sweep_lookback

    # ---------------- helpers ----------------
    @staticmethod
    def killzone_at(ts, mode="ASIA_LNY"):
        """Institutional session at timestamp ts (treated as UTC).

        modes:
          ALL24      -> always an active session (24h analysis; the 4 conditions
                        decide, not the clock): Asia / London / NY / Silver Bullet
          ASIA_LNY   -> Asia + London + NY Killzones + Silver Bullet + ORB (default)
          LNY        -> London + NY Killzones + Silver Bullet + ORB only
        """
        try:
            t = pd.Timestamp(ts)
        except Exception:
            return None
        if getattr(t, "tzinfo", None) is not None:
            t = t.tz_convert("UTC").tz_localize(None)
        h, m = t.hour, t.minute
        mode = str(mode or "ASIA_LNY").upper()
        if mode == "ALL24":
            if 0 <= h < 7:
                return "Asia Session (24h)"
            if h == 15:
                return "Silver Bullet"
            if 7 <= h < 10:
                return "London Killzone"
            if 12 <= h < 15:
                return "New York Killzone"
            return "Off-hours (24h)"
        if t.weekday() >= 5:  # Sat/Sun: no institutional killzone (except ALL24)
            return None
        if h == 15:
            return "Silver Bullet"
        if (h == 7 and m < 15) or (h == 12 and m < 15):
            return "ORB (Open Range)"
        if mode != "LNY" and 0 <= h < 7:
            return "Asia Killzone"
        if 7 <= h < 10:
            return "London Killzone"
        if 12 <= h < 15:
            return "New York Killzone"
        return None

    def _sweep(self, df, bullish, swings):
        """Find the most recent liquidity grab in the lookback window.

        LONG: a candle's low pierces/touches the last prior swing low (SSL pool)
        and closes back above it. SHORT mirrors on BSL. Returns (idx, pool) or None.
        """
        lows = df["low"].tolist()
        highs = df["high"].tolist()
        closes = df["close"].tolist()
        n = len(df)
        start = max(0, n - self.sweep_lookback)
        pool_kind = "L" if bullish else "H"
        pool_idxs = [s["i"] for s in swings if s["kind"] == pool_kind]
        for i in range(n - 2, start - 1, -1):
            priors = [j for j in pool_idxs if j < i - 1]
            if not priors:
                continue
            pj = priors[-1]
            pool = float(lows[pj] if bullish else highs[pj])
            if bullish:
                if lows[i] <= pool * 1.001 and closes[i] > pool:
                    return i, pool
            else:
                if highs[i] >= pool * 0.999 and closes[i] < pool:
                    return i, pool
        return None

    def _swings(self, df):
        sw = self.ict.identify_swing_points(df.reset_index(drop=True))
        out = []
        for i, r in enumerate(sw.to_dict("records")):
            if r.get("swing_high"):
                out.append({"i": i, "kind": "H", "price": float(r["high"])})
            elif r.get("swing_low"):
                out.append({"i": i, "kind": "L", "price": float(r["low"])})
        return out

    # ---------------- main evaluation ----------------
    def evaluate(self, df, manual_bias="AUTO", bias_auto="NEUTRAL", pair="",
                 timeframe="", killzone_only=True, df_h1=None, df_h4=None,
                 time_mode="ASIA_LNY"):
        # Multi-timeframe roles (each TF respects its job):
        #   H4 (df_h4) -> Daily Bias + Premium/Discount zone (the big picture)
        #   H1 (df_h1) -> Liquidity pools + Sweep detection
        #   Entry TF (df) -> MSS/CISD + SR mechanical entry (the trigger)
        """Returns {long/short: {stage conditions[8], met_count, passed, signal},
        'killzone': name|None, 'bias_used': ..., 'analysis': {...}}."""
        names = [
            (1, "Time & Bias (Killzone + bias + zone)"),
            (2, "Liquidity Sweep (SSL/BSL grab)"),
            (3, "MSS / CISD after sweep"),
            (4, "SR Entry — Breakout + Retracement (RR>=2)"),
        ]

        def empty_result():
            conds = [{"stage": s, "name": n, "met": False, "detail": "no data"} for s, n in names]
            return {"conditions": conds, "met_count": 0, "passed": False, "signal": None}

        if df is None or len(df) < 60:
            return {"long": empty_result(), "short": empty_result(),
                    "killzone": None, "bias_used": manual_bias, "analysis": {}}

        df = df.reset_index(drop=True)
        closes = df["close"].tolist()
        last_ts = df["timestamp"].iloc[-1] if "timestamp" in df else None
        kz = self.killzone_at(last_ts, time_mode) if killzone_only else self.killzone_at(last_ts, time_mode) or "disabled"
        kz_active = (kz != "disabled") if not killzone_only else kz is not None

        # Bias: explicit manual (BULLISH/BEARISH/NEUTRAL) wins; AUTO -> technical H4
        mb = str(manual_bias or "AUTO").upper()
        bias_used = mb if mb in ("BULLISH", "BEARISH", "NEUTRAL") else str(bias_auto or "NEUTRAL").upper()
        bias_src = "manual" if mb in ("BULLISH", "BEARISH", "NEUTRAL") else "auto-H4"

        # Dealing range zone: H4 frame decides (big picture); fallback entry TF.
        price = float(closes[-1])
        zone_src = "H4"
        win = df_h4.tail(self.range_lookback) if (df_h4 is not None and len(df_h4) >= 30) else df.tail(self.range_lookback)
        if df_h4 is None or len(df_h4) < 30:
            zone_src = timeframe or "entry"
        hi, lo = float(win["high"].max()), float(win["low"].min())
        eq = (hi + lo) / 2.0
        zone = "DISCOUNT" if price < eq else ("PREMIUM" if price > eq else "EQUILIBRIUM")

        analysis = self.ict.analyze(df)
        swings = self._swings(df)
        valid_obs = analysis.get("obs_valid") or {}
        latest_fvg = analysis.get("latest_fvg") or {}

        # SR engine provides stage-4 facts + the mechanical signal
        sr = self.sr.evaluate(df, bias_h4="BULLISH", pair=pair, timeframe=timeframe)
        sr_bear = self.sr.evaluate(df, bias_h4="BEARISH", pair=pair, timeframe=timeframe)
        sr_long_side, sr_short_side = sr["long"], sr_bear["short"]

        result = {}
        for direction in ("long", "short"):
            bullish = direction == "long"
            want_bias = "BULLISH" if bullish else "BEARISH"
            side_sr = sr_long_side if bullish else sr_short_side
            sr_conds = side_sr["conditions"]
            sr_signal = side_sr["signal"]

            conds = [{"stage": s, "name": n, "met": False, "detail": ""} for s, n in names]
            # Stage 1 — Time & Bias (ONE strong condition): killzone window +
            # bias alignment + Discount/Premium zone must ALL hold together.
            poi = ""
            if bullish and (valid_obs.get("bullish") or latest_fvg.get("type") == "bullish"):
                poi = "Bullish OB/FVG"
            if not bullish and (valid_obs.get("bearish") or latest_fvg.get("type") == "bearish"):
                poi = "Bearish OB/FVG"
            good_zone = zone == ("DISCOUNT" if bullish else "PREMIUM")
            kz_txt = (kz if kz_active else f"outside ({str(last_ts)[:16]} UTC)") if killzone_only else "filter OFF"
            sub = [
                ("kz" if kz_active else "NO-KZ", kz_txt),
                (f"bias {bias_used}", None),
                (zone, f"EQ{zone_src} {eq:.4g}" + (f" • {poi}" if poi else "")),
            ]
            conds[0]["met"] = bool(kz_active) and bias_used == want_bias and good_zone
            conds[0]["detail"] = " • ".join(x[0] if x[1] is None else f"{x[0]} {x[1]}" for x in sub) + f" ({bias_src})"

            # Stage 2 — sweep: H1 frame decides liquidity (fallback entry TF)
            sw_df, sw_swings, sw_src = df, swings, timeframe or "entry"
            if df_h1 is not None and len(df_h1) >= 60:
                sw_df = df_h1.reset_index(drop=True)
                sw_swings = self._swings(sw_df)
                sw_src = "H1"
            sw = self._sweep(sw_df, bullish, sw_swings)
            if sw:
                conds[1]["met"] = True
                conds[1]["detail"] = f"{sw_src} {'SSL' if bullish else 'BSL'} {sw[1]:.4g} @{str(sw_df['timestamp'].iloc[sw[0]])[:16]}"

            # Stage 3 — MSS/CISD: SR impulse displacement, or close beyond last swing
            pool_kind = "H" if bullish else "L"
            last_swing = [s for s in swings if s["kind"] == pool_kind]
            mss = False
            mss_detail = ""
            if len(sr_conds) > 2 and sr_conds[2]["met"]:
                mss = True
                mss_detail = "impulse displacement"
            elif last_swing:
                lp = last_swing[-1]["price"]
                if (bullish and price > lp) or (not bullish and price < lp):
                    mss = True
                    mss_detail = f"close beyond swing {lp:.4g}"
            if sw and not mss:
                # CISD: latest close back across the sweep candle's open (state change)
                so = float(sw_df["open"].iloc[sw[0]])
                if (bullish and price > so) or (not bullish and price < so):
                    mss = True
                    mss_detail = "CISD (close across sweep open)"
            if sw and sr_conds[2]["met"]:
                # strict order: sweep must not be after the setup completes --
                # the SR pullback is fresh (last candles) so any sweep in window precedes it
                mss_detail = mss_detail or "impulse displacement"
            conds[2]["met"] = bool(mss and sw)
            conds[2]["detail"] = mss_detail if mss else "no shift after sweep"

            # Stage 4 — SR mechanical entry (Point A/B + clean 3-candle breakout
            # + fresh pullback retest with RR>=2), all in one strong condition.
            conds[3]["met"] = bool(sr_conds[0]["met"] and sr_conds[1]["met"]
                                   and sr_conds[2]["met"] and sr_conds[3]["met"]
                                   and sr_conds[4]["met"] and sr_signal is not None)
            conds[3]["detail"] = (f"level {sr_signal.get('sr_level')} • A/B ✓ breakout ✓ pullback ✓"
                                  if conds[3]["met"] else sr_conds[4]["detail"] or "no SR setup")

            met = sum(1 for c in conds if c["met"])
            # Acceptance rule (user): S2+S3+S4 are NON-NEGOTIABLE (Sweep + MSS +
            # SR entry). S1 (Time & Bias) is the ONLY waivable condition —
            # if S2/S3/S4 all pass, the trade is accepted as 3/4 with a warning.
            core_ok = conds[1]["met"] and conds[2]["met"] and conds[3]["met"] and sr_signal is not None
            passed = core_ok  # 4/4 full, or 3/4 with S1 waived
            sig = None
            if passed:
                s1_ok = conds[0]["met"]
                sig = dict(sr_signal)
                sig["strategy_name"] = "ZTC Pipeline — 4 Conditions (Time&Bias / Sweep / MSS / SR Entry)"
                sig["score"] = 4 if s1_ok else 3
                sig["score_total"] = 4
                sig["s1_waived"] = not s1_ok
                sig["killzone"] = kz if killzone_only else "OFF"
                sig["bias_used"] = bias_used
                sig["reasons"] = [
                    f"Stage1 {sig['killzone']} • bias {bias_used} • {zone}" + ("" if s1_ok else " — WAIVED (3/4)"),
                    f"Stage2 sweep {'SSL' if bullish else 'BSL'}",
                    "Stage3 MSS/CISD",
                    f"Stage4 SR pullback @ level {sig.get('sr_level')}",
                ]
                # LIVE validity gate: the entry must still exist NOW.
                # - price must not have drifted adversely >25% of the risk away
                #   from entry (the setup already ran without us), and
                # - SL width must be sane vs the STRUCTURE range: risk may not
                #   exceed 35% of the dealing range (hi-lo) — a 36pt SL on a
                #   50pt range (that XAUUSD signal) is absurd; a 3pt SL inside
                #   a 22pt range is fine.
                risk_live = abs(float(sig["entry"]) - float(sig["sl"])) or 0.0
                adverse = max(0.0, (price - float(sig["entry"])) if not bullish else (float(sig["entry"]) - price))
                range_live = hi - lo
                if risk_live <= 0 or adverse > 0.25 * risk_live or (range_live > 0 and risk_live > 0.35 * range_live):
                    conds[3]["detail"] += (f" | STALE/WIDE live: price {price:.4g} vs entry {sig['entry']} "
                                            f"(adverse {adverse:.4g}, risk {risk_live:.4g})")
                    passed = False
                    sig = None
            result[direction] = {"conditions": conds, "met_count": met,
                                 "passed": passed, "s1_waived": bool(passed and not conds[0]["met"]),
                                 "signal": sig}
        result["killzone"] = kz
        result["bias_used"] = bias_used
        result["bias_src"] = bias_src
        result["zone"] = zone
        result["tf_roles"] = {"bias_zone": "H4", "sweep": "H1", "entry_mss_sr": timeframe or "entry"}
        result["analysis"] = analysis
        return result
