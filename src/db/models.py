"""SQLAlchemy ORM models for all 14 entities."""

import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional, List
from sqlalchemy import (
    Column, String, Integer, BigInteger, Boolean, Numeric, Text,
    DateTime, ForeignKey, UniqueConstraint, Index, Enum as SAEnum,
    JSON, CheckConstraint,
)
from sqlalchemy.orm import relationship, Mapped, mapped_column
from sqlalchemy.dialects.postgresql import UUID, JSONB, ARRAY, TIMESTAMP as _PG_TIMESTAMP
TIMESTAMPTZ = _PG_TIMESTAMP(timezone=True)
from src.db.database import Base


def utcnow():
    return datetime.now(timezone.utc)


def new_uuid():
    return str(uuid.uuid4())


class Account(Base):
    __tablename__ = "accounts"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    broker = Column(String(100), default="MetaQuotes Ltd.")
    server = Column(String(255), default="MetaQuotes-Demo")
    login = Column(Integer, default=108028173)
    account_type = Column(String(20), CheckConstraint("account_type IN ('demo', 'real')"), default="demo")
    balance = Column(Numeric(18, 8), default=100000.00)
    equity = Column(Numeric(18, 8), nullable=True)
    margin = Column(Numeric(18, 8), nullable=True)
    free_margin = Column(Numeric(18, 8), nullable=True)
    currency = Column(String(10), default="USD")
    account_type_detail = Column(String(50), default="Forex Netting")
    risk_per_trade = Column(Numeric(5, 2), default=1.0)
    max_daily_loss = Column(Numeric(5, 2), default=5.0)
    max_weekly_loss = Column(Numeric(5, 2), default=10.0)
    max_positions_open = Column(Integer, default=10)
    max_positions_per_day = Column(Integer, default=20)
    trading_password = Column(String(255))
    readonly_password = Column(String(255))
    jwt_secret = Column(String(255))
    created_at = Column(TIMESTAMPTZ, default=utcnow)
    updated_at = Column(TIMESTAMPTZ, default=utcnow, onupdate=utcnow)

    trades = relationship("Trade", back_populates="account")
    api_tokens = relationship("ApiToken", back_populates="account")


class Symbol(Base):
    __tablename__ = "symbols"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String(20), unique=True, nullable=False)
    digits = Column(Integer, nullable=False)
    spread_current = Column(Numeric(10, 5), default=0)
    spread_average = Column(Numeric(10, 5), default=0)
    spread_max_allowed = Column(Numeric(10, 5), default=50)
    min_lot = Column(Numeric(10, 5), default=0.01)
    max_lot = Column(Numeric(10, 5), default=100.0)
    lot_step = Column(Numeric(10, 5), default=0.01)
    pip_value = Column(Numeric(18, 8), default=0.0001)
    margin_required = Column(Numeric(18, 8), default=0)
    max_exposure = Column(Numeric(18, 8), default=100000.0)
    is_active = Column(Boolean, default=True)

    ticks = relationship("MarketTick", back_populates="symbol")
    candles = relationship("MarketCandle", back_populates="symbol")
    signals = relationship("Signal", back_populates="symbol")
    trades = relationship("Trade", back_populates="symbol")
    positions = relationship("Position", back_populates="symbol")
    backtest_results = relationship("BacktestResult", back_populates="symbol")


class MarketTick(Base):
    __tablename__ = "market_ticks"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    symbol_id = Column(UUID(as_uuid=True), ForeignKey("symbols.id"), nullable=False)
    bid = Column(Numeric(18, 8), nullable=False)
    ask = Column(Numeric(18, 8), nullable=False)
    spread = Column(Numeric(10, 5), nullable=False)
    volume = Column(Numeric(18, 2), nullable=False)
    tick_timestamp = Column(TIMESTAMPTZ, nullable=False)
    received_at = Column(TIMESTAMPTZ, default=utcnow)

    symbol = relationship("Symbol", back_populates="ticks")

    __table_args__ = (
        Index("ix_market_ticks_symbol_timestamp", "symbol_id", "tick_timestamp"),
    )


class MarketCandle(Base):
    __tablename__ = "market_candles"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    symbol_id = Column(UUID(as_uuid=True), ForeignKey("symbols.id"), nullable=False)
    timeframe = Column(String(5), CheckConstraint("timeframe IN ('M1','M5','M15','H1','H4','D1')"), nullable=False)
    open = Column(Numeric(18, 8), nullable=False)
    high = Column(Numeric(18, 8), nullable=False)
    low = Column(Numeric(18, 8), nullable=False)
    close = Column(Numeric(18, 8), nullable=False)
    volume = Column(Numeric(18, 2), nullable=False)
    spread_avg = Column(Numeric(10, 5), nullable=True)
    open_time = Column(TIMESTAMPTZ, nullable=False)
    close_time = Column(TIMESTAMPTZ, nullable=False)

    symbol = relationship("Symbol", back_populates="candles")

    __table_args__ = (
        UniqueConstraint("symbol_id", "timeframe", "open_time", name="uq_candle_symbol_tf_time"),
    )


class StrategyConfig(Base):
    __tablename__ = "strategy_configs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String(100), nullable=False)
    description = Column(Text, nullable=True)
    type = Column(String(50), nullable=False)
    parameters = Column(JSONB, default=dict)
    filters = Column(JSONB, default=dict)
    priority = Column(Integer, default=0)
    symbols = Column(ARRAY(String), default=list)
    timeframes = Column(ARRAY(String), default=list)
    is_active = Column(Boolean, default=True)
    is_backtested = Column(Boolean, default=False)
    backtest_id = Column(UUID(as_uuid=True), ForeignKey("backtest_results.id"), nullable=True)
    created_at = Column(TIMESTAMPTZ, default=utcnow)
    updated_at = Column(TIMESTAMPTZ, default=utcnow, onupdate=utcnow)

    signals = relationship("Signal", back_populates="strategy")
    backtest_results = relationship("BacktestResult", back_populates="strategy", foreign_keys="BacktestResult.strategy_id")


class Signal(Base):
    __tablename__ = "signals"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    strategy_id = Column(UUID(as_uuid=True), ForeignKey("strategy_configs.id"), nullable=False)
    symbol_id = Column(UUID(as_uuid=True), ForeignKey("symbols.id"), nullable=False)
    direction = Column(String(4), CheckConstraint("direction IN ('buy', 'sell')"), nullable=False)
    entry_price = Column(Numeric(18, 8), nullable=False)
    sl = Column(Numeric(18, 8), nullable=True)
    tp = Column(Numeric(18, 8), nullable=True)
    lot_size = Column(Numeric(18, 8), nullable=False)
    signal_timestamp = Column(TIMESTAMPTZ, default=utcnow)
    status = Column(String(20), default="pending")
    validation_result = Column(JSONB, default=dict)
    expires_at = Column(TIMESTAMPTZ, nullable=True)

    strategy = relationship("StrategyConfig", back_populates="signals")
    symbol = relationship("Symbol", back_populates="signals")
    trades = relationship("Trade", back_populates="signal")
    agent_decisions = relationship("AgentDecision", back_populates="signal")

    __table_args__ = (
        Index("ix_signals_symbol_status", "symbol_id", "status"),
    )


class Trade(Base):
    __tablename__ = "trades"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    signal_id = Column(UUID(as_uuid=True), ForeignKey("signals.id"), nullable=True)
    account_id = Column(UUID(as_uuid=True), ForeignKey("accounts.id"), nullable=False)
    symbol_id = Column(UUID(as_uuid=True), ForeignKey("symbols.id"), nullable=False)
    mt5_ticket = Column(BigInteger, unique=True, nullable=True)
    direction = Column(String(4), nullable=False)
    volume = Column(Numeric(18, 8), nullable=False)
    open_price = Column(Numeric(18, 8), nullable=False)
    close_price = Column(Numeric(18, 8), nullable=True)
    sl = Column(Numeric(18, 8), nullable=True)
    tp = Column(Numeric(18, 8), nullable=True)
    trailing_stop = Column(Numeric(18, 8), nullable=True)
    commission = Column(Numeric(18, 8), default=0)
    swap = Column(Numeric(18, 8), default=0)
    profit = Column(Numeric(18, 8), nullable=True)
    open_time = Column(TIMESTAMPTZ, default=utcnow)
    close_time = Column(TIMESTAMPTZ, nullable=True)
    status = Column(String(10), default="open")
    close_reason = Column(String(50), nullable=True)

    signal = relationship("Signal", back_populates="trades")
    account = relationship("Account", back_populates="trades")
    symbol = relationship("Symbol", back_populates="trades")
    position = relationship("Position", uselist=False, back_populates="trade")


class Position(Base):
    __tablename__ = "positions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    trade_id = Column(UUID(as_uuid=True), ForeignKey("trades.id"), nullable=False, unique=True)
    symbol_id = Column(UUID(as_uuid=True), ForeignKey("symbols.id"), nullable=False)
    mt5_position = Column(BigInteger, unique=True, nullable=True)
    direction = Column(String(4), nullable=False)
    volume = Column(Numeric(18, 8), nullable=False)
    open_price = Column(Numeric(18, 8), nullable=False)
    current_price = Column(Numeric(18, 8), nullable=True)
    sl = Column(Numeric(18, 8), nullable=True)
    tp = Column(Numeric(18, 8), nullable=True)
    trailing_stop_current = Column(Numeric(18, 8), nullable=True)
    profit_current = Column(Numeric(18, 8), nullable=True)
    open_time = Column(TIMESTAMPTZ, default=utcnow)
    last_update = Column(TIMESTAMPTZ, default=utcnow, onupdate=utcnow)

    trade = relationship("Trade", back_populates="position")
    symbol = relationship("Symbol", back_populates="positions")


class RiskEvent(Base):
    __tablename__ = "risk_events"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    event_type = Column(
        String(30),
        CheckConstraint("event_type IN ('drawdown_limit','spread_limit','daily_loss','weekly_loss','max_positions','exposure_limit','emergency_stop','low_liquidity','news_block','auth_failure')"),
        nullable=False,
    )
    severity = Column(String(10), CheckConstraint("severity IN ('info','warning','critical')"), nullable=False)
    description = Column(Text, nullable=True)
    metadata_ = Column("metadata", JSONB, default=dict)
    created_at = Column(TIMESTAMPTZ, default=utcnow)

    __table_args__ = (
        Index("ix_risk_events_severity", "severity"),
    )


class AgentDecision(Base):
    __tablename__ = "agent_decisions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    agent_type = Column(
        String(20),
        CheckConstraint("agent_type IN ('analyst','risk','news','backtesting','supervisor','reporter')"),
        nullable=False,
    )
    signal_id = Column(UUID(as_uuid=True), ForeignKey("signals.id"), nullable=True)
    decision = Column(
        String(20),
        CheckConstraint("decision IN ('approved','rejected','blocked','pending')"),
        nullable=False,
    )
    reason = Column(Text, nullable=True)
    confidence_score = Column(Numeric(5, 2), nullable=True)
    severity = Column(
        String(10),
        CheckConstraint("severity IN ('info','warning','critical')"),
        default="info",
        nullable=False,
    )
    metadata_ = Column("metadata", JSONB, default=dict)
    created_at = Column(TIMESTAMPTZ, default=utcnow)

    signal = relationship("Signal", back_populates="agent_decisions")

    __table_args__ = (
        Index("ix_agent_decisions_agent_signal", "agent_type", "signal_id"),
    )


class BacktestResult(Base):
    __tablename__ = "backtest_results"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    strategy_id = Column(UUID(as_uuid=True), ForeignKey("strategy_configs.id"), nullable=False)
    symbol_id = Column(UUID(as_uuid=True), ForeignKey("symbols.id"), nullable=False)
    timeframe = Column(String(5), nullable=False)
    date_from = Column(TIMESTAMPTZ, nullable=False)
    date_to = Column(TIMESTAMPTZ, nullable=False)
    total_trades = Column(Integer, default=0)
    win_rate = Column(Numeric(5, 2), default=0)
    profit_factor = Column(Numeric(10, 2), default=0)
    sharpe_ratio = Column(Numeric(10, 4), default=0)
    max_drawdown = Column(Numeric(5, 2), default=0)
    total_pnl = Column(Numeric(18, 8), default=0)
    avg_profit = Column(Numeric(18, 8), default=0)
    avg_loss = Column(Numeric(18, 8), default=0)
    max_consecutive_losses = Column(Integer, default=0)
    results_by_symbol = Column(JSONB, default=dict)
    results_by_timeframe = Column(JSONB, default=dict)
    results_detail = Column(JSONB, default=dict)
    created_at = Column(TIMESTAMPTZ, default=utcnow)

    strategy = relationship("StrategyConfig", back_populates="backtest_results", foreign_keys=[strategy_id])
    symbol = relationship("Symbol", back_populates="backtest_results")


class NewsEvent(Base):
    __tablename__ = "news_events"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    title = Column(String(255), nullable=False)
    impact_level = Column(String(2), CheckConstraint("impact_level IN ('T1','T2','T3')"), nullable=False)
    currency = Column(String(10), nullable=True)
    event_time = Column(TIMESTAMPTZ, nullable=False)
    actual = Column(Numeric(18, 2), nullable=True)
    forecast = Column(Numeric(18, 2), nullable=True)
    previous = Column(Numeric(18, 2), nullable=True)
    description = Column(Text, nullable=True)
    is_scheduled = Column(Boolean, default=True)
    created_at = Column(TIMESTAMPTZ, default=utcnow)

    __table_args__ = (
        Index("ix_news_events_time_impact", "event_time", "impact_level"),
    )


class SystemLog(Base):
    __tablename__ = "system_logs"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    level = Column(String(10), CheckConstraint("level IN ('DEBUG','INFO','WARN','ERROR','FATAL')"), nullable=False)
    module = Column(String(100), nullable=False)
    message = Column(Text, nullable=False)
    metadata_ = Column("metadata", JSONB, default=dict)
    trace = Column(Text, nullable=True)
    created_at = Column(TIMESTAMPTZ, default=utcnow)

    __table_args__ = (
        Index("ix_system_logs_level_module", "level", "module"),
    )


class ApiToken(Base):
    __tablename__ = "api_tokens"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    account_id = Column(UUID(as_uuid=True), ForeignKey("accounts.id"), nullable=False)
    token_hash = Column(String(255), nullable=False)
    token_type = Column(String(10), CheckConstraint("token_type IN ('access','refresh')"), nullable=False)
    expires_at = Column(TIMESTAMPTZ, nullable=False)
    is_revoked = Column(Boolean, default=False)
    created_at = Column(TIMESTAMPTZ, default=utcnow)

    account = relationship("Account", back_populates="api_tokens")

    __table_args__ = (
        Index("ix_api_tokens_account", "account_id", "is_revoked"),
    )
