"""Central system state provider — integrates DB, Redis, MT5, and in-memory state."""

import uuid
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from typing import Optional, Dict, Any, List
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import settings
from src.core.mode_manager import ModeManager, OperationMode
from src.db.models import (
    Account, Symbol, Trade, Position, NewsEvent, StrategyConfig,
    BacktestResult,
)
from src.db.repositories import (
    AccountRepository, SymbolRepository, TradeRepository,
    NewsEventRepository, StrategyConfigRepository,
    BacktestResultRepository,
)
from src.db.redis_client import RedisClient


class SystemStateProvider:
    """
    Provides current system state from all sources (DB, Redis, MT5).
    Used by blocking conditions checker and pipeline.
    """

    def __init__(
        self,
        redis: RedisClient,
        mode_manager: ModeManager,
        get_session_callable,
        mt5_service=None,
    ):
        self._redis = redis
        self._mode_manager = mode_manager
        self._get_session = get_session_callable
        self._mt5 = mt5_service
        self._cache: Dict[str, Any] = {}

    # --- MT5 ---
    async def is_mt5_connected(self) -> bool:
        if self._mt5:
            return self._mt5.connector.is_connected
        cached = await self._redis.get_connection_status()
        return cached or False

    async def get_spread_info(self, symbol: str) -> Optional[Dict[str, Any]]:
        tick = await self._redis.get_latest_tick(symbol)
        if tick:
            return {
                "current": tick.get("spread", 0),
                "max_allowed": self._get_max_spread(symbol),
            }
        return None

    def _get_max_spread(self, symbol: str) -> int:
        spread_map = {
            "EURUSD": 30, "GBPUSD": 35, "USDJPY": 30,
            "XAUUSD": 80, "USDMXN": 150,
        }
        return spread_map.get(symbol, 50)

    # --- Drawdown ---
    async def get_drawdown_info(self) -> Dict[str, Any]:
        async with self._get_session() as session:
            repo = AccountRepository(session)
            account = await repo.get_default()
            if not account:
                return {"current_drawdown_pct": 0, "max_drawdown_pct": 20}
            balance = float(account.balance) if account.balance else 100000.0
            equity = float(account.equity) if account.equity else balance
            dd_pct = max(0, (balance - equity) / balance * 100) if balance > 0 else 0
            return {
                "current_drawdown_pct": dd_pct,
                "max_drawdown_pct": float(settings.backtest_max_drawdown),
            }

    # --- Daily / Weekly Loss ---
    async def get_daily_loss_info(self) -> Dict[str, Any]:
        async with self._get_session() as session:
            repo = TradeRepository(session)
            account_repo = AccountRepository(session)
            account = await account_repo.get_default()
            if not account:
                return {"current_loss_pct": 0, "max_daily_loss_pct": 5}
            daily_pnl = await repo.get_daily_pnl(account.id)
            balance = float(account.balance) if account.balance else 100000.0
            loss_pct = max(0, -float(daily_pnl) / balance * 100) if balance > 0 else 0
            return {
                "current_loss_pct": loss_pct,
                "max_daily_loss_pct": float(settings.max_daily_loss_pct),
            }

    async def get_weekly_loss_info(self) -> Dict[str, Any]:
        async with self._get_session() as session:
            repo = TradeRepository(session)
            account_repo = AccountRepository(session)
            account = await account_repo.get_default()
            if not account:
                return {"current_loss_pct": 0, "max_weekly_loss_pct": 10}
            weekly_pnl = await repo.get_weekly_pnl(account.id)
            balance = float(account.balance) if account.balance else 100000.0
            loss_pct = max(0, -float(weekly_pnl) / balance * 100) if balance > 0 else 0
            return {
                "current_loss_pct": loss_pct,
                "max_weekly_loss_pct": float(settings.max_weekly_loss_pct),
            }

    # --- News ---
    async def get_news_block_for_symbol(self, symbol: str) -> Optional[Dict[str, Any]]:
        currency_map = {
            "EURUSD": "EUR", "GBPUSD": "GBP", "USDJPY": "JPY",
            "XAUUSD": "XAU", "USDMXN": "MXN",
        }
        currency = currency_map.get(symbol, symbol[:3])
        async with self._get_session() as session:
            repo = NewsEventRepository(session)
            # Check T1 (±30min) and T2 (±15min) windows
            for impact in ["T1", "T2"]:
                window = 30 if impact == "T1" else 15
                events = await repo.get_impact_in_window(
                    currency=currency,
                    impact_levels=[impact],
                    before_minutes=window,
                    after_minutes=window,
                )
                if events:
                    evt = events[0]
                    return {
                        "title": evt.title,
                        "impact_level": evt.impact_level,
                        "event_time": evt.event_time.isoformat() if evt.event_time else None,
                        "currency": evt.currency,
                    }
        return None

    # --- Risk Limits ---
    async def get_risk_limits(self) -> Dict[str, Any]:
        async with self._get_session() as session:
            repo = AccountRepository(session)
            account = await repo.get_default()
            if not account:
                return {"max_lot_for_risk": None}
            balance = float(account.balance) if account.balance else 100000.0
            risk_pct = float(account.risk_per_trade) if account.risk_per_trade else 1.0
            max_risk_amount = balance * (risk_pct / 100.0)
            return {
                "max_lot_for_risk": None,  # Needs symbol-specific pip value
                "balance": balance,
                "risk_per_trade_pct": risk_pct,
                "max_risk_amount": max_risk_amount,
            }

    # --- Mode ---
    async def get_current_mode(self) -> str:
        return self._mode_manager.current_mode.value

    # --- Strategy backtest ---
    async def is_strategy_backtested(self, strategy_id: str) -> bool:
        async with self._get_session() as session:
            strat_repo = StrategyConfigRepository(session)
            strategy = await strat_repo.get_by_id(strategy_id)
            if not strategy:
                return False
            if not strategy.is_backtested:
                return False
            bt_repo = BacktestResultRepository(session)
            latest = await bt_repo.get_latest_by_strategy(strategy_id)
            if not latest:
                return False
            if latest.total_trades < settings.backtest_min_trades:
                return False
            if float(latest.profit_factor) < settings.backtest_min_profit_factor:
                return False
            if float(latest.max_drawdown) > settings.backtest_max_drawdown:
                return False
            return True

    # --- Liquidity ---
    async def get_liquidity_info(self, symbol: str) -> Dict[str, Any]:
        tick = await self._redis.get_latest_tick(symbol)
        if not tick:
            return {"is_liquid": False, "reason": "No tick data"}
        spread = tick.get("spread", 999)
        bid = tick.get("bid", 0)
        ask = tick.get("ask", 0)
        if bid <= 0 or ask <= 0:
            return {"is_liquid": False, "reason": "Invalid bid/ask"}
        # Check for gap: if spread > 5x typical or price moved > 0.5% in 1min
        typical_spread = self._get_max_spread(symbol)
        is_liquid = spread <= typical_spread * 5
        return {
            "is_liquid": is_liquid,
            "spread": spread,
            "typical_spread": typical_spread,
            "bid": bid,
            "ask": ask,
        }
