"""Daily and weekly P&L tracker for risk management."""

from datetime import datetime, timezone, timedelta, date
from decimal import Decimal
from typing import Optional, Dict, Any
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.repositories import TradeRepository, AccountRepository
from src.logger import get_logger

logger = get_logger("risk_tracker")


class LossTracker:
    """
    Tracks daily and weekly P&L to enforce loss limits.
    Uses DB as source of truth for closed trades.
    """

    def __init__(self, session_factory):
        self._session_factory = session_factory

    async def get_daily_pnl(self, account_id: str) -> Decimal:
        """Get today's P&L from closed trades."""
        async with self._session_factory() as session:
            repo = TradeRepository(session)
            return await repo.get_daily_pnl(account_id)

    async def get_weekly_pnl(self, account_id: str) -> Decimal:
        """Get this week's P&L from closed trades."""
        async with self._session_factory() as session:
            repo = TradeRepository(session)
            return await repo.get_weekly_pnl(account_id)

    async def get_daily_loss_pct(self, account_id: str) -> Decimal:
        """Get daily loss as percentage of balance."""
        async with self._session_factory() as session:
            account_repo = AccountRepository(session)
            trade_repo = TradeRepository(session)

            account = await account_repo.get_by_id(account_id)
            if not account or not account.balance or account.balance <= 0:
                return Decimal("0")

            daily_pnl = await trade_repo.get_daily_pnl(account_id)
            if daily_pnl >= 0:
                return Decimal("0")

            return abs(daily_pnl) / account.balance * Decimal("100")

    async def is_daily_loss_exceeded(self, account_id: str, max_loss_pct: Decimal = Decimal("5.0")) -> bool:
        """Check if daily loss limit has been exceeded."""
        loss_pct = await self.get_daily_loss_pct(account_id)
        return loss_pct >= max_loss_pct

    async def get_drawdown_pct(self, account_id: str) -> Decimal:
        """Get current drawdown as percentage."""
        async with self._session_factory() as session:
            account_repo = AccountRepository(session)
            account = await account_repo.get_by_id(account_id)
            if not account or not account.balance or account.balance <= 0:
                return Decimal("0")

            peak = account.balance  # In production, track peak balance separately
            equity = account.equity or account.balance

            if peak <= 0:
                return Decimal("0")

            return (peak - equity) / peak * Decimal("100")
