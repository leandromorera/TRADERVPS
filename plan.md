# Technical Implementation Plan

## Architecture Overview

Monolito modular con separación por dominios:

```
trader/
├── src/
│   ├── api/              # FastAPI routes, websockets
│   ├── agents/           # 6 AI agent modules
│   ├── core/             # Main pipeline, system state
│   ├── db/               # Models, migrations, repositories
│   ├── mt5/              # MetaTrader 5 connector
│   ├── risk/             # Risk management engine
│   ├── strategies/       # Trading strategies
│   ├── backtesting/      # Backtesting engine
│   ├── reporting/        # Report generation
│   └── dashboard/        # Streamlit dashboard
├── tests/
├── Dockerfile
├── docker-compose.yml
└── requirements.txt
```

## Tech Stack

- Python 3.11+
- FastAPI 0.104+
- SQLAlchemy 2.0+ with async
- Alembic for migrations
- PostgreSQL 15+
- Redis 7.x (redis-py 5.0+)
- MetaTrader5 Python package
- Streamlit 1.28+
- WebSockets (fastapi WebSocket)
- Pandas, NumPy for calculations
- python-dotenv
- pytest, pytest-asyncio, pytest-cov
- Docker + docker-compose

## Implementation Order (Tasks)

1. Project structure & config
2. Database models & migrations
3. MT5 connector module
4. Strategy engine (EMA crossover + RSI + ATR)
5. Agent system (6 agents)
6. Risk management module
7. Validation pipeline (3-layer)
8. Backtesting engine
9. FastAPI REST endpoints & WebSocket
10. Streamlit dashboard
11. Docker deployment
12. Tests & edge case handlers
