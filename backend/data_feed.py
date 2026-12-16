import os
import time
import threading
from datetime import datetime, timezone
import pandas as pd

try:
    from mt5_feed import MT5Feed
except Exception:
    MT5Feed = None

try:
    import ccxt
except Exception:
    ccxt = None
try:
    import yfinance as yf
except Exception:
    yf = None

# canonical display symbol -> (source, raw symbol)
# source: "binance" (ccxt) | "yahoo"
SYMBOLS = {
    # --- Crypto (Binance via ccxt) ---
    "BTC/USDT":    ("binance", "BTC/USDT"),
    "ETH/USDT":    ("binance", "ETH/USDT"),
    "SOL/USDT":    ("binance", "SOL/USDT"),
    "BNB/USDT":    ("binance", "BNB/USDT"),
    "XRP/USDT":    ("binance", "XRP/USDT"),
    "DOGE/USDT":   ("binance", "DOGE/USDT"),
    "ADA/USDT":    ("binance", "ADA/USDT"),
    "LINK/USDT":   ("binance", "LINK/USDT"),
    "AVAX/USDT":   ("binance", "AVAX/USDT"),
    "LTC/USDT":    ("binance", "LTC/USDT"),
    # --- Gold & Silver ---
    # Gold: Binance PAXG/USDT tracks spot gold 24/7 (fast, never "closed").
    # Yahoo GC=F kept as fallback. Silver still Yahoo SI=F.
    "XAUUSD":      ("binance", "PAXG/USDT"),
    "GOLD":        ("binance", "PAXG/USDT"),
    "PAXG/USDT":   ("binance", "PAXG/USDT"),
    "XAGUSD":      ("yahoo", "SI=F"),
    "SILVER":      ("yahoo", "SI=F"),
    # --- Forex majors/minors (Yahoo) ---
    "EURUSD":      ("yahoo", "EURUSD=X"),
    "GBPUSD":      ("yahoo", "GBPUSD=X"),
    "USDJPY":      ("yahoo", "JPY=X"),
    "AUDUSD":      ("yahoo", "AUDUSD=X"),
    "USDCAD":      ("yahoo", "CAD=X"),
    "USDCHF":      ("yahoo", "CHF=X"),
    "NZDUSD":      ("yahoo", "NZDUSD=X"),
    "EURGBP":      ("yahoo", "EURGBP=X"),
    "EURJPY":      ("yahoo", "EURJPY=X"),
    "GBPJPY":      ("yahoo", "GBPJPY=X"),
    "AUDJPY":      ("yahoo", "AUDJPY=X"),
    "CADJPY":      ("yahoo", "CADJPY=X"),
    "CHFJPY":      ("yahoo", "CHFJPY=X"),
    "EURAUD":      ("yahoo", "EURAUD=X"),
    "GBPAUD":      ("yahoo", "GBPAUD=X"),
    "GBPCAD":      ("yahoo", "GBPCAD=X"),
    "EURCAD":      ("yahoo", "EURCAD=X"),
    "AUDCAD":      ("yahoo", "AUDCAD=X"),
    "NZDCAD":      ("yahoo", "NZDCAD=X"),
    "EURCHF":      ("yahoo", "EURCHF=X"),
    "GBPCHF":      ("yahoo", "GBPCHF=X"),
    "AUDNZD":      ("yahoo", "AUDNZD=X"),
    "USDTRY":      ("yahoo", "USDTRY=X"),
    "USDZAR":      ("yahoo", "USDZAR=X"),
    "USDMXN":      ("yahoo", "MXN=X"),
    # --- Indices & commodities (Yahoo) ---
    "US30":        ("yahoo", "^DJI"),
    "NAS100":      ("yahoo", "^NDX"),
    "SPX500":      ("yahoo", "^GSPC"),
    "GER40":       ("yahoo", "^GDAXI"),
    "UK100":       ("yahoo", "^FTSE"),
    "JPN225":      ("yahoo", "^N225"),
    "WTI":         ("yahoo", "CL=F"),
    "BRENT":       ("yahoo", "BZ=F"),
    "NATGAS":      ("yahoo", "NG=F"),
}

# aliases typed by the user in the watchlist -> canonical
ALIASES = {
    "BTCUSDT": "BTC/USDT", "ETHUSDT": "ETH/USDT", "SOLUSDT": "SOL/USDT",
    "EUR/USD": "EURUSD", "GBP/USD": "GBPUSD", "USD/JPY": "USDJPY",
    "AUD/USD": "AUDUSD", "USD/CAD": "USDCAD", "USD/CHF": "USDCHF",
    "NZD/USD": "NZDUSD", "XAU/USD": "XAUUSD", "XAG/USD": "XAGUSD",
    "GC=F": "XAUUSD", "SI=F": "XAGUSD", "EURUSD=X": "EURUSD",
    "GBPUSD=X": "GBPUSD", "JPY=X": "USDJPY", "AUDUSD=X": "AUDUSD",
    "CAD=X": "USDCAD", "CHF=X": "USDCHF", "NZDUSD=X": "NZDUSD",
    "CL=F": "WTI", "BZ=F": "BRENT", "NG=F": "NATGAS",
    "^DJI": "US30", "^NDX": "NAS100", "^GSPC": "SPX500",
    "^FTSE": "UK100", "^GDAXI": "GER40", "^N225": "JPN225",
}

TF_MIN = {"1m": 1, "5m": 5, "15m": 15, "1h": 60, "4h": 240, "1d": 1440}
YF_INTERVAL = {"1m": "1m", "5m": "5m", "15m": "15m", "1h": "60m", "4h": "4h", "1d": "1d"}
# max history Yahoo serves per interval
YF_PERIOD = {"1m": "7d", "5m": "60d", "15m": "60d", "1h": "60d", "4h": "60d", "1d": "2y"}


def normalize_symbol(symbol):
    s = str(symbol).strip().upper()
    if s in SYMBOLS:
        return s
    if s in ALIASES:
        return ALIASES[s]
    return s


def _resample(df, minutes, limit):
    df = df.copy()
    ts = pd.to_datetime(df["timestamp"])
    df = df.set_index(ts)
    rule = f"{minutes}min"
    agg = {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
    out = df.resample(rule).agg(agg).dropna(subset=["close"]).reset_index(names="timestamp")
    return out.tail(limit).reset_index(drop=True)


class DataFeed:
    def __init__(self, exchange_id="binance"):
        self.exchange_id = exchange_id
        self.exchange = None
        if ccxt is not None:
            try:
                self.exchange = getattr(ccxt, exchange_id)({"enableRateLimit": True})
            except Exception:
                try:
                    self.exchange = ccxt.binance({"enableRateLimit": True})
                except Exception:
                    self.exchange = None
        self._cache = {}
        self._lock = threading.Lock()
        # MT5 primary source when available: DATA_SOURCE=mt5|auto|web (default auto)
        self.data_source = os.getenv("DATA_SOURCE", "auto").lower()
        self.mt5 = None
        if MT5Feed is not None and self.data_source in ("auto", "mt5"):
            try:
                m = MT5Feed()
                if m.available():
                    self.mt5 = m
            except Exception:
                self.mt5 = None

    def mt5_status(self):
        return {"source_env": self.data_source, "mt5_active": self.mt5 is not None}

    def tick(self, symbol):
        """Live MT5 tick {bid,ask,spread,time_msc} or None (freshness-checked upstream)."""
        if self.mt5 is None:
            return None
        return self.mt5.tick(normalize_symbol(symbol))

    @staticmethod
    def data_is_fresh(df, timeframe="15m"):
        """Freshness gate for closed-candle analysis: last candle must not be
        absurdly old (feed outage guard). Tolerance = 4×TF + 60min buffer."""
        if df is None or len(df) == 0 or "timestamp" not in df:
            return False
        try:
            last = pd.to_datetime(df["timestamp"]).iloc[-1]
            if getattr(last, "tzinfo", None) is not None:
                last = last.tz_localize(None)
            age_min = (datetime.now(timezone.utc).replace(tzinfo=None) - last).total_seconds() / 60.0
            return age_min <= 4 * TF_MIN.get(timeframe, 15) + 60
        except Exception:
            return True

    # ---------- public ----------
    def fetch_ohlcv(self, symbol, timeframe="1h", limit=200):
        canonical = normalize_symbol(symbol)
        tf = timeframe if timeframe in TF_MIN else "1h"
        key = (canonical, tf, limit)
        with self._lock:
            hit = self._cache.get(key)
            if hit and time.time() - hit[0] < 8:
                return hit[1].copy()

        source, raw = SYMBOLS.get(canonical, (None, canonical))
        df = None
        # MT5 primary (spec): live broker data first, web fallback below
        if self.mt5 is not None:
            df = self.mt5.fetch_ohlcv(canonical, tf, limit)
            if df is not None and not df.empty:
                df = self._clean(df, limit)
                with self._lock:
                    self._cache[key] = (time.time(), df.copy())
                return df
            df = None
        if source == "binance" and self.exchange is not None:
            df = self._ccxt(raw, tf, limit)
            if df is None or df.empty:
                fb = {"XAUUSD": "GC=F", "GOLD": "GC=F", "PAXG/USDT": "GC=F"}.get(canonical, canonical.replace("/", "-"))
                df = self._yahoo(fb, tf, limit)
        elif source == "yahoo":
            df = self._yahoo(raw, tf, limit)
        else:
            # unknown symbol: guess by shape
            if "/" in canonical and canonical.endswith("USDT"):
                df = self._ccxt(canonical, tf, limit)
                if df is None or df.empty:
                    df = self._yahoo(canonical.replace("/", "-"), tf, limit)
            else:
                df = self._yahoo(canonical, tf, limit)

        if df is None:
            df = pd.DataFrame(columns=["timestamp", "open", "high", "low", "close", "volume"])
        df = self._clean(df, limit)
        with self._lock:
            self._cache[key] = (time.time(), df.copy())
        return df

    def list_symbols(self):
        return [{"symbol": k, "source": v[0], "raw": v[1]} for k, v in SYMBOLS.items()]

    def latest_price(self, symbol):
        df = self.fetch_ohlcv(symbol, "5m", 5)
        if df.empty:
            return None
        return float(df["close"].iloc[-1])

    # ---------- sources ----------
    def _ccxt(self, pair, tf, limit):
        if self.exchange is None:
            return None
        try:
            ohlcv = self.exchange.fetch_ohlcv(pair, tf, limit=int(limit))
            if not ohlcv:
                return None
            df = pd.DataFrame(ohlcv, columns=["timestamp", "open", "high", "low", "close", "volume"])
            df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms")
            return df
        except Exception as e:
            print(f"CCXT error {pair}: {e}")
            return None

    def _yahoo(self, raw, tf, limit):
        if yf is None:
            return None
        interval = YF_INTERVAL.get(tf, "60m")
        period = YF_PERIOD.get(tf, "60d")
        # fetch at the finest native interval then resample up (Yahoo 4h is patchy)
        base_interval = interval
        if tf == "4h":
            base_interval, period = "60m", "60d"
        elif tf == "1d":
            base_interval, period = "1d", "2y"
        hist = None
        used_interval = base_interval
        # Yahoo is flaky ("possibly delisted" under rate-limit). Try the native
        # interval first, then fall back to a FINER interval and resample up.
        attempts = [(period, base_interval), ("60d", base_interval), ("5d", base_interval)]
        if TF_MIN.get(tf, 60) > 5:
            attempts += [("60d", "15m"), ("7d", "15m"), ("60d", "5m"), ("7d", "5m")]
        for p, iv in dict.fromkeys(attempts):
            try:
                hist = yf.Ticker(raw).history(period=p, interval=iv, auto_adjust=False)
            except Exception as e:
                print(f"Yahoo error {raw}: {e}")
                hist = None
            if hist is not None and not hist.empty:
                used_interval = iv
                break
            time.sleep(0.3)
        if hist is None or hist.empty:
            return None
        df = hist.reset_index()
        cols = {c.lower(): c for c in df.columns}
        ts_col = cols.get("datetime") or cols.get("date")
        df = pd.DataFrame({
            "timestamp": pd.to_datetime(df[ts_col]),
            "open": df[cols["open"]].astype(float),
            "high": df[cols["high"]].astype(float),
            "low": df[cols["low"]].astype(float),
            "close": df[cols["close"]].astype(float),
            "volume": df[cols["volume"]].astype(float) if "volume" in cols else 0.0,
        })
        want_min = TF_MIN.get(tf, 60)
        got_min = {"1m": 1, "5m": 5, "15m": 15, "60m": 60, "4h": 240, "1d": 1440}.get(used_interval, want_min)
        if got_min < want_min:
            df = _resample(df, want_min, limit)
        return df.tail(limit).reset_index(drop=True)

    @staticmethod
    def _clean(df, limit):
        if df is None or df.empty:
            return pd.DataFrame(columns=["timestamp", "open", "high", "low", "close", "volume"])
        df = df.dropna(subset=["open", "high", "low", "close"]).copy()
        for c in ["open", "high", "low", "close", "volume"]:
            df[c] = pd.to_numeric(df[c], errors="coerce")
        df = df.dropna(subset=["open", "high", "low", "close"])
        df["timestamp"] = pd.to_datetime(df["timestamp"])
        return df[["timestamp", "open", "high", "low", "close", "volume"]].tail(limit).reset_index(drop=True)
