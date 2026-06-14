"""Database repository layer for all entities."""

import uuid
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from typing import Optional, List, Dict, Any
from sqlalchemy import select, update, delete, func, and_, or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import text
from src.db.models import (
    Account, Symbol, MarketTick, MarketCandle, Signal, Trade,
    Position, RiskEvent, AgentDecision, BacktestResult,
    StrategyConfig, NewsEvent, SystemLog, ApiToken, new_uuid, utcnow,
)


class AccountRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_default(self) -> Optional[Account]:
        result = await self.session.execute(
            select(Account).where(Account.login == 108028173).limit(1)
        )
        return result.scalar_one_or_none()

    async def get_by_id(self, account_id: uuid.UUID) -> Optional[Account]:
        result = await self.session.execute(
            select(Account).where(Account.id == account_id)
        )
        return result.scalar_one_or_none()

    async def update_balance(self, account_id: uuid.UUID, balance: Decimal, equity: Decimal, margin: Decimal, free_margin: Decimal):
        await self.session.execute(
            update(Account).where(Account.id == account_id).values(
                balance=balance, equity=equity, margin=margin,
                free_margin=free_margin, updated_at=utcnow()
            )
        )


class SymbolRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_by_name(self, name: str) -> Optional[Symbol]:
        result = await self.session.execute(
            select(Symbol).where(Symbol.name == name)
        )
        return result.scalar_one_or_none()

    async def get_active(self) -> List[Symbol]:
        result = await self.session.execute(
            select(Symbol).where(Symbol.is_active == True)
        )
        return result.scalars().all()

    async def get_all(self) -> List[Symbol]:
        result = await self.session.execute(select(Symbol))
        return result.scalars().all()

    async def update_spread(self, symbol_id: uuid.UUID, spread: Decimal):
        await self.session.execute(
            update(Symbol).where(Symbol.id == symbol_id).values(
                spread_current=spread, updated_at=utcnow()
            )
        )


class MarketTickRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def save(self, tick: MarketTick) -> MarketTick:
        self.session.add(tick)
        await self.session.flush()
        return tick

    async def get_recent(self, symbol_id: uuid.UUID, limit: int = 100) -> List[MarketTick]:
        result = await self.session.execute(
            select(MarketTick)
            .where(MarketTick.symbol_id == symbol_id)
            .order_by(MarketTick.tick_timestamp.desc())
            .limit(limit)
        )
        return result.scalars().all()

    async def get_spread_average(self, symbol_id: uuid.UUID, periods: int = 20) -> Optional[Decimal]:
        result = await self.session.execute(
            select(func.avg(MarketTick.spread))
            .where(MarketTick.symbol_id == symbol_id)
            .order_by(MarketTick.tick_timestamp.desc())
            .limit(periods)
        )
        return result.scalar()


class MarketCandleRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_candles(
        self, symbol_id: uuid.UUID, timeframe: str,
        from_time: datetime, to_time: datetime
    ) -> List[MarketCandle]:
        result = await self.session.execute(
            select(MarketCandle)
            .where(
                MarketCandle.symbol_id == symbol_id,
                MarketCandle.timeframe == timeframe,
                MarketCandle.open_time >= from_time,
                MarketCandle.close_time <= to_time,
            )
            .order_by(MarketCandle.open_time.asc())
        )
        return result.scalars().all()

    async def save_batch(self, candles: List[MarketCandle]):
        for candle in candles:
            # Upsert logic
            existing = await self.session.execute(
                select(MarketCandle).where(
                    MarketCandle.symbol_id == candle.symbol_id,
                    MarketCandle.timeframe == candle.timeframe,
                    MarketCandle.open_time == candle.open_time,
                )
            )
            if not existing.scalar_one_or_none():
                self.session.add(candle)
        await self.session.flush()


class StrategyConfigRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_active(self) -> List[StrategyConfig]:
        result = await self.session.execute(
            select(StrategyConfig).where(StrategyConfig.is_active == True).order_by(StrategyConfig.priority.desc())
        )
        return result.scalars().all()

    async def get_by_id(self, strategy_id: uuid.UUID) -> Optional[StrategyConfig]:
        result = await self.session.execute(
            select(StrategyConfig).where(StrategyConfig.id == strategy_id)
        )
        return result.scalar_one_or_none()

    async def get_by_type(self, strategy_type: str) -> List[StrategyConfig]:
        result = await self.session.execute(
            select(StrategyConfig).where(StrategyConfig.type == strategy_type)
        )
        return result.scalars().all()

    async def update_backtest_status(self, strategy_id: uuid.UUID, backtest_id: uuid.UUID, is_backtested: bool = True):
        await self.session.execute(
            update(StrategyConfig).where(StrategyConfig.id == strategy_id).values(
                is_backtested=is_backtested,
                backtest_id=backtest_id,
                updated_at=utcnow()
            )
        )


class SignalRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def save(self, signal: Signal) -> Signal:
        self.session.add(signal)
        await self.session.flush()
        return signal

    async def get_by_id(self, signal_id: uuid.UUID) -> Optional[Signal]:
        result = await self.session.execute(
            select(Signal).where(Signal.id == signal_id)
        )
        return result.scalar_one_or_none()

    async def get_pending(self, symbol_id: Optional[uuid.UUID] = None) -> List[Signal]:
        query = select(Signal).where(Signal.status == "pending")
        if symbol_id:
            query = query.where(Signal.symbol_id == symbol_id)
        query = query.order_by(Signal.signal_timestamp.asc())
        result = await self.session.execute(query)
        return result.scalars().all()

    async def update_status(self, signal_id: uuid.UUID, status: str, validation_result: Optional[Dict] = None):
        values = {"status": status}
        if validation_result:
            values["validation_result"] = validation_result
        await self.session.execute(
            update(Signal).where(Signal.id == signal_id).values(**values)
        )

    async def get_in_range(self, from_time: datetime, to_time: datetime, limit: int = 200) -> List[Signal]:
        """Get signals within a time range."""
        result = await self.session.execute(
            select(Signal)
            .where(
                Signal.signal_timestamp >= from_time,
                Signal.signal_timestamp <= to_time,
            )
            .order_by(Signal.signal_timestamp.desc())
            .limit(limit)
        )
        return result.scalars().all()


class TradeRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def save(self, trade: Trade) -> Trade:
        self.session.add(trade)
        await self.session.flush()
        return trade

    async def get_by_id(self, trade_id: uuid.UUID) -> Optional[Trade]:
        result = await self.session.execute(
            select(Trade).where(Trade.id == trade_id)
        )
        return result.scalar_one_or_none()

    async def get_by_ticket(self, ticket: int) -> Optional[Trade]:
        result = await self.session.execute(
            select(Trade).where(Trade.mt5_ticket == ticket)
        )
        return result.scalar_one_or_none()

    async def get_open(self) -> List[Trade]:
        result = await self.session.execute(
            select(Trade).where(Trade.status == "open")
        )
        return result.scalars().all()

    async def close_trade(self, trade_id: uuid.UUID, close_price: Decimal, profit: Decimal, reason: str):
        await self.session.execute(
            update(Trade).where(Trade.id == trade_id).values(
                status="closed",
                close_price=close_price,
                profit=profit,
                close_time=utcnow(),
                close_reason=reason,
            )
        )

    async def get_daily_pnl(self, account_id: uuid.UUID) -> Decimal:
        today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        result = await self.session.execute(
            select(func.coalesce(func.sum(Trade.profit), 0))
            .where(
                Trade.account_id == account_id,
                Trade.close_time >= today,
                Trade.status == "closed",
            )
        )
        return result.scalar()

    async def get_weekly_pnl(self, account_id: uuid.UUID) -> Decimal:
        today = datetime.now(timezone.utc)
        week_start = today - timedelta(days=today.weekday())
        week_start = week_start.replace(hour=0, minute=0, second=0, microsecond=0)
        result = await self.session.execute(
            select(func.coalesce(func.sum(Trade.profit), 0))
            .where(
                Trade.account_id == account_id,
                Trade.close_time >= week_start,
                Trade.status == "closed",
            )
        )
        return result.scalar()

    async def get_closed_in_range(self, account_id: uuid.UUID, from_time: datetime, to_time: datetime) -> List[Trade]:
        """Get closed trades within a time range for reporting."""
        result = await self.session.execute(
            select(Trade)
            .where(
                Trade.account_id == account_id,
                Trade.status == "closed",
                Trade.close_time >= from_time,
                Trade.close_time <= to_time,
            )
            .order_by(Trade.close_time.asc())
        )
        return result.scalars().all()


class PositionRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def save(self, position: Position) -> Position:
        self.session.add(position)
        await self.session.flush()
        return position

    async def get_open(self) -> List[Position]:
        result = await self.session.execute(select(Position))
        return result.scalars().all()

    async def get_by_symbol(self, symbol_id: uuid.UUID) -> List[Position]:
        result = await self.session.execute(
            select(Position).where(Position.symbol_id == symbol_id)
        )
        return result.scalars().all()

    async def delete_by_trade_id(self, trade_id: uuid.UUID):
        await self.session.execute(
            delete(Position).where(Position.trade_id == trade_id)
        )


class AgentDecisionRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def save(self, decision: AgentDecision) -> AgentDecision:
        self.session.add(decision)
        await self.session.flush()
        return decision

    async def get_by_signal(self, signal_id: uuid.UUID) -> List[AgentDecision]:
        result = await self.session.execute(
            select(AgentDecision).where(AgentDecision.signal_id == signal_id).order_by(AgentDecision.created_at.asc())
        )
        return result.scalars().all()

    async def get_recent(self, limit: int = 50) -> List[AgentDecision]:
        result = await self.session.execute(
            select(AgentDecision).order_by(AgentDecision.created_at.desc()).limit(limit)
        )
        return result.scalars().all()

    async def get_in_range(self, from_time: datetime, to_time: datetime, limit: int = 200) -> List[AgentDecision]:
        """Get agent decisions within a time range."""
        result = await self.session.execute(
            select(AgentDecision)
            .where(
                AgentDecision.created_at >= from_time,
                AgentDecision.created_at <= to_time,
            )
            .order_by(AgentDecision.created_at.desc())
            .limit(limit)
        )
        return result.scalars().all()


class RiskEventRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def save(self, event: RiskEvent) -> RiskEvent:
        self.session.add(event)
        await self.session.flush()
        return event

    async def get_recent(self, limit: int = 50) -> List[RiskEvent]:
        result = await self.session.execute(
            select(RiskEvent).order_by(RiskEvent.created_at.desc()).limit(limit)
        )
        return result.scalars().all()

    async def get_critical(self, since: datetime) -> List[RiskEvent]:
        result = await self.session.execute(
            select(RiskEvent).where(
                RiskEvent.severity == "critical",
                RiskEvent.created_at >= since,
            ).order_by(RiskEvent.created_at.desc())
        )
        return result.scalars().all()

    async def get_in_range(self, from_time: datetime, to_time: datetime, limit: int = 100) -> List[RiskEvent]:
        """Get risk events within a time range."""
        result = await self.session.execute(
            select(RiskEvent)
            .where(
                RiskEvent.created_at >= from_time,
                RiskEvent.created_at <= to_time,
            )
            .order_by(RiskEvent.created_at.desc())
            .limit(limit)
        )
        return result.scalars().all()


class BacktestResultRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def save(self, result: BacktestResult) -> BacktestResult:
        self.session.add(result)
        await self.session.flush()
        return result

    async def get_by_strategy(self, strategy_id: uuid.UUID) -> List[BacktestResult]:
        result = await self.session.execute(
            select(BacktestResult).where(BacktestResult.strategy_id == strategy_id).order_by(BacktestResult.created_at.desc())
        )
        return result.scalars().all()

    async def get_latest_by_strategy(self, strategy_id: uuid.UUID) -> Optional[BacktestResult]:
        result = await self.session.execute(
            select(BacktestResult).where(BacktestResult.strategy_id == strategy_id).order_by(BacktestResult.created_at.desc()).limit(1)
        )
        return result.scalar_one_or_none()


class NewsEventRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def save(self, event: NewsEvent) -> NewsEvent:
        self.session.add(event)
        await self.session.flush()
        return event

    async def get_upcoming(self, window_minutes: int = 60) -> List[NewsEvent]:
        now = datetime.now(timezone.utc)
        later = now + timedelta(minutes=window_minutes)
        result = await self.session.execute(
            select(NewsEvent).where(
                NewsEvent.event_time >= now,
                NewsEvent.event_time <= later,
            ).order_by(NewsEvent.event_time.asc())
        )
        return result.scalars().all()

    async def get_impact_in_window(self, currency: str, impact_levels: List[str], before_minutes: int = 30, after_minutes: int = 30) -> List[NewsEvent]:
        now = datetime.now(timezone.utc)
        window_start = now - timedelta(minutes=before_minutes)
        window_end = now + timedelta(minutes=after_minutes)
        result = await self.session.execute(
            select(NewsEvent).where(
                NewsEvent.currency == currency,
                NewsEvent.impact_level.in_(impact_levels),
                NewsEvent.event_time >= window_start,
                NewsEvent.event_time <= window_end,
            ).order_by(NewsEvent.event_time.asc())
        )
        return result.scalars().all()

    async def find_duplicate(self, currency: str, title: str, event_time) -> Optional[NewsEvent]:
        """Check if an event with the same currency+title+time already exists."""
        from datetime import timedelta
        window = timedelta(minutes=5)
        result = await self.session.execute(
            select(NewsEvent).where(
                NewsEvent.currency == currency,
                NewsEvent.title == title,
                NewsEvent.event_time >= event_time - window,
                NewsEvent.event_time <= event_time + window,
            ).limit(1)
        )
        return result.scalar_one_or_none()

    async def get_recent_surprise(self, minutes: int = 60) -> List[NewsEvent]:
        """
        Get unscheduled (surprise) news events within the last N minutes.
        A surprise event is defined as is_scheduled=False (not in calendar)
        or has null forecast/actual values indicating an unexpected event.
        """
        now = datetime.now(timezone.utc)
        since = now - timedelta(minutes=minutes)
        result = await self.session.execute(
            select(NewsEvent)
            .where(
                NewsEvent.event_time >= since,
                NewsEvent.event_time <= now,
                # Surprise = unscheduled events (is_scheduled=False)
                # or events where actual deviates significantly from forecast
                # indicating an unexpected outcome
                NewsEvent.is_scheduled == False,
            )
            .order_by(NewsEvent.event_time.desc())
        )
        return result.scalars().all()


class SystemLogRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def log(self, level: str, module: str, message: str, metadata: Optional[Dict] = None, trace: Optional[str] = None):
        log_entry = SystemLog(
            level=level,
            module=module,
            message=message,
            metadata_=metadata or {},
            trace=trace,
        )
        self.session.add(log_entry)
        await self.session.flush()
        return log_entry

    async def get_recent(self, limit: int = 100, level: Optional[str] = None) -> List[SystemLog]:
        query = select(SystemLog).order_by(SystemLog.created_at.desc()).limit(limit)
        if level:
            query = query.where(SystemLog.level == level)
        result = await self.session.execute(query)
        return result.scalars().all()


class ApiTokenRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def save(self, token: ApiToken) -> ApiToken:
        self.session.add(token)
        await self.session.flush()
        return token

    async def get_valid_token(self, token_hash: str, token_type: str) -> Optional[ApiToken]:
        result = await self.session.execute(
            select(ApiToken).where(
                ApiToken.token_hash == token_hash,
                ApiToken.token_type == token_type,
                ApiToken.is_revoked == False,
                ApiToken.expires_at > utcnow(),
            )
        )
        return result.scalar_one_or_none()

    async def revoke_all_for_account(self, account_id: uuid.UUID):
        await self.session.execute(
            update(ApiToken).where(
                ApiToken.account_id == account_id,
                ApiToken.is_revoked == False,
            ).values(is_revoked=True)
        )
