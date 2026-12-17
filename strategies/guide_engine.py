"""Guide Engine — rebuilt strictly on the 'Guide Détaillé & Complet' spec
(6 confirmations, sequential state machine — the bot advances ONLY when the
current step is True):

  Step 1 — Daily Bias & ZTC frame: direction (manual BULLISH/BEARISH or AUTO H4),
           Dealing Range Premium/Discount + OTE zone (0.618–0.786).
  Step 2 — Liquidity Sweep (ERL/IRL): BSL/SSL grab (swing pools / Equal H-L /
           Asia extremes) with reintegration close.
  Step 3 — DOP: Daily Opening Price 00:00 New York pivot. Below DOP = LONG
           positional advantage; above DOP = SHORT advantage.
  Step 4 — KZ = Time (NY time): London 02–05, NY 07–10, Silver Bullet
           10–11 / 03–04 / 14–15, ORB 09:30–10:30. Outside = stand by.
  Step 5 — Reversal: MSS + BMS (break of last opposite pivot) + IFVG
           (inverted opposing FVG) and/or CISD.
  Step 6 — Displacement & S/R entry: Point A (pivot body) / Point B (wick),
           3-candle breakout WITHOUT blocking FVG, retracement + rejection,
           SL behind pullback, RR >= 2, daily circuit breaker -2%.

Multi-timeframe roles: H4 = bias + dealing-range zone, H1 = liquidity pools,
entry TF = reversal + trigger.

User rules preserved on top of the spec:
  * time_mode ALL24 / ASIA_LNY / LNY (Asia counts by default).
  * Acceptance: steps 2+5+6 are NON-NEGOTIABLE. The context group (1+3+4) is
    the only waivable part -> trade accepted flagged "context waived" (3/6 group).
No Sweep = No Trade. No MSS = No Trade.
"""
import pandas as pd

from strategies.ict_strategy import ICTStrategyEngine
from strategies.sr_strategy import SRBreakoutEngine

NY_TZ = "America/New_York"


class GuideEngine:
    def __init__(self, ict=None, sr=None, range_lookback=100, sweep_lookback=60):
        self.ict = ict or ICTStrategyEngine()
        self.sr = sr or SRBreakoutEngine()
        self.range_lookback = range_lookback
        self.sweep_lookback = sweep_lookback

    # ---------------- time helpers (NY-time killzones per spec) ----------------
    @staticmethod
    def _to_ny(ts):
        try:
            t = pd.Timestamp(ts)
        except Exception:
            return None
        if getattr(t, "tzinfo", None) is None:
            t = t.tz_localize("UTC")
        return t.tz_convert(NY_TZ)

    @classmethod
    def killzone_at(cls, ts, mode="ASIA_LNY"):
        """Active institutional window (spec Step 4, New York time).
        mode ASIA_LNY also counts the Asia session (UTC 00–07). ALL24 = always."""
        tny = cls._to_ny(ts)
        if tny is None:
            return None
        h, m = tny.hour, tny.minute
        hh = h + m / 60.0
        mode = str(mode or "ASIA_LNY").upper()
        if 2 <= hh < 5:
            kz = "London KZ (02-05 NY)"
        elif 7 <= hh < 10:
            kz = "New York KZ (07-10 NY)"
        elif (10 <= hh < 11) or (3 <= hh < 4) or (14 <= hh < 15):
            kz = "Silver Bullet"
        elif 9.5 <= hh < 10.5:
            kz = "ORB (09:30-10:30 NY)"
        else:
            kz = None
        if mode == "ALL24":
            if kz:
                return kz
            tu = tny.tz_convert("UTC")
            return "Asia Session (24h)" if 0 <= tu.hour < 7 else "Off-hours (24h)"
        if kz:
            return kz
        if mode != "LNY":
            tu = tny.tz_convert("UTC")
            if 0 <= tu.hour < 7 and tny.weekday() < 5:
                return "Asia Killzone"
        return None

    @staticmethod
    def dop_of(df):
        """Daily Opening Price: open of the first candle of the current NY day."""
        if df is None or "timestamp" not in df or not len(df):
            return None
        try:
            ts = pd.to_datetime(df["timestamp"])
            if ts.dt.tz is None:
                ts = ts.dt.tz_localize("UTC")
            ny = ts.dt.tz_convert(NY_TZ)
            today = ny.iloc[-1].date()
            day_mask = ny.dt.date == today
            if not day_mask.any():
                return None
            return float(df.loc[day_mask, "open"].iloc[0])
        except Exception:
            return None

    # ---------------- structure helpers ----------------
    def _swings(self, df):
        sw = self.ict.identify_swing_points(df.reset_index(drop=True))
        out = []
        for i, r in enumerate(sw.to_dict("records")):
            if r.get("swing_high"):
                out.append({"i": i, "kind": "H", "price": float(r["high"])})
            elif r.get("swing_low"):
                out.append({"i": i, "kind": "L", "price": float(r["low"])})
        return out

    def _sweep(self, df, bullish, swings):
        """ERL/IRL grab: wick pierces the pool (last prior swing / equal levels),
        candle closes back inside (reintegration)."""
        lows, highs, closes = df["low"].tolist(), df["high"].tolist(), df["close"].tolist()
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

    def _ifvg(self, df, bullish, lookback=40):
        """IFVG: an opposing FVG that got inverted (price closed through it in
        the breakout direction). Bullish trade needs a bearish FVG inverted up."""
        fvgs = self.ict.detect_fvg(df)
        closes = df["close"].tolist()
        for fv in reversed(fvgs):
            if fv["index"] < len(df) - lookback:
                break
            if bullish and fv["type"] == "bearish":
                if any(c > fv["top"] for c in closes[fv["index"] + 1:]):
                    return fv
            if not bullish and fv["type"] == "bullish":
                if any(c < fv["bottom"] for c in closes[fv["index"] + 1:]):
                    return fv
        return None

    # ---------------- main evaluation (6 steps) ----------------
    def evaluate(self, df, manual_bias="AUTO", bias_auto="NEUTRAL", pair="",
                 timeframe="", killzone_only=True, df_h1=None, df_h4=None,
                 time_mode="ASIA_LNY"):
        names = [
            (1, "Daily Bias + Discount/Premium & OTE"),
            (2, "Liquidity Sweep (ERL/IRL grab)"),
            (3, "DOP side (00:00 NY pivot)"),
            (4, "Killzone active (NY time)"),
            (5, "Reversal: MSS + BMS + IFVG/CISD"),
            (6, "Displacement + SR Entry (RR>=2)"),
        ]

        def empty_result():
            conds = [{"stage": s, "name": n, "met": False, "detail": "no data"} for s, n in names]
            return {"conditions": conds, "met_count": 0, "passed": False,
                    "context_waived": False, "signal": None}

        if df is None or len(df) < 60:
            return {"long": empty_result(), "short": empty_result(),
                    "killzone": None, "dop": None, "bias_used": manual_bias, "analysis": {}}

        df = df.reset_index(drop=True)
        price = float(df["close"].iloc[-1])
        last_ts = df["timestamp"].iloc[-1] if "timestamp" in df else None

        # Step 4 facts (killzone, NY time)
        kz = self.killzone_at(last_ts, time_mode) if killzone_only else self.killzone_at(last_ts, time_mode) or "disabled"
        kz_active = (kz != "disabled") if not killzone_only else kz is not None

        # Step 1 facts: bias (manual wins, AUTO = H4 technical) + H4 dealing range
        mb = str(manual_bias or "AUTO").upper()
        bias_used = mb if mb in ("BULLISH", "BEARISH", "NEUTRAL") else str(bias_auto or "NEUTRAL").upper()
        bias_src = "manual" if mb in ("BULLISH", "BEARISH", "NEUTRAL") else "auto-H4"
        win = df_h4.tail(self.range_lookback) if (df_h4 is not None and len(df_h4) >= 30) else df.tail(self.range_lookback)
        zone_src = "H4" if (df_h4 is not None and len(df_h4) >= 30) else (timeframe or "entry")
        hi, lo = float(win["high"].max()), float(win["low"].min())
        rng = hi - lo
        eq = lo + 0.5 * rng
        ote_lo, ote_hi = lo + 0.618 * rng, lo + 0.786 * rng  # from low side (discount depth)
        zone = "DISCOUNT" if price < eq else ("PREMIUM" if price > eq else "EQUILIBRIUM")
        in_ote = ote_lo <= price <= ote_hi if price < eq else (lo + (1 - 0.786) * rng <= price <= lo + (1 - 0.618) * rng)

        # Step 3 facts: DOP
        dop = self.dop_of(df)
        analysis = self.ict.analyze(df)
        swings = self._swings(df)
        valid_obs = analysis.get("obs_valid") or {}
        latest_fvg = analysis.get("latest_fvg") or {}

        # Step 6 facts via SR engine (its freshness gate keeps entries live)
        sr_long = self.sr.evaluate(df, bias_h4="BULLISH", pair=pair, timeframe=timeframe)["long"]
        sr_short = self.sr.evaluate(df, bias_h4="BEARISH", pair=pair, timeframe=timeframe)["short"]

        result = {}
        for direction in ("long", "short"):
            bullish = direction == "long"
            want_bias = "BULLISH" if bullish else "BEARISH"
            side_sr = sr_long if bullish else sr_short
            sr_conds, sr_signal = side_sr["conditions"], side_sr["signal"]
            conds = [{"stage": s, "name": n, "met": False, "detail": ""} for s, n in names]

            # Step 1 — bias + zone (OTE noted)
            good_zone = zone == ("DISCOUNT" if bullish else "PREMIUM")
            poi = ""
            if bullish and (valid_obs.get("bullish") or latest_fvg.get("type") == "bullish"):
                poi = "Bullish OB/FVG"
            if not bullish and (valid_obs.get("bearish") or latest_fvg.get("type") == "bearish"):
                poi = "Bearish OB/FVG"
            conds[0]["met"] = bias_used == want_bias and good_zone
            conds[0]["detail"] = (f"bias {bias_used} ({bias_src}) • {zone} EQ{zone_src} {eq:.4g}"
                                  + (" • OTE ✓" if in_ote else " • OTE zone deep")
                                  + (f" • {poi}" if poi else ""))

            # Step 2 — sweep on H1 pools (fallback entry TF)
            sw_df, sw_swings, sw_src = df, swings, timeframe or "entry"
            if df_h1 is not None and len(df_h1) >= 60:
                sw_df = df_h1.reset_index(drop=True)
                sw_swings = self._swings(sw_df)
                sw_src = "H1"
            sw = self._sweep(sw_df, bullish, sw_swings)
            if sw:
                conds[1]["met"] = True
                conds[1]["detail"] = f"{sw_src} {'SSL/ERL' if bullish else 'BSL/ERL'} {sw[1]:.4g} @{str(sw_df['timestamp'].iloc[sw[0]])[:16]}"

            # Step 3 — DOP side
            if dop is not None:
                dop_ok = price < dop if bullish else price > dop
                conds[2]["met"] = bool(dop_ok)
                conds[2]["detail"] = f"DOP {dop:.4g} • price {'below→LONG+' if bullish else 'above→SHORT+'}"
            else:
                conds[2]["detail"] = "DOP n/a"

            # Step 4 — killzone (NY time)
            conds[3]["met"] = bool(kz_active)
            conds[3]["detail"] = (kz if kz_active else f"{str(last_ts)[:16]} outside KZ") if killzone_only else "time filter OFF"

            # Step 5 — reversal: MSS/BMS displacement after sweep + IFVG and/or CISD
            pool_kind = "H" if bullish else "L"
            last_swing = [s for s in swings if s["kind"] == pool_kind]
            mss = False
            mss_detail = ""
            if len(sr_conds) > 2 and sr_conds[2]["met"]:
                mss, mss_detail = True, "MSS/BMS impulse displacement"
            elif last_swing:
                lp = last_swing[-1]["price"]
                if (bullish and price > lp) or (not bullish and price < lp):
                    mss, mss_detail = True, f"MSS close beyond swing {lp:.4g}"
            ifvg = self._ifvg(df, bullish)
            cisd = False
            if sw:
                so = float(sw_df["open"].iloc[sw[0]])
                if (bullish and price > so) or (not bullish and price < so):
                    cisd = True
            if ifvg is not None:
                mss_detail += " + IFVG inverted"
            elif cisd:
                mss_detail += " + CISD"
            conds[4]["met"] = bool(mss and sw and (ifvg is not None or cisd or sr_conds[2]["met"]))
            conds[4]["detail"] = mss_detail if mss else "no reversal after sweep"

            # Step 6 — SR mechanical entry (Point A/B, clean breakout, fresh pullback)
            conds[5]["met"] = bool(sr_conds[0]["met"] and sr_conds[1]["met"]
                                   and sr_conds[2]["met"] and sr_conds[3]["met"]
                                   and sr_conds[4]["met"] and sr_signal is not None)
            conds[5]["detail"] = (f"level {sr_signal.get('sr_level')} • A/B ✓ breakout ✓ pullback ✓"
                                  if conds[5]["met"] else sr_conds[4]["detail"] or "no SR setup")

            met = sum(1 for c in conds if c["met"])
            # Acceptance (user rule on spec): steps 2+5+6 mandatory; context
            # group (1+3+4) is the only waivable part.
            core_ok = conds[1]["met"] and conds[4]["met"] and conds[5]["met"] and sr_signal is not None
            passed = core_ok
            sig = None
            if passed:
                context_ok = conds[0]["met"] and conds[2]["met"] and conds[3]["met"]
                sig = dict(sr_signal)
                sig["strategy_name"] = "Guide 6 Confirmations — ZTC + DOP + KZ + SR (Step 6 entry)"
                sig["score"] = met
                sig["score_total"] = 6
                sig["context_waived"] = not context_ok
                sig["s1_waived"] = not context_ok  # legacy alias for Telegram/UI
                sig["killzone"] = kz if killzone_only else "OFF"
                sig["bias_used"] = bias_used
                sig["reasons"] = [
                    f"Step1 bias {bias_used} • {zone}" + ("" if conds[0]["met"] else " — waived"),
                    f"Step2 sweep {'SSL' if bullish else 'BSL'}",
                    f"Step3 DOP {dop:.4g}" if dop is not None else "Step3 DOP n/a",
                    f"Step4 {sig['killzone']}",
                    "Step5 MSS/BMS + IFVG/CISD",
                    f"Step6 SR pullback @ level {sig.get('sr_level')}",
                ]
                # LIVE validity gate (same as before): entry must still exist now,
                # SL sane vs structure range.
                risk_live = abs(float(sig["entry"]) - float(sig["sl"])) or 0.0
                adverse = max(0.0, (price - float(sig["entry"])) if not bullish else (float(sig["entry"]) - price))
                if risk_live <= 0 or adverse > 0.25 * risk_live or (rng > 0 and risk_live > 0.35 * rng):
                    conds[5]["detail"] += (f" | STALE/WIDE live: price {price:.4g} vs entry {sig['entry']} "
                                            f"(adverse {adverse:.4g}, risk {risk_live:.4g})")
                    passed = False
                    sig = None
            result[direction] = {"conditions": conds, "met_count": met, "passed": passed,
                                 "context_waived": bool(passed and sig and sig.get("context_waived")),
                                 "s1_waived": bool(passed and sig and sig.get("context_waived")),
                                 "signal": sig}
        result["killzone"] = kz
        result["dop"] = dop
        result["bias_used"] = bias_used
        result["bias_src"] = bias_src
        result["zone"] = zone
        result["in_ote"] = in_ote
        result["tf_roles"] = {"bias_zone": "H4", "sweep": "H1", "entry_mss_sr": timeframe or "entry"}
        result["analysis"] = analysis
        return result

    # ---------------- 4-month backtest (spec page 5) ----------------
    def backtest(self, df, pair="", timeframe="", bias_mode="AUTO", manual_bias="AUTO",
                 time_mode="ASIA_LNY", risk_r=2.0, max_hold_bars=48):
        """Sequential replay of the 6-step logic. bias_mode: AUTO (H4 technical per
        slice) | BULLISH | BEARISH. Outcome at TP (risk_r R) vs SL (-1R), first hit
        wins; NY-day cumulative < -2R stops the day (circuit breaker). max_hold_bars
        = time-based exit: if neither TP nor SL is hit within N bars after entry,
        close at the close price (avoids stale open trades blocking capital)."""
        if df is None or len(df) < 200:
            return {"trades": [], "win_rate": 0.0, "net_r": 0.0, "total": 0}
        df = df.reset_index(drop=True)
        trades = []
        day_r = {}
        i = 120
        while i < len(df) - 5:
            sl = df.iloc[max(0, i - 120): i + 1]
            step = 1
            try:
                tf_min = {"1m": 1, "5m": 5, "15m": 15, "1h": 60, "4h": 240, "1d": 1440}.get(str(timeframe), 15)
            except Exception:
                tf_min = 15
            if bias_mode in ("BULLISH", "BEARISH"):
                b_auto = bias_mode
            else:
                b_auto = self.ict.analyze(sl)["bias"]
            res = self.evaluate(sl, manual_bias=manual_bias, bias_auto=b_auto,
                                pair=pair, timeframe=timeframe, killzone_only=True,
                                time_mode=time_mode)
            day_key = str(sl["timestamp"].iloc[-1])[:10]
            if day_r.get(day_key, 0.0) <= -2.0:
                i += step
                continue
            hit = None
            for side_name in ("long", "short"):
                s = res[side_name]
                if s["passed"] and s["signal"]:
                    hit = s["signal"]
                    break
            if not hit:
                i += step
                continue
            entry, stop = float(hit["entry"]), float(hit["sl"])
            risk = abs(entry - stop) or 1e-9
            tp = entry + risk_r * risk if hit["direction"] == "LONG" else entry - risk_r * risk
            outcome, pnl, exit_i = None, 0.0, i
            for j in range(i + 1, min(len(df), i + 200)):
                h, l = float(df["high"].iloc[j]), float(df["low"].iloc[j])
                if hit["direction"] == "LONG":
                    if l <= stop:
                        outcome, pnl, exit_i = "LOSS", -1.0, j
                        break
                    if h >= tp:
                        outcome, pnl, exit_i = "WIN", risk_r, j
                        break
                else:
                    if h >= stop:
                        outcome, pnl, exit_i = "LOSS", -1.0, j
                        break
                    if l <= tp:
                        outcome, pnl, exit_i = "WIN", risk_r, j
                        break
            if outcome is None:
                # Time-based exit: close at the close of the max_hold_bars bar
                exit_i = min(i + max_hold_bars, len(df) - 1)
                close_px = float(df["close"].iloc[exit_i])
                sgn = 1 if hit["direction"] == "LONG" else -1
                pnl = round((close_px - entry) * sgn / risk, 3)
                outcome = "TIME"
                i = exit_i
            day_r[day_key] = day_r.get(day_key, 0.0) + pnl
            trades.append({"entry_time": str(df["timestamp"].iloc[i]), "side": hit["direction"],
                           "entry": entry, "sl": stop, "tp": round(tp, 5),
                           "outcome": outcome, "pnl_r": pnl, "score": hit.get("score"),
                           "context_waived": bool(hit.get("context_waived"))})
            i = exit_i + 1
        wins = sum(1 for t in trades if t["outcome"] == "WIN")
        gross_w = sum(t["pnl_r"] for t in trades if t["pnl_r"] > 0)
        gross_l = abs(sum(t["pnl_r"] for t in trades if t["pnl_r"] < 0))
        # equity curve in R -> max drawdown (peak-to-trough)
        eq, peak, max_dd = 0.0, 0.0, 0.0
        for t in trades:
            eq += t["pnl_r"]
            peak = max(peak, eq)
            max_dd = max(max_dd, peak - eq)
        net = sum(t["pnl_r"] for t in trades)
        return {"trades": trades, "total": len(trades),
                "win_rate": round(100.0 * wins / len(trades), 1) if trades else 0.0,
                "profit_factor": round(gross_w / gross_l, 2) if gross_l > 0 else None,
                "max_drawdown_r": round(max_dd, 2),
                "expectancy_r": round(net / len(trades), 3) if trades else 0.0,
                "net_r": round(net, 2),
                "daily_cut_r": -2.0}
