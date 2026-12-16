import os
import sys
import threading
import time
import asyncio
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pydantic import BaseModel
from typing import List, Optional

from database import get_db, init_db
from data_feed import DataFeed, SYMBOLS, normalize_symbol
from strategies.ict_strategy import ICTStrategyEngine
from strategies.sr_strategy import SRBreakoutEngine
from strategies.guide_engine import GuideEngine
from backtester import Backtester
from telegram_notifier import TelegramNotifier

try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))
except Exception:
    pass

app = FastAPI(title="Multiwave Trading Sentinel Pro", version="3.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

init_db()
FEED = DataFeed()
ENGINE = ICTStrategyEngine()
SR_ENGINE = SRBreakoutEngine()
# Rebuilt on the 'Guide Détaillé & Complet' spec: 6 sequential confirmations
# (Bias/OTE -> Sweep -> DOP -> KZ NY-time -> MSS/BMS/IFVG -> SR entry).
PIPELINE = GuideEngine(ict=ENGINE, sr=SR_ENGINE)
scanner_active = False
scanner_thread = None
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

DEFAULT_WATCHLIST = "XAUUSD,BTC/USDT,ETH/USDT,SOL/USDT,EURUSD,GBPUSD,USDJPY,NAS100,US30,WTI"


class BotControl(BaseModel):
    action: str


class BacktestRequest(BaseModel):
    pair: str
    timeframe: str = "1h"
    initial_balance: float = 10000.0
    risk_pct: float = 1.0
    limit: int = 500


def _settings():
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT key, value FROM settings")
    s = {r["key"]: r["value"] for r in cur.fetchall()}
    conn.close()
    return s


def _manual_bias(s=None):
    """Daily bias entered BY THE TRADER (BULLISH/BEARISH/NEUTRAL) or AUTO.

    Priority: dashboard setting > env MANUAL_BIAS > AUTO (technical H4 bias).
    NEUTRAL blocks every trade (strict blueprint rule)."""
    s = s if s is not None else _settings()
    v = str(s.get("manual_bias") or os.getenv("MANUAL_BIAS") or "AUTO").upper().strip()
    return v if v in ("BULLISH", "BEARISH", "NEUTRAL", "AUTO") else "AUTO"


def _time_mode(s=None):
    """Session mode: ALL24 (24h analysis, conditions decide) | ASIA_LNY (default,
    Asia+London+NY) | LNY (strict London/NY only). Legacy killzone_only=0 -> ALL24."""
    s = s if s is not None else _settings()
    v = str(s.get("time_mode") or os.getenv("SMC_TIME_MODE") or "").upper().strip()
    if v in ("ALL24", "ASIA_LNY", "LNY"):
        return v
    if not _killzone_only(s):
        return "ALL24"
    return "ASIA_LNY"


def _killzone_only(s=None):
    """Killzone filter ON by default; OFF only if explicitly disabled
    (setting killzone_only=0 or env SMC_KILLZONE_ONLY=0)."""
    s = s if s is not None else _settings()
    v = str(s.get("killzone_only") if s.get("killzone_only") is not None
            else os.getenv("SMC_KILLZONE_ONLY", "1")).strip().lower()
    return v not in ("0", "false", "off", "no")


def _fmt_ts(ts):
    try:
        return pd.Timestamp(ts).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return str(ts)


import pandas as pd


# ---------------- Scanner ----------------
def _track_outcomes():
    """Update ACTIVE signals against latest close."""
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM signals WHERE status='ACTIVE'")
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    for s in rows:
        df = FEED.fetch_ohlcv(s["pair"], s["timeframe"] or "1h", 5)
        if df is None or df.empty:
            continue
        last = float(df["close"].iloc[-1])
        low, high = float(df["low"].iloc[-1]), float(df["high"].iloc[-1])
        new_status = None
        if s["direction"] == "LONG":
            if low <= s["sl"]:
                new_status = "SL_HIT"
            elif high >= s["tp2"]:
                new_status = "TP2_HIT"
            elif high >= s["tp1"]:
                new_status = "TP1_HIT"
        else:
            if high >= s["sl"]:
                new_status = "SL_HIT"
            elif low <= s["tp2"]:
                new_status = "TP2_HIT"
            elif low <= s["tp1"]:
                new_status = "TP1_HIT"
        if new_status:
            conn = get_db()
            cur = conn.cursor()
            cur.execute("UPDATE signals SET status=?, outcome=?, timestamp=timestamp WHERE id=?",
                        (new_status, new_status, s["id"]))
            conn.commit()
            conn.close()


scan_state = {"last_scan_at": None, "rounds": 0, "pairs_scanned": 0, "signals_sent": 0, "last_error": None}
_sent_signal_keys = set()


def _confluence_score(analysis_tf, bias_h4, bias_h1, direction):
    """Trusted-trade filter: only high-confluence setups reach Telegram."""
    score, reasons = 0, []
    want = "BULLISH" if direction == "LONG" else "BEARISH"
    if bias_h4 == want:
        score += 2; reasons.append("H4 bias aligned")
    if bias_h1 == want:
        score += 1; reasons.append("H1 bias aligned")
    zone = (analysis_tf or {}).get("zone")
    if (direction == "LONG" and zone == "DISCOUNT") or (direction == "SHORT" and zone == "PREMIUM"):
        score += 1; reasons.append(f"price in {zone}")
    if (analysis_tf or {}).get("latest_fvg"):
        score += 1; reasons.append("fresh FVG nearby")
    if (analysis_tf or {}).get("latest_ob"):
        score += 1; reasons.append("Order Block nearby")
    return score, reasons


ONESHOT = os.getenv("SMC_ONESHOT", "") == "1"
STATE_FILE = os.getenv("SMC_STATE_FILE", "")


def _state_load():
    """Sent-signal keys persisted across runs (GitHub Actions / cron mode)."""
    if not STATE_FILE:
        return set()
    try:
        import json as _j
        with open(STATE_FILE) as f:
            data = _j.load(f)
        now = time.time()
        return {k for k, ts in data.items() if now - float(ts) < 2 * 86400}
    except Exception:
        return set()


def _state_save(keys):
    if not STATE_FILE:
        return
    try:
        import json as _j
        d = os.path.dirname(STATE_FILE)
        if d:
            os.makedirs(d, exist_ok=True)
        with open(STATE_FILE, "w") as f:
            _j.dump({k: time.time() for k in keys}, f)
    except Exception as e:
        print("[Scanner] state save failed:", e)


def scan_loop():
    global scanner_active
    notifier = TelegramNotifier()
    sent_keys = _state_load() if ONESHOT else set()
    print("[Scanner] Started — 24/7 mode" + (" (ONE-SHOT)" if ONESHOT else ""))
    try:
        if notifier.is_configured() and not ONESHOT:
            notifier.send_message("🟢 *SMCTERMINAL Scanner ON* — 24/7 scan started. ZTC Pipeline (4 conditions): Time&Bias, Sweep, MSS/CISD, SR Entry — only 4/4 trades will be sent here. No Sweep = No Trade.")
    except Exception:
        pass
    while scanner_active:
        try:
            s = _settings()
            watchlist = [p.strip() for p in s.get("watchlist", DEFAULT_WATCHLIST).split(",") if p.strip()]
            timeframe = s.get("timeframe", "15m") if s.get("timeframe", "15m") in ("15m", "1h", "4h", "1d", "5m", "1m") else "15m"
            risk_pct = float(s.get("risk_pct", 1.0) or 1.0)
            balance = float(s.get("balance", 10000.0) or 10000.0)
            max_daily = float(s.get("max_daily_loss_pct", 3.0) or 3.0)

            # max daily loss guard: today's SL hits * risk
            conn = get_db()
            cur = conn.cursor()
            today = datetime.now().strftime("%Y-%m-%d")
            cur.execute("SELECT COUNT(*) c FROM signals WHERE status='SL_HIT' AND date(timestamp)=?", (today,))
            sl_today = cur.fetchone()["c"] or 0
            conn.close()
            if sl_today * risk_pct >= max_daily:
                print(f"[Scanner] Max daily loss reached ({sl_today * risk_pct}%). Pausing.")
                time.sleep(60)
                continue

            _track_outcomes()

            for pair_raw in watchlist:
                if not scanner_active:
                    break
                pair = normalize_symbol(pair_raw)
                df = FEED.fetch_ohlcv(pair, timeframe, 200)
                if df is None or len(df) < 30:
                    continue

                scan_state["pairs_scanned"] += 1

                # Freshness Check: stale feed (outage) -> skip pair this round
                if not DataFeed.data_is_fresh(df, timeframe):
                    print(f"[Scanner] {pair} SKIPPED — stale data (freshness gate)")
                    continue

                # Closed candles only (drop the still-forming last candle — no repaint)
                df_closed = df.iloc[:-1] if len(df) > 31 else df

                # Multi-timeframe bias (H4 + H1)
                def _bias(tf_):
                    d_ = FEED.fetch_ohlcv(pair, tf_, 200)
                    if d_ is None or (hasattr(d_, "empty") and d_.empty):
                        return "NEUTRAL"
                    return ENGINE.analyze(d_)["bias"]
                bias_h4 = _bias("4h")
                bias_h1 = _bias("1h")

                # GUIDE 6 CONFIRMATIONS (spec): (1) Bias + OTE zone -> (2) Liquidity
                # Sweep ERL/IRL -> (3) DOP side (00:00 NY) -> (4) Killzone (NY time)
                # -> (5) MSS+BMS+IFVG/CISD -> (6) SR Breakout+Retracement (RR>=2).
                # Steps 2+5+6 are mandatory; context group (1+3+4) waivable (flagged).
                manual_bias = _manual_bias(s)
                kz_only = _killzone_only(s)
                # Multi-TF roles: H4 = bias/zone, H1 = liquidity sweep,
                # entry TF = MSS + SR trigger (frames are 8s-cached in the feed).
                pipe = PIPELINE.evaluate(df_closed, manual_bias=manual_bias, bias_auto=bias_h4,
                                         pair=pair, timeframe=timeframe, killzone_only=kz_only,
                                         df_h1=FEED.fetch_ohlcv(pair, "1h", 200),
                                         df_h4=FEED.fetch_ohlcv(pair, "4h", 200),
                                         time_mode=_time_mode(s))
                signal = None
                score, reasons = 0, []
                for sname in ("long", "short"):
                    sside = pipe[sname]
                    if sside["passed"] and sside["signal"]:
                        signal = sside["signal"]
                        score = sside["met_count"]
                        reasons = [f"S{c['stage']}: {c['name']}" for c in sside["conditions"] if c["met"]]
                        print(f"[Scanner] {pair} GUIDE SETUP level={signal.get('sr_level')} "
                              f"kz={pipe.get('killzone')} bias={pipe.get('bias_used')} dop={pipe.get('dop')}")
                        break
                if not signal:
                    # diagnostic: log best side when close (helps tuning, silent otherwise)
                    best = max(pipe["long"]["met_count"], pipe["short"]["met_count"])
                    if best >= 4:
                        side = pipe["long"] if pipe["long"]["met_count"] >= pipe["short"]["met_count"] else pipe["short"]
                        missing = [c["name"] for c in side["conditions"] if not c["met"]]
                        print(f"[Scanner] {pair} GUIDE NOT SENT ({best}/6) — missing: {', '.join(missing)}")
                    time.sleep(1)
                    continue
                signal["score"] = score
                signal["reasons"] = reasons

                # One signal per candle: dedup on (pair, direction, candle timestamp)
                key = (pair, signal["direction"], str(signal["timestamp"])[:16])
                if key in _sent_signal_keys:
                    continue
                if ONESHOT and "|".join(map(str, key)) in sent_keys:
                    continue

                # cooldown / duplicate guard (60 min)
                conn = get_db()
                cur = conn.cursor()
                cur.execute(
                    "SELECT id FROM signals WHERE pair=? AND direction=? AND timestamp >= datetime('now','-60 minutes')",
                    (pair, signal["direction"]))
                dup = cur.fetchone()
                if not dup:
                    risk_amt = balance * risk_pct / 100.0
                    unit_risk = abs(signal["entry"] - signal["sl"]) or 1e-9
                    pos_size = round(risk_amt / unit_risk, 6)
                    signal["pair"] = pair
                    signal["position_size"] = pos_size
                    cur.execute(
                        """INSERT INTO signals (timestamp, pair, direction, entry, sl, tp1, tp2, risk_reward, timeframe, strategy_name, position_size, status, outcome)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,'ACTIVE','PENDING')""",
                        (signal["timestamp"], pair, signal["direction"], signal["entry"], signal["sl"],
                         signal["tp1"], signal["tp2"], signal["risk_reward"], signal.get("timeframe", timeframe),
                         signal.get("strategy_name", f"Guide 6 Confirmations (Score {score}/6)"), pos_size))
                    conn.commit()
                    _sent_signal_keys.add(key)
                    if ONESHOT:
                        sent_keys.add("|".join(map(str, key)))
                        _state_save(sent_keys)
                    scan_state["signals_sent"] += 1
                    print(f"[Scanner] TRUSTED {pair} {signal['direction']} score={score}/6 @ {signal['entry']} ({', '.join(reasons)})")
                    try:
                        notifier.send_signal(signal)
                    except Exception as e:
                        print("Telegram error:", e)
                conn.close()
                time.sleep(1)
        except Exception as e:
            print("[Scanner Error]", e)
            scan_state["last_error"] = str(e)[:200]
        scan_state["last_scan_at"] = datetime.now().isoformat()
        scan_state["rounds"] += 1
        if ONESHOT:
            scanner_active = False
            break
        for _ in range(20):
            if not scanner_active:
                break
            time.sleep(1)
    print("[Scanner] Stopped")


# ---------------- WebSocket ----------------
class ConnectionManager:
    def __init__(self):
        self.active = []

    async def connect(self, ws, pair="BTC/USDT", tf="1h"):
        await ws.accept()
        self.active.append(ws)

    def disconnect(self, ws):
        if ws in self.active:
            self.active.remove(ws)


manager = ConnectionManager()


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await manager.connect(ws)
    pair, tf = "XAUUSD", "15m"
    try:
        while True:
            try:
                msg = await asyncio.wait_for(ws.receive_text(), timeout=0.1)
                try:
                    import json
                    data = json.loads(msg)
                    pair = normalize_symbol(data.get("pair", pair))
                    tf = data.get("timeframe", tf)
                except Exception:
                    pass
            except asyncio.TimeoutError:
                pass
            tick = await asyncio.to_thread(FEED.tick, pair)
            fresh = None
            price = None
            if tick:
                from mt5_feed import MT5Feed as _M5
                fresh = _M5.is_fresh(tick)
                price = (tick["bid"] + tick["ask"]) / 2 if tick.get("bid") else None
            if price is None:
                df = await asyncio.to_thread(FEED.fetch_ohlcv, pair, tf, 5)
                price = float(df["close"].iloc[-1]) if df is not None and not df.empty else None
            await ws.send_json({"type": "ticker", "pair": pair, "timeframe": tf, "price": price,
                                "tick": tick, "fresh": fresh,
                                "source": "MT5" if tick else "web",
                                "timestamp": datetime.now().strftime("%H:%M:%S")})
            await asyncio.sleep(1)
    except WebSocketDisconnect:
        manager.disconnect(ws)
    except Exception:
        manager.disconnect(ws)


# ---------------- API ----------------
@app.get("/api/status")
def get_status():
    s = _settings()
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) c FROM signals")
    total = cur.fetchone()["c"] or 0
    cur.execute("SELECT COUNT(*) c FROM signals WHERE status='ACTIVE'")
    active = cur.fetchone()["c"] or 0
    cur.execute("SELECT COUNT(*) c FROM signals WHERE status LIKE 'TP%'")
    wins = cur.fetchone()["c"] or 0
    cur.execute("SELECT COUNT(*) c FROM signals WHERE status='SL_HIT'")
    losses = cur.fetchone()["c"] or 0
    conn.close()
    return {
        "status": "running" if scanner_active else "stopped",
        "mode": "24/7" if scanner_active else "stopped",
        "watchlist": s.get("watchlist", DEFAULT_WATCHLIST),
        "timeframe": s.get("timeframe", "1h"),
        "risk_pct": float(s.get("risk_pct", 1.0) or 1.0),
        "balance": float(s.get("balance", 10000.0) or 10000.0),
        "max_daily_loss_pct": float(s.get("max_daily_loss_pct", 3.0) or 3.0),
        "data_source": FEED.mt5_status(),
        "manual_bias": _manual_bias(s),
        "killzone_only": _killzone_only(s),
        "time_mode": _time_mode(s),
        "scanner": {**scan_state, "total_signals": total, "active_signals": active,
                    "tp_hits": wins, "sl_hits": losses,
                    "win_rate": round(100 * wins / (wins + losses), 1) if (wins + losses) else 0.0},
    }


@app.get("/api/best-signals")
def get_best_signals(limit: int = 10):
    """Latest ACTIVE trusted signals — the 'Best Entry Points' feed."""
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM signals ORDER BY id DESC LIMIT ?", (limit,))
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return rows


@app.get("/api/symbols")
def get_symbols():
    return FEED.list_symbols()


@app.post("/api/bot/control")
def bot_control(control: BotControl):
    global scanner_active, scanner_thread
    if control.action == "start":
        if not scanner_active:
            scanner_active = True
            scanner_thread = threading.Thread(target=scan_loop, daemon=True)
            scanner_thread.start()
        return {"success": True, "message": "Scanner started"}
    elif control.action == "stop":
        scanner_active = False
        return {"success": True, "message": "Scanner stopped"}
    raise HTTPException(status_code=400, detail="Invalid action")


@app.get("/api/signals")
def get_signals(limit: int = 50):
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM signals ORDER BY id DESC LIMIT ?", (limit,))
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return rows


@app.get("/api/ohlcv")
async def get_ohlcv(pair: str = "XAUUSD", timeframe: str = "1h", limit: int = 200):
    canonical = normalize_symbol(pair)
    df = await asyncio.to_thread(FEED.fetch_ohlcv, canonical, timeframe, limit)
    if df is None or df.empty:
        return {"pair": canonical, "timeframe": timeframe, "candles": [], "error": "No data (market closed / source busy). Try again in a few seconds."}
    candles = []
    for _, r in df.tail(limit).iterrows():
        candles.append({
            "t": str(r["timestamp"]), "o": float(r["open"]), "h": float(r["high"]),
            "l": float(r["low"]), "c": float(r["close"]), "v": float(r["volume"]) if "volume" in r else 0,
        })
    return {"pair": canonical, "timeframe": timeframe, "candles": candles}


@app.get("/api/tickers")
async def get_tickers(pairs: str = ""):
    s = _settings()
    raw = pairs.split(",") if pairs else s.get("watchlist", DEFAULT_WATCHLIST).split(",")
    target = [normalize_symbol(p) for p in raw if p.strip()][:14]

    async def one(p):
        df = await asyncio.to_thread(FEED.fetch_ohlcv, p, "1m", 60)
        if df is None or df.empty or len(df) < 2:
            df = await asyncio.to_thread(FEED.fetch_ohlcv, p, "1h", 60)
        if df is None or df.empty:
            return {"pair": p, "price": None, "change_pct": None}
        price = float(df["close"].iloc[-1])
        prev = float(df["close"].iloc[0]) if len(df) > 1 else price
        chg = ((price - prev) / prev * 100) if prev else 0.0
        return {"pair": p, "price": price, "change_pct": round(chg, 2),
                "high": float(df["high"].max()), "low": float(df["low"].min())}

    return await asyncio.gather(*[one(p) for p in target])


@app.get("/api/analyze")
async def analyze(pair: str = "XAUUSD", timeframe: str = "1h"):
    canonical = normalize_symbol(pair)
    df = await asyncio.to_thread(FEED.fetch_ohlcv, canonical, timeframe, 300)
    if df is None or df.empty:
        return {"pair": canonical, "timeframe": timeframe, "error": "No data"}
    a = ENGINE.analyze(df)
    sig = ENGINE.evaluate_signal(df, canonical, timeframe)

    def _b(t_):
        d_ = FEED.fetch_ohlcv(canonical, t_, 200)
        return ENGINE.analyze(d_)["bias"] if d_ is not None and not d_.empty else "NEUTRAL"

    bh4, bh1 = _b("4h"), _b("1h")
    # HTF valid (unmitigated) Bullish/Bearish OBs for 1H & 4H overlays
    def _obs(tf_):
        d_ = FEED.fetch_ohlcv(canonical, tf_, 300)
        if d_ is None or d_.empty:
            return {"bullish": None, "bearish": None}
        return ENGINE.analyze(d_).get("obs_valid") or {"bullish": None, "bearish": None}
    a["obs_htf"] = {"1h": _obs("1h"), "4h": _obs("4h")}
    cond = ENGINE.evaluate_conditions(df, bh4, bh1)
    sr = SR_ENGINE.evaluate(df, bh4, canonical, timeframe)
    s = _settings()
    pipe = PIPELINE.evaluate(df, manual_bias=_manual_bias(s), bias_auto=bh4,
                             pair=canonical, timeframe=timeframe,
                             killzone_only=_killzone_only(s),
                             df_h1=FEED.fetch_ohlcv(canonical, "1h", 200),
                             df_h4=FEED.fetch_ohlcv(canonical, "4h", 200),
                             time_mode=_time_mode(s))
    a["dop"] = pipe.get("dop")
    return {"pair": canonical, "timeframe": timeframe, "analysis": a, "signal": sig,
            "conditions": {"long": cond["long"], "short": cond["short"]},
            "sr_conditions": sr,
            "pipeline_conditions": {"long": pipe["long"], "short": pipe["short"]},
            "manual_bias": _manual_bias(s), "bias_used": pipe.get("bias_used"),
            "dop": pipe.get("dop"), "zone_guide": pipe.get("zone"), "in_ote": pipe.get("in_ote"),
            "analysis_dop": pipe.get("dop"),
            "killzone": pipe.get("killzone"), "killzone_only": _killzone_only(s),
            "time_mode": _time_mode(s),
            "bias_h4": bh4, "bias_h1": bh1}


@app.post("/api/backtest")
async def run_backtest(req: BacktestRequest):
    canonical = normalize_symbol(req.pair)
    df = await asyncio.to_thread(FEED.fetch_ohlcv, canonical, req.timeframe, req.limit)
    if df is None or df.empty:
        raise HTTPException(status_code=502, detail=f"No data for {canonical} (market closed or source busy)")
    bt = Backtester(initial_balance=req.initial_balance, risk_pct=req.risk_pct)
    results = await asyncio.to_thread(bt.run, df, canonical, req.timeframe)
    results["pair"] = canonical
    results["timeframe"] = req.timeframe
    results["candles"] = int(len(df))
    try:
        conn = get_db()
        cur = conn.cursor()
        cur.execute(
            """INSERT INTO backtests (timestamp, strategy_name, pair, timeframe, total_trades, win_rate, profit_factor, max_drawdown, expectancy, final_equity)
               VALUES (datetime('now'), 'ICT Master Concepts',?,?,?,?,?,?,?,?)""",
            (canonical, req.timeframe, results["total_trades"], results["win_rate"], results["profit_factor"],
             results["max_drawdown"], results["expectancy"], results["final_equity"]))
        conn.commit()
        conn.close()
    except Exception:
        pass
    return results


@app.get("/api/guide-backtest")
async def guide_backtest(pair: str = "XAUUSD", timeframe: str = "15m", bias: str = "AUTO"):
    """Spec page-5 backtest replay: 6-step logic, TP=2R vs SL, daily -2R breaker."""
    canonical = normalize_symbol(pair)
    df = await asyncio.to_thread(FEED.fetch_ohlcv, canonical, timeframe, 1000)
    if df is None or df.empty or len(df) < 250:
        raise HTTPException(status_code=502, detail=f"Not enough data for {canonical}")
    s = _settings()
    res = await asyncio.to_thread(PIPELINE.backtest, df, pair=canonical, timeframe=timeframe,
                                  bias_mode=bias.upper(), manual_bias=_manual_bias(s),
                                  time_mode=_time_mode(s))
    res["pair"], res["timeframe"], res["engine"] = canonical, timeframe, "Guide 6 Confirmations"
    return res


@app.get("/api/lot-size")
def lot_size(balance: float = 10000, risk_pct: float = 1.0, entry: float = 0, sl: float = 0,
             contract_size: float = 100.0, lot_step: float = 0.01):
    """Dynamic lot by risk % (spec §5): XAUUSD contract≈100, EURUSD≈100000, NAS100≈1."""
    from orchestrator import lot_size as _lot
    return _lot(balance, risk_pct, entry, sl, contract_size, lot_step)


@app.get("/api/orchestrate")
async def orchestrate(pair: str = "XAUUSD", timeframe: str = "15m"):
    """LangGraph/LangChain-ready orchestrator: 6-step sequence -> structured JSON decision."""
    from orchestrator import run_orchestrator
    canonical = normalize_symbol(pair)
    df = await asyncio.to_thread(FEED.fetch_ohlcv, canonical, timeframe, 300)
    if df is None or df.empty:
        return {"pair": canonical, "error": "No data", "decision": "WAIT"}
    s = _settings()
    return await asyncio.to_thread(run_orchestrator, PIPELINE, df,
                                   manual_bias=_manual_bias(s), bias_auto=_bias_h4(canonical),
                                   pair=canonical, timeframe=timeframe,
                                   killzone_only=_killzone_only(s),
                                   df_h1=FEED.fetch_ohlcv(canonical, "1h", 200),
                                   df_h4=FEED.fetch_ohlcv(canonical, "4h", 200),
                                   time_mode=_time_mode(s))


def _bias_h4(canonical):
    d_ = FEED.fetch_ohlcv(canonical, "4h", 200)
    return ENGINE.analyze(d_)["bias"] if d_ is not None and not d_.empty else "NEUTRAL"


@app.get("/api/mt5-sync")
async def mt5_sync(symbol: str = "XAUUSD", chart_price: float = None, chart_ts_utc: int = None,
                   timeframe: str = "5m"):
    """Chart <-> MT5 sync check: tick freshness (<=1.5s) + chart price vs MT5 bid diff.
    synced=False with reason when MT5 terminal is not connected (web fallback mode)."""
    from mt5_feed import sync_and_diff_price
    canonical = normalize_symbol(symbol)
    if chart_price is None:
        p = await asyncio.to_thread(FEED.latest_price, canonical)
        chart_price = p
    if chart_ts_utc is None:
        import time as _t
        chart_ts_utc = int(_t.time())
    return await asyncio.to_thread(sync_and_diff_price, canonical, chart_price, chart_ts_utc, timeframe)


@app.get("/api/monitor")
async def monitor(pair: str = "XAUUSD", timeframe: str = "15m"):
    """User's MT5-monitor detectors (pure) vs production GuideEngine, on closed
    candles: same moment, both verdicts side by side."""
    from strategies.detectors import run_detectors
    canonical = normalize_symbol(pair)

    def _closed(tf, n):
        d_ = FEED.fetch_ohlcv(canonical, tf, n)
        return d_.iloc[:-1] if d_ is not None and len(d_) > 2 else d_

    entry = await asyncio.to_thread(_closed, timeframe, 200)
    h4 = await asyncio.to_thread(_closed, "4h", 100)
    d1 = await asyncio.to_thread(_closed, "1d", 30)
    if entry is None or entry.empty:
        return {"pair": canonical, "error": "No data"}
    det = await asyncio.to_thread(run_detectors, entry, h4, d1)
    s = _settings()
    pipe = await asyncio.to_thread(PIPELINE.evaluate, entry, manual_bias=_manual_bias(s),
                                   bias_auto=_bias_h4(canonical), pair=canonical, timeframe=timeframe,
                                   killzone_only=_killzone_only(s),
                                   df_h1=FEED.fetch_ohlcv(canonical, "1h", 200),
                                   df_h4=FEED.fetch_ohlcv(canonical, "4h", 200),
                                   time_mode=_time_mode(s))
    return {"pair": canonical, "timeframe": timeframe,
            "detectors": det,
            "guide": {"long": {k: pipe["long"][k] for k in ("met_count", "passed")},
                      "short": {k: pipe["short"][k] for k in ("met_count", "passed")},
                      "killzone_ny": pipe.get("killzone"), "dop": pipe.get("dop")},
            "note": "Detectors = user MT5-monitor logic (UTC KZ). Guide = production 6 confirmations (NY KZ + SR entry)."}


@app.post("/api/telegram/test")
def test_telegram():
    notifier = TelegramNotifier()
    ok = notifier.send_message("🌊 *Multiwave Trading Sentinel* — Telegram connection OK ✅")
    if ok:
        return {"success": True, "message": "Telegram test sent ✅"}
    raise HTTPException(status_code=400, detail="Telegram not configured. Check .env (TELEGRAM_TOKEN / TELEGRAM_CHAT_ID)")


@app.post("/api/settings")
def update_settings(data: dict):
    conn = get_db()
    cur = conn.cursor()
    for k, v in data.items():
        cur.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?,?)", (k, str(v)))
    conn.commit()
    conn.close()
    return {"success": True, "message": "Settings saved"}


@app.get("/api/health")
def health():
    return {"ok": True, "time": datetime.now().isoformat()}


# ---------------- Frontend ----------------
FRONTEND = os.path.join(ROOT, "frontend")
if os.path.isdir(FRONTEND):
    app.mount("/static", StaticFiles(directory=FRONTEND), name="static")

    @app.get("/")
    def home():
        return FileResponse(os.path.join(FRONTEND, "index.html"))


@app.on_event("startup")
def _autostart_scanner():
    """24/7 mode: scanner starts automatically with the server."""
    global scanner_active, scanner_thread
    if not scanner_active:
        scanner_active = True
        scanner_thread = threading.Thread(target=scan_loop, daemon=True)
        scanner_thread.start()
        print("[Scanner] Auto-started (24/7 mode)")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
