# Trader AI System — Multi-Agent Algorithmic Trading System

> Enterprise-grade multi-agent algorithmic trading system connected to MetaTrader 5 via the python-mt5-connector, featuring 6 AI agents (Technical Analyst, Risk, News, Backtesting, Supervisor, Reporter) with a mandatory 3-stage validation pipeline. Supports 7 trading strategies, 6 operation modes, and real-time WebSocket dashboard at 100ms updates.

## Table of Contents
- [Overview](#overview)
- [Architecture](#architecture)
- [Quick Start](#quick-start)
- [Environment Variables](#environment-variables)
- [External Services Configuration](#external-services-configuration)
- [Running Tests](#running-tests)
- [API Reference](#api-reference)
- [Deployment](#deployment)

## Overview

Trader AI System is a production-grade algorithmic trading platform that connects to MetaTrader 5 (via MT5 API / python-mt5-connector) to read real-time market data and execute trades on a demo account (MetaQuotes-Demo, #108028173, $100,000 USD). The system is designed for forex traders who want to automate strategies with enterprise-grade risk controls, full audit trails, and multi-agent AI validation.

The system implements a **mandatory 3-stage validation pipeline** (Technical Analyst → News Agent → Risk Agent) that every signal must pass before execution. No trade can bypass this pipeline. It supports 7 trading strategies (EMA Crossover, RSI+Trend, MACD, Bollinger Bands, Breakout, Mean Reversion, Price Action) with configurable ATR, time, spread, and news filters across 5 forex symbols (EURUSD, GBPUSD, USDJPY, XAUUSD, USD/MXN).

Key capabilities include real-time WebSocket dashboard updates at 100ms intervals, emergency stop with sub-1-second blocking SLA, offline backtesting with Sharpe/Profit Factor/Win Rate metrics, automated periodic reports (daily/weekly/monthly) in PDF/HTML/JSON, and full audit logging with immutable PostgreSQL records.

## Architecture

```
                     ┌──────────────────────────────────────────┐
                     │           Streamlit Dashboard            │
                     │        (WebSocket + REST API)            │
                     └─────────────┬────────────▲───────────────┘
                                   │  100ms      │
                          ┌────────▼────────────┴───────────────┐
                          │         FastAPI Server              │
                          │  REST (JWT) + WebSocket (/ws)       │
                          │  Rate Limiting (Redis INCR)         │
                          └──────┬───────────┬──────────────────┘
                                 │           │
                    ┌────────────▼───┐ ┌─────▼──────────────┐
                    │  PostgreSQL 15 │ │   Redis 7.x         │
                    │  (14 tables)   │ │  Cache (TTL 30s)    │
                    │  Immutable     │ │  Rate Limiting      │
                    │  Audit Trail   │ │  Pub/Sub WebSocket  │
                    └────────────────┘ └─────▲──────────────┘
                                             │
                    ┌────────────────────────┴────────────────┐
                    │           Validation Pipeline            │
                    │  Stage 1: Technical Analyst Agent        │
                    │  Stage 2: News Agent (T1/T2/T3)         │
                    │  Stage 3: Risk Agent (10 conditions)    │
                    └───────────────────┬──────────────────────┘
                                        │
                    ┌───────────────────▼──────────────────────┐
                    │       MT5 Service (python-mt5-connector) │
                    │  MetaQuotes-Demo | Login #108028173     │
                    │  Tick Stream (50ms interval)            │
                    │  Order Execution / Modify / Close       │
                    └───────────────────┬──────────────────────┘
                                        │
                    ┌───────────────────▼──────────────────────┐
                    │           MetaTrader 5 Terminal          │
                    │  (or MQL5 Expert Advisor — future)       │
                    └──────────────────────────────────────────┘

    ┌─────────────┐  ┌──────────────┐  ┌──────────────┐
    │  Prometheus  │  │   Grafana    │  │  Background  │
    │  (/metrics)  │  │  Dashboards  │  │   Worker     │
    └──────────────┘  └──────────────┘  │ (Reports,    │
                                        │  Backtest,   │
                                        │  Sync)       │
                                        └──────────────┘
```

**Tech stack**: Python 3.11+ / FastAPI 0.104+ / SQLAlchemy 2.0 async / Alembic / PostgreSQL 15+ / Redis 7.x / Streamlit 1.28+ (MVP) / JWT / REST API / WebSocket / Pandas 2.0+ / NumPy 1.24+ / TA-Lib / ReportLab / WeasyPrint / Prometheus / Grafana / Docker Compose

## Quick Start

### Prerequisites
- **Docker & Docker Compose** (v2.20+) — recommended for deployment
- **Python 3.11+** — for running without Docker
- **TA-Lib** system library (`libta-lib0`) — required for strategy indicators
- **Accounts needed**:
  - **MetaTrader 5** — demo account (MetaQuotes-Demo, login #108028173, passwords provided in `.env.example`)

### 1. Clone and configure
```bash
git clone <repo-url> /projects/trader
cd /projects/trader
cp .env.example .env
# Edit .env — fill in all required values (see External Services below)
```

The default credentials for the MT5 demo account are pre-configured:
- Server: `MetaQuotes-Demo`
- Login: `108028173`
- Trading password: `U*5aAlYr`
- Read-only password: `@6ZlQdHu`

### 2. Run with Docker
```bash
docker compose up --build
```

This starts all 7 services:
| Service | Container | Port | Description |
|---------|-----------|------|-------------|
| API | `trader-api` | 8000 | FastAPI REST + WebSocket |
| Dashboard | `trader-dashboard` | 8501 | Streamlit UI |
| Worker | `trader-worker` | — | Background tasks |
| PostgreSQL | `trader-db` | 5432 | Database |
| Redis | `trader-redis` | 6379 | Cache + Pub/Sub |
| Prometheus | `trader-prometheus` | 9090 | Metrics |
| Grafana | `trader-grafana` | 3000 | Dashboards |

App available at:
- **Dashboard**: http://localhost:8501
- **API Docs (Swagger)**: http://localhost:8000/api/v1/docs
- **API Docs (ReDoc)**: http://localhost:8000/api/v1/redoc
- **Health Check**: http://localhost:8000/api/v1/health
- **Prometheus Metrics**: http://localhost:9090
- **Grafana**: http://localhost:3000 (admin/grafana_admin_2024)

### 3. Run without Docker
```bash
# Install system dependencies (Debian/Ubuntu)
sudo apt-get install -y libta-lib0 libta-lib-dev libpq-dev libgomp1

# Create virtual environment
python3.11 -m venv venv
source venv/bin/activate

# Install Python dependencies
pip install --upgrade pip
pip install -r requirements.txt

# Ensure PostgreSQL and Redis are running, then:

# Start the API server
uvicorn src.api.main:app --host 0.0.0.0 --port 8000 --reload

# In a separate terminal, start the dashboard
streamlit run src/dashboard/app.py --server.port=8501

# In a separate terminal, start the worker
python -m src.worker.main
```

## Environment Variables

| Variable | Service | Required | Default | Description |
|----------|---------|----------|---------|-------------|
| `MT5_SERVER` | MetaTrader 5 | ✅ | `MetaQuotes-Demo` | MT5 server address |
| `MT5_LOGIN` | MetaTrader 5 | ✅ | `108028173` | MT5 account login |
| `MT5_TRADING_PASSWORD` | MetaTrader 5 | ✅ | `U*5aAlYr` | Trading password (execution scope) |
| `MT5_READONLY_PASSWORD` | MetaTrader 5 | ✅ | `@6ZlQdHu` | Read-only password (monitoring scope) |
| `POSTGRES_USER` | PostgreSQL | ✅ | `trader` | Database user |
| `POSTGRES_PASSWORD` | PostgreSQL | ✅ | `trader_secret_2024` | Database password |
| `POSTGRES_DB` | PostgreSQL | ✅ | `trader_db` | Database name |
| `POSTGRES_HOST` | PostgreSQL | ✅ | `db` | Database hostname |
| `POSTGRES_PORT` | PostgreSQL | ✅ | `5432` | Database port |
| `DATABASE_URL` | PostgreSQL | ✅ | `postgresql+asyncpg://...` | Full connection string |
| `REDIS_HOST` | Redis | ✅ | `redis` | Redis hostname |
| `REDIS_PORT` | Redis | ✅ | `6379` | Redis port |
| `REDIS_PASSWORD` | Redis | ✅ | `redis_secret_2024` | Redis password |
| `REDIS_URL` | Redis | ✅ | `redis://:...@redis:6379/0` | Full Redis URL |
| `JWT_SECRET` | JWT Auth | ✅ | `your-jwt-secret-key-change-in-production` | JWT signing secret |
| `JWT_ALGORITHM` | JWT Auth | No | `HS256` | JWT signing algorithm |
| `JWT_ACCESS_TOKEN_EXPIRE_HOURS` | JWT Auth | No | `24` | Access token TTL |
| `JWT_REFRESH_TOKEN_EXPIRE_HOURS` | JWT Auth | No | `168` | Refresh token TTL |
| `APP_NAME` | Application | No | `Trader AI System` | Application name |
| `DEBUG` | Application | No | `false` | Debug mode |
| `LOG_LEVEL` | Application | No | `INFO` | Logging level |
| `MAX_POSITIONS_PER_DAY` | Risk | No | `20` | Max trades per day |
| `MAX_POSITIONS_OPEN` | Risk | No | `10` | Max concurrent positions |
| `RISK_PER_TRADE` | Risk | No | `1.0` | Risk % per trade (0.5%-1%) |
| `MAX_DAILY_LOSS_PCT` | Risk | No | `5.0` | Max daily loss % |
| `MAX_WEEKLY_LOSS_PCT` | Risk | No | `10.0` | Max weekly loss % |
| `INITIAL_BALANCE` | Risk | No | `100000.00` | Initial demo balance |
| `RATE_LIMIT_REQUESTS` | Rate Limiting | No | `100` | Max requests per window |
| `RATE_LIMIT_WINDOW_SECONDS` | Rate Limiting | No | `60` | Rate limit window (seconds) |
| `WS_HEARTBEAT_INTERVAL` | WebSocket | No | `5` | Heartbeat interval (seconds) |
| `WS_HEARTBEAT_TIMEOUT` | WebSocket | No | `15` | Heartbeat timeout (seconds) |
| `MT5_RECONNECT_BASE_DELAY` | MT5 Connection | No | `1` | Base reconnect delay (seconds) |
| `MT5_RECONNECT_MAX_DELAY` | MT5 Connection | No | `30` | Max reconnect delay (seconds) |
| `MT5_RECONNECT_ATTEMPTS` | MT5 Connection | No | `5` | Max reconnect attempts |
| `MT5_HEARTBEAT_INTERVAL` | MT5 Connection | No | `5` | Heartbeat interval (seconds) |
| `BACKTEST_MIN_TRADES` | Backtesting | No | `50` | Minimum trades for approval |
| `BACKTEST_MIN_PROFIT_FACTOR` | Backtesting | No | `1.2` | Min profit factor for approval |
| `BACKTEST_MAX_DRAWDOWN` | Backtesting | No | `20.0` | Max drawdown % for approval |
| `BACKTEST_TIMEOUT_SECONDS` | Backtesting | No | `300` | Backtest timeout |
| `PROMETHEUS_MULTIPROC_DIR` | Prometheus | No | `/tmp` | Multiproc temp directory |

Copy `.env.example` to `.env` and fill in all ✅ Required values before running.

## External Services Configuration

### MetaTrader 5 — Real-time forex data and trade execution

The system connects to MetaTrader 5 (via the `MetaTrader5` Python package, version 5.0.45) for all market data and trade execution. It uses a demo account on the MetaQuotes-Demo server with an initial balance of $100,000 USD.

**Sign up**: Download MetaTrader 5 from [metatrader5.com](https://www.metatrader5.com/en), or open a demo account through your preferred broker that supports MT5.

**Dashboard**: Account information is available in the MT5 terminal under Tools → Options → Trade.

**Docs**: [MetaTrader 5 Python Package Documentation](https://www.mql5.com/en/docs/integration/python_metatrader5)

Required environment variables:
```env
# MetaTrader 5 Demo Credentials
MT5_SERVER=MetaQuotes-Demo
MT5_LOGIN=108028173
MT5_TRADING_PASSWORD=U*5aAlYr
MT5_READONLY_PASSWORD=@6ZlQdHu

# MT5 Connection
MT5_RECONNECT_BASE_DELAY=1
MT5_RECONNECT_MAX_DELAY=30
MT5_RECONNECT_ATTEMPTS=5
MT5_HEARTBEAT_INTERVAL=5
```

**Setup steps**:
1. If using the pre-configured demo account (MetaQuotes-Demo, login 108028173), no action is needed — the credentials are pre-filled.
2. To use your own MT5 account:
   - Open MetaTrader 5 terminal
   - Go to File → Open an Account → Demo Account
   - Note your server, login, and trading password
   - Set a read-only password (Tools → Options → Server → Change password → enable read-only)
   - Update `MT5_SERVER`, `MT5_LOGIN`, `MT5_TRADING_PASSWORD`, and `MT5_READONLY_PASSWORD` in `.env`

**Test the connection**:
```bash
curl http://localhost:8000/api/v1/health
```
Expected response:
```json
{"status": "healthy", "timestamp": "...", "service": "trader-ai-system"}
```

Then log in and check status:
```bash
curl -X POST http://localhost:8000/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username": "admin", "password": "trader_admin_2024"}'
```
Use the returned token:
```bash
curl http://localhost:8000/api/v1/status \
  -H "Authorization: Bearer <your-token>"
```

**Admin configuration UI**: Navigate to `http://localhost:8501` and log in with `admin` / `trader_admin_2024`. The dashboard shows connection status, balance, equity, open positions, and allows mode switching and emergency stop.

---

### PostgreSQL 15 — Primary database

PostgreSQL stores all system data across 14 tables: accounts, symbols, market_ticks, market_candles, signals, trades, positions, risk_events, agent_decisions, backtest_results, strategy_configs, news_events, system_logs, and api_tokens. All records are immutable (no hard or soft deletes) with UUID primary keys and UTC timestamps.

**Source**: Built-in via `docker compose` (image: `postgres:15-alpine`). No external signup needed.

Required environment variables:
```env
POSTGRES_USER=trader
POSTGRES_PASSWORD=trader_secret_2024
POSTGRES_DB=trader_db
POSTGRES_HOST=db
POSTGRES_PORT=5432
DATABASE_URL=postgresql+asyncpg://trader:trader_secret_2024@db:5432/trader_db
```

**Setup steps**:
1. When using Docker Compose, the `db` service auto-starts and creates the database.
2. The API auto-runs Alembic migrations and seeds the demo account + symbols on first startup.
3. For external PostgreSQL, update `POSTGRES_HOST` and `DATABASE_URL` to your instance.

**Test the connection**: The API health check pings the database. Check logs:
```bash
docker logs trader-api | grep "Database"
```

---

### Redis 7.x — Cache, rate limiting, and real-time pub/sub

Redis provides: system state caching (TTL 30s), rate limiting (100 req/min per user via atomic INCR), WebSocket pub/sub for real-time ticks, signals, and agent decisions, and periodic task scheduling for the background worker.

**Source**: Built-in via `docker compose` (image: `redis:7-alpine`). No external signup needed.

Required environment variables:
```env
REDIS_HOST=redis
REDIS_PORT=6379
REDIS_PASSWORD=redis_secret_2024
REDIS_URL=redis://:redis_secret_2024@redis:6379/0
```

**Setup steps**:
1. When using Docker Compose, the `redis` service auto-starts with AOF persistence.
2. The `REDIS_PASSWORD` is used to secure the connection.
3. For external Redis, update `REDIS_HOST`, `REDIS_PORT`, and `REDIS_URL`.

**Test the connection**:
```bash
docker exec trader-redis redis-cli -a redis_secret_2024 ping
```
Expected response: `PONG`

---

### Prometheus — Metrics collection and monitoring

Prometheus scrapes the `/metrics` endpoint from the API service every 10 seconds. Custom metrics include tick latency (histogram), pipeline processing time, and system health gauges.

**Source**: Built-in via `docker compose` (image: `prom/prometheus:v2.48.0`). No external signup needed.

Required configuration (via `prometheus.yml`):
```yaml
# Already configured in prometheus.yml — targets api:8000 and dashboard:8501
```

**Setup steps**:
1. Prometheus auto-starts with Docker Compose.
2. Pre-configured scrape jobs are in `prometheus.yml`.
3. No environment variables needed beyond the defaults.

**Test the connection**:
```bash
curl http://localhost:9090/-/healthy
```
Expected response: `Prometheus is Healthy.`

Navigate to http://localhost:9090/targets to see scraped targets.

---

### Grafana — Dashboard visualization

Grafana provides visual dashboards for Prometheus metrics. Pre-configured with Prometheus as a data source.

**Source**: Built-in via `docker compose` (image: `grafana/grafana:10.2.2`). No external signup needed.

Required configuration:
```
GF_SECURITY_ADMIN_PASSWORD=grafana_admin_2024
```

**Setup steps**:
1. Grafana auto-starts with Docker Compose.
2. Default login: `admin` / `grafana_admin_2024`
3. Provisioning dashboards are in `./grafana/dashboards/` (auto-loaded).
4. Provisioning datasource (Prometheus) is in `./grafana/datasources/` (auto-loaded).

**Test the connection**:
```bash
curl http://localhost:3000/api/health
```
Expected response: `{"message": "Grafana is running"}`

Navigate to http://localhost:3000 and log in.

## Running Tests

### Unit tests
```bash
# All tests
pytest tests/ -v

# Specific test modules
pytest tests/test_blocking_conditions.py -v
pytest tests/test_risk_agent.py -v
pytest tests/test_emergency.py -v
pytest tests/test_trailing_stop.py -v
pytest tests/test_latency_monitor.py -v
```

### Integration tests
```bash
# Run with database (requires PostgreSQL running)
DATABASE_URL=postgresql+asyncpg://trader:trader_secret_2024@localhost:5432/trader_db \
pytest tests/ -v
```

### Test coverage
```bash
pytest --cov=src tests/ --cov-report=term-missing --cov-report=html
open htmlcov/index.html
```

### Coverage targets
| Module | Target |
|--------|--------|
| Risk (`src/risk/`) | ≥ 80% |
| Execution (`src/mt5/`) | ≥ 80% |
| Agents (`src/agents/`) | ≥ 80% |
| Pipeline (`src/core/`) | ≥ 80% |
| Auth (`src/api/middleware/`) | ≥ 80% |

## API Reference

### Authentication

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/api/v1/auth/login` | None | Authenticate and get JWT token (trading or readonly scope) |
| POST | `/api/v1/auth/refresh` | None | Refresh an expired access token |
| POST | `/api/v1/auth/logout` | JWT | Revoke all refresh tokens |

**Login credentials**:
- Default admin: `admin` / `trader_admin_2024` → trading scope
- MT5 trading password: `U*5aAlYr` → trading scope
- MT5 read-only password: `@6ZlQdHu` → readonly scope (monitoring only)

### System Status

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/api/v1/health` | None | Simple health check |
| GET | `/api/v1/status` | JWT | Comprehensive system status (connection, balance, equity, mode, positions, active strategies) |
| GET | `/metrics` | None | Prometheus metrics |

### Trading

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/api/v1/trading/order` | JWT (trading) | Place market order (buy/sell) |
| POST | `/api/v1/trading/modify` | JWT (trading) | Modify position SL/TP |
| POST | `/api/v1/trading/close` | JWT (trading) | Close a specific position |
| POST | `/api/v1/trading/emergency` | JWT (trading) | Emergency stop: close all positions, block new orders, switch to emergency mode |
| GET | `/api/v1/trading/positions` | JWT (any) | Get all open positions |
| GET | `/api/v1/trading/mode/{mode}` | JWT (trading) | Set operation mode (demo, paper_trading, semiautomatic, automatic, emergency, paused) |

**Mode transitions**: `demo ↔ paper_trading ↔ semiautomatic ↔ automatic` ... `→ emergency` ... `→ paused`

### WebSocket

| Path | Auth | Description |
|------|------|-------------|
| `/ws/dashboard?token={jwt}` | JWT (query param) | Real-time dashboard updates every 100ms: prices (bid/ask/spread), positions, signals, agent decisions, connection state, alerts |

### API Documentation

Interactive docs available at:
- **Swagger UI**: http://localhost:8000/api/v1/docs
- **ReDoc**: http://localhost:8000/api/v1/redoc

### Rate Limiting

- **Limit**: 100 requests per minute per user
- **Response on exceed**: HTTP 429 with `Retry-After` header
- **Headers**: `X-RateLimit-Limit`, `X-RateLimit-Remaining`, `X-RateLimit-Reset`

## Deployment

### Docker (recommended for production)

```bash
# Build and start all services
docker compose up --build -d

# View logs
docker compose logs -f api
docker compose logs -f dashboard
docker compose logs -f worker

# Stop everything
docker compose down

# Stop and remove volumes (caution: deletes DB data)
docker compose down -v
```

### Production considerations

For a production VPS deployment (self-hosted, high availability):

```bash
# Use a production .env with strong secrets
cp .env.example .env
# Edit: JWT_SECRET, POSTGRES_PASSWORD, REDIS_PASSWORD, GF_SECURITY_ADMIN_PASSWORD

# Start
docker compose up -d

# Set up PostgreSQL backups (cron job example)
# 0 3 * * * docker exec trader-db pg_dump -U trader trader_db > /backups/trader_$(date +\%Y\%m\%d).sql
```

### Environment checklist before deploying
- [ ] All ✅ Required environment variables set in `.env`
- [ ] `JWT_SECRET` changed from default to a strong, unique value
- [ ] `POSTGRES_PASSWORD` changed from default
- [ ] `REDIS_PASSWORD` changed from default
- [ ] `GF_SECURITY_ADMIN_PASSWORD` changed from default
- [ ] MT5 credentials verified by logging into the system and checking `/api/v1/status`
- [ ] Database migrations have been run (auto-run on startup via Alembic)
- [ ] SSL/TLS configured (use a reverse proxy like Nginx/Caddy/Traefik)
- [ ] Docker volumes are backed up regularly
- [ ] Prometheus and Grafana are accessible and dashboards are working
- [ ] Worker service is running and generating reports

### Health check

```json
GET /api/v1/health
{
  "status": "healthy",
  "timestamp": "2026-06-08T12:00:00+00:00",
  "service": "trader-ai-system"
}
```

```json
GET /api/v1/status  (authenticated)
{
  "mt5_connected": true,
  "server": "MetaQuotes-Demo",
  "login": 108028173,
  "mode": "demo",
  "balance": 100000.0,
  "equity": 100000.0,
  "margin": 0.0,
  "free_margin": 100000.0,
  "daily_drawdown_pct": 0.0,
  "weekly_drawdown_pct": 0.0,
  "open_positions": 0,
  "daily_pnl": 0.0,
  "last_tick_timestamp": "...",
  "active_strategies": [...],
  "timestamp": "..."
}
```
