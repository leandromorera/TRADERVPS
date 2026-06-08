"""Trading endpoints — place orders, modify, close, emergency.

All trade execution endpoints require 'trading' scope JWT tokens (FR-022).
Read-only tokens can read positions but cannot execute/modify/close trades.
The emergency stop endpoint also requires trading scope.

FR-015: Emergency stop enforces timing SLAs:
  - Block new orders < 1s
  - Close positions < 5s
  - Timing measurements logged for auditability
"""

import uuid
import time
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional, List

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.middleware.auth import get_current_user, get_trading_user
from src.db.database import get_session
from src.db.repositories import (
    AccountRepository, SymbolRepository, TradeRepository,
    PositionRepository, SystemLogRepository, RiskEventRepository,
    SignalRepository,
)
from src.db.models import Trade, Position, RiskEvent
from src.logger import get_logger

logger = get_logger("trading_routes")

router = APIRouter(prefix="/api/v1/trading", tags=["trading"])


class OrderRequest(BaseModel):
    symbol: str
    direction: str = Field(..., pattern="^(buy|sell)$")
    volume: float = Field(..., gt=0)
    sl: Optional[float] = None
    tp: Optional[float] = None
    comment: str = "TraderAI API"


class ModifyRequest(BaseModel):
    ticket: int
    sl: Optional[float] = None
    tp: Optional[float] = None


class CloseRequest(BaseModel):
    ticket: int


class EmergencyResponse(BaseModel):
    status: str
    closed_positions: int
    errors: List[str] = []
    block_new_orders_ms: float = 0.0
    close_positions_ms: float = 0.0
    sla_block_under_1s: bool = True
    sla_close_under_5s: bool = True


# Store reference to MT5 service (set during app startup)
mt5_service = None
mode_manager_ref = None


def set_mt5_service(service):
    global mt5_service
    mt5_service = service


def set_mode_manager(mm):
    global mode_manager_ref
    mode_manager_ref = mm


@router.post("/order")
async def place_order(
    request: OrderRequest,
    current_user: dict = Depends(get_trading_user),  # Requires trading scope (FR-022)
    session: AsyncSession = Depends(get_session),
):
    """Place a market order (buy/sell). Requires trading-scoped JWT (FR-022)."""
    if not mt5_service or not mt5_service.connector.is_connected:
        raise HTTPException(status_code=503, detail="MT5 not connected")

    success, ticket, message = await mt5_service.execute_market_order(
        symbol=request.symbol,
        direction=request.direction,
        volume=request.volume,
        sl=request.sl,
        tp=request.tp,
        comment=request.comment,
    )

    if not success:
        raise HTTPException(status_code=400, detail=message)

    # Record trade in DB
    symbol_repo = SymbolRepository(session)
    symbol_db = await symbol_repo.get_by_name(request.symbol)
    account_repo = AccountRepository(session)
    account = await account_repo.get_default()

    if symbol_db and account:
        trade_repo = TradeRepository(session)
        trade = Trade(
            id=uuid.uuid4(),
            account_id=account.id,
            symbol_id=symbol_db.id,
            mt5_ticket=ticket,
            direction=request.direction,
            volume=Decimal(str(request.volume)),
            open_price=Decimal(str(request.sl if request.direction == "sell" else request.sl)),
            sl=Decimal(str(request.sl)) if request.sl else None,
            tp=Decimal(str(request.tp)) if request.tp else None,
            status="open",
        )
        await trade_repo.save(trade)

        # Log
        log_repo = SystemLogRepository(session)
        await log_repo.log("INFO", "trading", f"Order placed: {request.symbol} {request.direction} vol={request.volume} ticket={ticket}",
                          metadata={"user": current_user.get("sub", "unknown"), "scope": current_user.get("scope", "unknown")})

    return {
        "success": True,
        "ticket": ticket,
        "message": message,
    }


@router.post("/modify")
async def modify_position(
    request: ModifyRequest,
    current_user: dict = Depends(get_trading_user),  # Requires trading scope (FR-022)
):
    """Modify position SL/TP. Requires trading-scoped JWT (FR-022)."""
    if not mt5_service or not mt5_service.connector.is_connected:
        raise HTTPException(status_code=503, detail="MT5 not connected")

    success, message = await mt5_service.connector.modify_position(
        ticket=request.ticket,
        sl=request.sl,
        tp=request.tp,
    )

    if not success:
        raise HTTPException(status_code=400, detail=message)

    logger.info(f"Position {request.ticket} modified by {current_user.get('sub', 'unknown')} (scope={current_user.get('scope', 'unknown')})")
    return {"success": True, "message": message}


@router.post("/close")
async def close_position(
    request: CloseRequest,
    current_user: dict = Depends(get_trading_user),  # Requires trading scope (FR-022)
    session: AsyncSession = Depends(get_session),
):
    """Close a specific position. Requires trading-scoped JWT (FR-022)."""
    if not mt5_service or not mt5_service.connector.is_connected:
        raise HTTPException(status_code=503, detail="MT5 not connected")

    success, message = await mt5_service.connector.close_position(ticket=request.ticket)

    if not success:
        raise HTTPException(status_code=400, detail=message)

    # Update trade in DB
    trade_repo = TradeRepository(session)
    trade = await trade_repo.get_by_ticket(request.ticket)
    if trade:
        positions = await mt5_service.connector.get_positions()
        pos = next((p for p in positions if p["ticket"] == request.ticket), None)
        if pos:
            await trade_repo.close_trade(
                trade.id,
                close_price=Decimal(str(pos["current_price"])),
                profit=Decimal(str(pos["profit"])),
                reason="manual_close",
            )

    logger.info(f"Position {request.ticket} closed by {current_user.get('sub', 'unknown')} (scope={current_user.get('scope', 'unknown')})")
    return {"success": True, "message": message}


@router.post("/emergency", response_model=EmergencyResponse)
async def emergency_stop(
    current_user: dict = Depends(get_trading_user),  # Requires trading scope (FR-022)
    session: AsyncSession = Depends(get_session),
):
    """
    Emergency stop: close all positions, block new orders, switch to emergency mode.
    FR-015: Enforces timing SLAs:
      - Block new orders < 1s (by switching to emergency mode first)
      - Close positions < 5s
      - Timing measurements logged for auditability
    """
    if not mt5_service:
        raise HTTPException(status_code=503, detail="MT5 service not available")

    _user = current_user.get('sub', 'unknown')
    _scope = current_user.get('scope', 'unknown')
    logger.warning(f"EMERGENCY STOP triggered by user {_user} (scope={_scope})")

    overall_start = time.monotonic()

    # Step 1: Block new orders by switching to emergency mode (< 1s SLA)
    block_start = time.monotonic()
    from src.db.redis_client import redis_client as _rc
    if mode_manager_ref:
        from src.core.mode_manager import OperationMode
        await mode_manager_ref.switch_mode(OperationMode.EMERGENCY, user=current_user.get("sub", "unknown"), reason="Emergency stop triggered")
    await _rc.set_mode("emergency")

    block_elapsed_ms = (time.monotonic() - block_start) * 1000
    sla_block_ok = block_elapsed_ms < 1000  # < 1 second
    if not sla_block_ok:
        logger.error(f"EMERGENCY SLA FAILURE: Blocking new orders took {block_elapsed_ms:.1f}ms (SLA: < 1000ms)")

    # Step 2: Close all positions (< 5s SLA)
    close_start = time.monotonic()
    closed, errors = await mt5_service.emergency_close_all()
    close_elapsed_ms = (time.monotonic() - close_start) * 1000
    sla_close_ok = close_elapsed_ms < 5000  # < 5 seconds
    if not sla_close_ok:
        logger.error(f"EMERGENCY SLA FAILURE: Closing positions took {close_elapsed_ms:.1f}ms (SLA: < 5000ms)")

    total_elapsed_ms = (time.monotonic() - overall_start) * 1000

    # Log timing metrics
    logger.info(
        f"EMERGENCY timing: block={block_elapsed_ms:.1f}ms (SLA<1000ms: {sla_block_ok}), "
        f"close={close_elapsed_ms:.1f}ms (SLA<5000ms: {sla_close_ok}), "
        f"total={total_elapsed_ms:.1f}ms"
    )

    # Log risk event with timing metadata
    risk_repo = RiskEventRepository(session)
    risk_event = RiskEvent(
        id=uuid.uuid4(),
        event_type="emergency_stop",
        severity="critical",
        description=f"Emergency stop triggered. Closed {closed} positions. "
                    f"Block SLA: {block_elapsed_ms:.1f}ms ({'OK' if sla_block_ok else 'FAILED'}), "
                    f"Close SLA: {close_elapsed_ms:.1f}ms ({'OK' if sla_close_ok else 'FAILED'})",
        metadata_={
            "triggered_by": current_user.get("sub", "unknown"),
            "closed_positions": closed,
            "errors": errors,
            "block_elapsed_ms": block_elapsed_ms,
            "close_elapsed_ms": close_elapsed_ms,
            "total_elapsed_ms": total_elapsed_ms,
            "sla_block_under_1s": sla_block_ok,
            "sla_close_under_5s": sla_close_ok,
        },
    )
    await risk_repo.save(risk_event)

    # Log system event
    log_repo = SystemLogRepository(session)
    await log_repo.log(
        "FATAL", "trading",
        f"EMERGENCY STOP: {closed} positions closed in {total_elapsed_ms:.1f}ms, "
        f"block={block_elapsed_ms:.1f}ms, close={close_elapsed_ms:.1f}ms",
        metadata={
            "closed": closed,
            "errors": errors,
            "user": current_user.get("sub", "unknown"),
            "block_elapsed_ms": block_elapsed_ms,
            "close_elapsed_ms": close_elapsed_ms,
            "total_elapsed_ms": total_elapsed_ms,
            "sla_block_ok": sla_block_ok,
            "sla_close_ok": sla_close_ok,
        },
    )

    return EmergencyResponse(
        status="emergency",
        closed_positions=closed,
        errors=errors,
        block_new_orders_ms=round(block_elapsed_ms, 2),
        close_positions_ms=round(close_elapsed_ms, 2),
        sla_block_under_1s=sla_block_ok,
        sla_close_under_5s=sla_close_ok,
    )


@router.get("/positions")
async def get_positions(
    current_user: dict = Depends(get_current_user),  # Read-only allowed (FR-022)
):
    """Get all open positions. Requires any valid JWT (trading or readonly)."""
    if not mt5_service or not mt5_service.connector.is_connected:
        raise HTTPException(status_code=503, detail="MT5 not connected")

    positions = await mt5_service.connector.get_positions()
    return {"positions": positions, "count": len(positions)}


@router.get("/mode/{mode}")
async def set_mode(
    mode: str,
    current_user: dict = Depends(get_trading_user),  # Requires trading scope (FR-022)
    session: AsyncSession = Depends(get_session),
):
    """Set operation mode via API. Requires trading-scoped JWT (FR-022)."""
    valid_modes = ["demo", "paper_trading", "semiautomatic", "automatic", "emergency", "paused"]
    if mode not in valid_modes:
        raise HTTPException(status_code=400, detail=f"Invalid mode. Valid: {valid_modes}")

    # Use ModeManager for controlled transitions (FR-013)
    from src.db.redis_client import redis_client
    if mode_manager_ref:
        from src.core.mode_manager import OperationMode
        target = OperationMode(mode)
        if mode_manager_ref.current_mode == target:
            # Already in this mode — re-persist to Redis (key may have expired) and return 200
            await redis_client.set_mode(mode)
            return {"mode": mode, "message": f"Already in {mode} mode"}
        try:
            await mode_manager_ref.switch_mode(target, user=current_user.get("sub", "unknown"), reason="API mode change")
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
    # Persist to Redis so status endpoint picks it up
    await redis_client.set_mode(mode)

    log_repo = SystemLogRepository(session)
    await log_repo.log("INFO", "trading", f"Mode changed to '{mode}' via API",
                       metadata={"mode": mode, "user": current_user.get("sub", "unknown"),
                                 "scope": current_user.get("scope", "unknown")})

    return {"mode": mode, "message": f"Mode changed to {mode}"}
