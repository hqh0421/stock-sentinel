# Stock Sentinel

**English** | [简体中文](README.zh-CN.md)

[![CI](https://github.com/hqh0421/stock-sentinel/actions/workflows/ci.yml/badge.svg)](https://github.com/hqh0421/stock-sentinel/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.11-blue.svg)](docker/Dockerfile.local)

A self-hosted A-share monitoring and decision-support workspace: market monitoring,
strategy backtesting, a trade journal, performance review, and a ReAct-based AI
analysis agent. Run it locally or on a private server and persist business data locally;
configured external models, market-data services and notification channels communicate
with their respective services.

> For learning and research only. Not investment advice.

![Dashboard](screenshots/dashboard.png)

> The screenshots are sanitized examples of the current UI, which is shown in Chinese.
> They contain no real holdings, watchlists, accounts or secrets.

## First-run walkthrough

1. Download `stock-sentinel-portable-win64-*.zip` from [Releases](https://github.com/hqh0421/stock-sentinel/releases).
    If a portable release is available for your platform, extract it and double-click `start_portable.bat`; no Python or Docker installation is required.
2. On the first run, a random login password is displayed in the console. Open the
   extracted directory's `.env` file with a text editor if you want to change it.
3. Open `http://localhost:8888/`, sign in, and view the overview dashboard. Add
   an A-share symbol under Watchlist.
4. Configure the four allocation pools for your holdings. Your own position rules
   become a discipline gate on local trade journaling.
5. To review trades with AI, set your own LLM API key in System Settings or supply it
   through an environment variable, then ask questions in Analysis Advisor. The
   configuration and journal persist locally; verify the data scope and confidentiality
   requirements before using an external model.

See the feature list below. More screenshots: [Watchlist](screenshots/watchlist.png) ·
[Four-pool allocation](screenshots/pools.png) · [Strategy factors](screenshots/factors.png) ·
[Agent orchestration](screenshots/agent.png) · [Analysis advisor](screenshots/advisor.png) ·
[Settings](screenshots/settings.png) · [Toolbox](screenshots/toolbox.png).

## Features

- **Market quotes:** provider selection and fallback based on the requested instrument and frequency; adapters include Tencent, Xueqiu, Eastmoney, AkShare and optional AmazingData. Availability and freshness vary by source.
- **Watchlist management:** groups, notes, live quote tables, intraday mini-charts,
  and a stock-details drawer with candles, indicators, holdings and strategy signals.
- **Monitoring and notifications:** server-side scheduling during trading sessions;
  the scheduler can continue when the browser is closed, provided the server remains running. DingTalk, Feishu, WeCom and email
  are optional and disabled by default. AI review can be applied before sending signals.
- **Strategies and backtesting:** AST-allowlisted expressions; factor analysis
  (IC/ICIR, stratified backtests and out-of-sample walk-forward testing);
  next-day open matching with fees, slippage and compounding; portfolio risk
  controls for range position, target volatility, drawdown and concentration.
- **Trade journal:** individual transactions (average-cost adjustment on buys,
  proceeds on sells), realized P&L summaries, equity curves, maximum drawdown,
  Sharpe ratio, win rate and excess return relative to the CSI 300.
- **AI agent:** lightweight ReAct orchestration with 30+ semantic tools over existing
  services, six scenarios (analysis advisor, signal review, post-market review,
  sell-decision review, strategy diagnosis and portfolio risk), and streaming
  SSE tool-call traces. Buy/sell analysis requires evidence before conclusions.
- **Multiple local accounts:** per-user watchlists, holdings, transactions, settings and strategies
  in SQLite; global failed-login counters and exponential backoff.
- **Operations:** daily hot backups and one-click restore, alert history, operation
  audit and alerts for data-source circuit breakers.

## Architecture

![Stock Sentinel architecture](docs/images/architecture.en.svg)

```text
app/
  main.py                    # FastAPI entry point and middleware gates
  routers/                   # APIs (stock / company / auth / agent / ...)
  services/                  # Quotes, backtesting, journals, monitoring, risk control
  agent/                     # ReAct runtime, scenario prompts and tool registry
  core/                      # Rule source of truth, safe expression evaluation, auth
  tools/                     # Reusable CLI tooling for quotes, monitoring, watchlists
frontend/                    # Vanilla JavaScript dashboard, no build step
config/                      # *.example.json templates and runtime configuration
docker/                      # Dockerfiles and local Compose deployment
tests/                       # Standard-library unittest tests
```

The backend uses FastAPI and SQLite; the frontend is a vanilla JavaScript single-page
dashboard. Market-data caches, per-user data and alert history persist in local
`config/` and SQLite storage; the directory can be backed up.

## Quick start

### Windows portable edition (recommended for general users)

Download `stock-sentinel-portable-win64-*.zip` from [Releases](https://github.com/hqh0421/stock-sentinel/releases),
extract and double-click **`start_portable.bat`**.

- Includes a Python runtime; no separate Python or Docker installation is required.
- The first run generates `.env` with a random login password that can be edited.
- The browser opens `http://localhost:8888/` automatically when ready. Closing
  the console stops the application.
- SQLite, configuration and logs stay in the extracted directory. Back up the whole directory.

### Docker (recommended for servers or long-running instances)

```bash
# Create a .env in the repository root with at least APP_PASSWORD=<your password>.
docker compose -f docker/docker-compose.local.yml up -d --build
```

Open `http://localhost:8888/` and sign in using `APP_PASSWORD`.

### Run directly (Windows + uv)

```bat
start.bat                    REM Defaults to 127.0.0.1:8888; accepts HOST PORT
```

### Configuration

- Copy `config/models.example.json` to `config/models.json`, then configure your own
  LLM API key (OpenAI-compatible interface; configurable model name).
- Environment variables have highest precedence and are not written back to disk:
  `MONITOR_STOCK_LLM_API_KEY`, `MONITOR_STOCK_DINGTALK_WEBHOOK_URL`,
  `MONITOR_STOCK_DINGTALK_SECRET`, `MONITOR_STOCK_XUEQIU_COOKIE`, and others
  documented in `.env.example`.
- User data persists in SQLite `config/app.db`. The first registered user is an
  administrator. The recommended user-creation CLI is:

```bash
python -m app.tools.cli.create_user alice
```

### Optional AmazingData SDK

`app/services/sources/amazingdata_source.py` is an optional adapter for the
commercially licensed AmazingData SDK. The SDK is not available on public PyPI
and **its wheels are not distributed by this repository**. The current
`docker/Dockerfile.local` does not install the private SDK. The market-data chain
falls back to Tencent → Xueqiu → Eastmoney → AkShare; deferred SDK imports mean
its absence does not prevent other sources from working.

## Development and testing

```bash
python -m compileall -q app scripts tests
for f in tests/test_*.py; do python -m unittest "tests.$(basename "$f" .py)"; done
python scripts/verify_startup.py             # Isolated application startup smoke test
python scripts/harden_secrets.py             # Read-only secret-leak self-check
```

Tests redirect the database path to a temporary directory at package-import time,
providing framework-level isolation. Run unit tests per module rather than one
discovery pass to avoid known cross-module state leakage; CI uses the same approach.
See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md).

## Security and research boundaries

- `APP_PASSWORD` initializes the admin account; sessions use HMAC-signed cookies. Account passwords can be managed through authenticated account controls.
- Failed-login counters and exponential backoff provide login-abuse mitigation; password validation runs in a thread pool.
- Prefer environment variables for sensitive configuration (model keys, DingTalk
  webhooks, Xueqiu cookies). `scripts/harden_secrets.py` performs a read-only
  repository self-check without printing secrets.
- The default service is HTTP. If exposing it, use a reverse proxy with HTTPS,
  restrict access, and enable secure session cookies. The supplied Docker Compose configuration publishes port 8888 on all host interfaces by default; for local-only use, bind it to 127.0.0.1 or restrict it with the host firewall.
- The journal's discipline gate is local decision support, not brokerage-side order
  blocking or automated trading. Data completeness, market-feed availability, and
  backtest results are limited. Respect third-party data authorization and retention
  terms and review AI-generated conclusions with a human.

## License

The public project code is licensed under [MIT](LICENSE). Market data, commercial SDKs and model APIs have their own terms and access requirements.

## Community

[Contributing](CONTRIBUTING.md) · [Security Policy](SECURITY.md) · [Code of Conduct](CODE_OF_CONDUCT.md)
