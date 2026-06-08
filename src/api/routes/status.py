"""Status and health endpoints."""

from datetime import datetime, timezone
from typing import Optional, Dict, Any

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.middleware.auth import get_current_user
from src.db.database import get_session
from src.db.redis_client import redis_client
from src.logger import get_logger

logger = get_logger("status_routes")

router = APIRouter(prefix="/api/v1", tags=["status"])


@router.get("/health")
async def health_check():
    """Simple health check endpoint (no auth required)."""
    return {
        "status": "healthy",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "service": "trader-ai-system",
    }


@router.get("/status")
async def get_system_status(
    current_user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """
    GET /api/v1/status — Comprehensive system status with JWT auth.
    Returns: MT5 connection, server, mode, balance, equity, margin,
    free margin, daily/weekly drawdown, positions, P&L, last tick, active strategies.
    """
    from src.db.repositories import (
        AccountRepository, TradeRepository, StrategyConfigRepository,
    )

    # Get account info
    account_repo = AccountRepository(session)
    account = await account_repo.get_default()

    # Get trade stats
    trade_repo = TradeRepository(session)
    daily_pnl = await trade_repo.get_daily_pnl(account.id) if account else 0
    weekly_pnl = await trade_repo.get_weekly_pnl(account.id) if account else 0

    # Get active strategies
    strat_repo = StrategyConfigRepository(session)
    active_strategies = await strat_repo.get_active()

    # Get cached system state
    system_state = await redis_client.get_system_state() or {}

    # Get cached mode — fall back to in-memory ModeManager if Redis key is missing
    mode = await redis_client.get_mode()
    if not mode:
        from src.api.main import mode_manager as _mm
        if _mm:
            mode = _mm.current_mode.value
            await redis_client.set_mode(mode)  # re-sync expired key
        else:
            mode = system_state.get("mode", "demo")

    # Get connection status — also check paper connector
    connected = await redis_client.get_connection_status()
    if connected is None:
        connected = system_state.get("mt5_connected", False)

    # Check live connection from MT5 service (paper or real)
    from src.api.main import mt5_service
    paper_mode = False
    if mt5_service and hasattr(mt5_service.connector, '_positions'):
        # It's a PaperConnector
        paper_mode = True
        connected = mt5_service.connector.is_connected

    # Get latest ticks — from paper connector or Redis cache
    symbols = ["EURUSD", "GBPUSD", "USDJPY", "XAUUSD", "USDMXN"]
    latest_ticks = {}
    last_tick_time = None

    if paper_mode and mt5_service and mt5_service.connector.is_connected:
        from src.mt5.paper_connector import _get_price
        import asyncio
        loop = asyncio.get_event_loop()
        for sym in symbols:
            try:
                tick = await loop.run_in_executor(None, _get_price, sym)
                if tick:
                    latest_ticks[sym] = tick
                    last_tick_time = tick.get("time")
            except Exception:
                pass
    else:
        for sym in symbols:
            tick = await redis_client.get_latest_tick(sym)
            if tick:
                latest_ticks[sym] = tick
                if last_tick_time is None or tick.get("time", "") > last_tick_time:
                    last_tick_time = tick.get("time")

    # Use live balance from paper connector if available
    if paper_mode and mt5_service:
        acct = await mt5_service.connector.get_account_info()
        balance = acct["balance"] if acct else (float(account.balance) if account and account.balance else 0.0)
        equity  = acct["equity"]  if acct else balance
    else:
        balance = float(account.balance) if account and account.balance else 0.0
        equity  = float(account.equity)  if account and account.equity  else balance

    # Calculate drawdown
    daily_dd = 0.0
    weekly_dd = 0.0
    if balance > 0:
        daily_dd = max(0, -float(daily_pnl) / balance * 100) if daily_pnl else 0.0
        weekly_dd = max(0, -float(weekly_pnl) / balance * 100) if weekly_pnl else 0.0

    return {
        "mt5_connected": bool(connected),
        "paper_mode": paper_mode,
        "server": "MetaQuotes-Demo (Paper)" if paper_mode else "MetaQuotes-Demo",
        "login": 108028173,
        "mode": mode,
        "balance": balance,
        "equity": equity,
        "margin": float(account.margin) if account and account.margin else 0.0,
        "free_margin": float(account.free_margin) if account and account.free_margin else balance,
        "daily_drawdown_pct": round(daily_dd, 2),
        "weekly_drawdown_pct": round(weekly_dd, 2),
        "open_positions": len(system_state.get("positions", [])),
        "daily_pnl": round(float(daily_pnl), 2) if daily_pnl else 0.0,
        "last_tick_timestamp": last_tick_time,
        "prices": latest_ticks,
        "active_strategies": [
            {
                "id": str(s.id),
                "name": s.name,
                "type": s.type,
                "priority": s.priority,
                "symbols": s.symbols,
                "timeframes": s.timeframes,
            }
            for s in active_strategies
        ],
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
