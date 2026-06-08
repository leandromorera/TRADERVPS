"""Shared test fixtures and configuration."""

import asyncio
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import AsyncGenerator, Generator
from unittest.mock import Mock, AsyncMock, patch

import pytest
import pytest_asyncio

# Use aiosqlite for in-memory testing
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.pool import NullPool

from src.db.database import Base
from src.db.models import (
    Account, Symbol, StrategyConfig, Signal, Trade, Position,
    RiskEvent, AgentDecision, BacktestResult, NewsEvent, SystemLog, ApiToken,
)
from src.core.mode_manager import ModeManager, OperationMode
from src.config import settings


@pytest.fixture(scope="session")
def event_loop():
    """Create event loop for async tests."""
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


@pytest_asyncio.fixture
async def db_session() -> AsyncGenerator[AsyncSession, None]:
    """Create an in-memory SQLite database for testing."""
    engine = create_async_engine(
        "sqlite+aiosqlite://",
        connect_args={"check_same_thread": False},
        poolclass=NullPool,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with session_factory() as session:
        yield session

    await engine.dispose()


@pytest_asyncio.fixture
async def seeded_db_session(db_session) -> AsyncSession:
    """Create a session with seeded demo data."""
    session = db_session

    # Create default account
    account = Account(
        id=uuid.uuid4(),
        broker="MetaQuotes Ltd.",
        server="MetaQuotes-Demo",
        login=108028173,
        account_type="demo",
        balance=Decimal("100000.00"),
        equity=Decimal("100000.00"),
        margin=Decimal("0.00"),
        free_margin=Decimal("100000.00"),
        currency="USD",
        account_type_detail="Forex Netting",
        risk_per_trade=Decimal("1.0"),
        max_daily_loss=Decimal("5.0"),
        max_weekly_loss=Decimal("10.0"),
        trading_password="U*5aAlYr",
        readonly_password="@6ZlQdHu",
    )
    session.add(account)

    # Create symbols
    symbols = {}
    for name, digits, pip_val, spread_avg, spread_max in [
        ("EURUSD", 5, Decimal("0.00001"), Decimal("0.00010"), Decimal("30")),
        ("GBPUSD", 5, Decimal("0.00001"), Decimal("0.00012"), Decimal("35")),
        ("USDJPY", 3, Decimal("0.001"), Decimal("0.002"), Decimal("30")),
        ("XAUUSD", 2, Decimal("0.01"), Decimal("0.05"), Decimal("80")),
        ("USDMXN", 4, Decimal("0.0001"), Decimal("0.005"), Decimal("150")),
    ]:
        sym = Symbol(
            id=uuid.uuid4(),
            name=name,
            digits=digits,
            spread_current=spread_avg,
            spread_average=spread_avg,
            spread_max_allowed=spread_max,
            min_lot=Decimal("0.01"),
            max_lot=Decimal("100.0"),
            lot_step=Decimal("0.01"),
            pip_value=pip_val,
            is_active=True,
        )
        session.add(sym)
        symbols[name] = sym

    await session.flush()
    return session, account, symbols


@pytest.fixture
def mode_manager():
    """Create a ModeManager instance."""
    return ModeManager()


@pytest.fixture
def mock_system_state():
    """Create a mock system state provider."""
    mock = AsyncMock()
    mock.is_mt5_connected.return_value = True
    mock.get_spread_info.return_value = {"current": 10, "max_allowed": 50}
    mock.get_drawdown_info.return_value = {"current_drawdown_pct": 0, "max_drawdown_pct": 20}
    mock.get_daily_loss_info.return_value = {"current_loss_pct": 0, "max_daily_loss_pct": 5}
    mock.get_weekly_loss_info.return_value = {"current_loss_pct": 0, "max_weekly_loss_pct": 10}
    mock.get_news_block_for_symbol.return_value = None
    mock.get_risk_limits.return_value = {"max_lot_for_risk": None, "balance": 100000, "risk_per_trade_pct": 1.0}
    mock.get_current_mode.return_value = "demo"
    mock.is_strategy_backtested.return_value = True
    mock.get_liquidity_info.return_value = {"is_liquid": True}
    return mock
