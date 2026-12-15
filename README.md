# ICT Smart Money Trading (SMT) Signal System

A complete, free, self-hosted trading **Signal System** built on **ICT (Inner Circle Trader) Master Concepts** by Zakaria. Designed for crypto (via Binance / CCXT) and forex/gold (via Yahoo Finance), featuring a live scanner, backtester with walk-forward split, Telegram alerts, and a responsive dark-mode web dashboard.

---

## Project Structure
```text
/backend          # FastAPI server, data feed (CCXT + YFinance), SQLite DB, backtester, Telegram notifier
/frontend         # Responsive dark-mode web dashboard (HTML/JS + Tailwind + Chart.js)
/strategies       # ICT strategy engine (Swing points, FVG, Order Blocks, Liquidity Sweeps, MSS)
/tests            # Unit tests for indicators and strategy logic
STRATEGY_SUMMARY.md # Plain language breakdown of ICT concepts from the PDF
IMPROVEMENTS.md   # Proposed quantitative and system enhancements
.env.example      # Environment variables template
README.md         # Setup and deployment guide
```

---

## Getting Started & Installation (Windows)

### 1. Prerequisites
- Python 3.11+ installed and added to PATH.

### 2. Environment Configuration
Copy `.env.example` to `.env` and fill in your Telegram credentials (if you want live alerts):
```env
TELEGRAM_TOKEN=your_telegram_bot_token_here
TELEGRAM_CHAT_ID=your_telegram_chat_id_here
SCAN_INTERVAL_SECONDS=60
DEFAULT_TIMEFRAME=1h
RISK_PERCENT_PER_TRADE=1.0
INITIAL_BALANCE=10000.0
DEFAULT_WATCHLIST=BTC/USDT,ETH/USDT,SOL/USDT
```

### 3. Install Dependencies
Run the following in PowerShell or Git Bash:
```bash
python -m pip install -r requirements.txt
```
*(Note: requirements include FastAPI, Uvicorn, Pandas, CCXT, Requests, Python-dotenv, Pytest).*

---

## Running the System

### 1. Start the FastAPI Backend
```bash
cd backend
python main.py
```
The server will start at `http://localhost:8000`.

### 2. Open the Dashboard
Open `frontend/index.html` in any web browser, or serve it via any static file server. You can:
- **Start/Stop the Live Scanner**: Toggle the bot on/off.
- **Configure Watchlist & Timeframes**: Edit pairs, timeframes, and risk % per trade.
- **Run Backtests**: Test strategy performance on historical data with equity curves and metrics (Win Rate, Profit Factor, Max Drawdown).
- **View Live Signals**: Table of recent signals generated on closed candles.

---

## Phone Access on the Same Network
1. Find your computer's local IP address (e.g., `192.168.1.50`) via `ipconfig` in PowerShell.
2. Run backend binding to `0.0.0.0:8000`.
3. Open `http://<your-local-ip>:8000/docs` or open the frontend configured with your backend IP on your phone browser.

---

## Free Deployment Options (24/7 Running)
- **Oracle Cloud Free Tier**: Provision an Ampere ARM instance (up to 4 ARM CPUs, 24GB RAM free forever), run Python FastAPI via systemd or Docker.
- **Render / Railway**: Deploy the FastAPI backend as a free web service linked to your GitHub repository.

---

## License & Attribution
🤖 Generated with [Claude Code](https://claude.com/claude-code)
Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>
