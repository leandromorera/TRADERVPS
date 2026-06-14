"""MT5 service layer for trading operations with risk validation.

FR-021: On MT5 authentication failure, creates a RiskEvent with
event_type='auth_failure' and severity='critical', and blocks operations
until credentials are updated.
"""

import asyncio
import logging
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional, Dict, Any, List, Tuple

# Use compat shim — works on any platform, raises informative error if used on Linux
from src.mt5.compat import _mt5_module as mt5

from src.mt5.connector import MT5Connector, MT5ConnectionError, MT5TradeError
from src.logger import get_logger

logger = get_logger("mt5_service")

# MT5 timeframe constants
TIMEFRAMES = {
    "M1": mt5.TIMEFRAME_M1,
    "M5": mt5.TIMEFRAME_M5,
    "M15": mt5.TIMEFRAME_M15,
    "M30": mt5.TIMEFRAME_M30,
    "H1": mt5.TIMEFRAME_H1,
    "H4": mt5.TIMEFRAME_H4,
    "D1": mt5.TIMEFRAME_D1,
}


class MT5Service:
    """High-level MT5 trading service."""

    def __init__(self, connector: MT5Connector, session_factory=None):
        self.connector = connector
        self._session_factory = session_factory
        self._running = False

    async def start(self, mode: str = "trading"):
        """Start MT5 service with connection and heartbeat."""
        if mode == "readonly":
            connected = await self.connector.initialize_readonly()
        else:
            connected = await self.connector.initialize()

        if not connected:
            logger.error("Failed to initialize MT5 connection")
            # FR-021: Log auth failure as RiskEvent in system_logs
            await self._log_auth_failure()
            return False

        await self.connector.start_heartbeat()
        self._running = True
        logger.info(f"MT5 service started (mode={mode})")
        return True

    async def _log_auth_failure(self):
        """FR-021: Log authentication failure as a system event."""
        logger.critical(
            f"MT5 AUTHENTICATION FAILURE: server={self.connector._server}, "
            f"login={self.connector._login}. Operations BLOCKED until "
            f"credentials are updated. (FR-021)"
        )
        # Try to create a RiskEvent in the database
        try:
            if self._session_factory:
                async with self._session_factory() as session:
                    from src.db.repositories import RiskEventRepository, SystemLogRepository
                    from src.db.models import RiskEvent
                    risk_repo = RiskEventRepository(session)
                    log_repo = SystemLogRepository(session)

                    risk_event = RiskEvent(
                        id=uuid.uuid4(),
                        event_type="auth_failure",
                        severity="critical",
                        description=f"MT5 authentication failed for server={self.connector._server}, "
                                    f"login={self.connector._login}. Trading password verification failed. "
                                    f"Operations blocked until credentials are updated.",
                        metadata_={
                            "server": self.connector._server,
                            "login": self.connector._login,
                            "mode": self.connector.login_mode,
                            "auth_failure_count": self.connector._auth_failure_count,
                        },
                    )
                    await risk_repo.save(risk_event)

                    await log_repo.log(
                        "CRITICAL", "mt5_service",
                        f"MT5 AUTHENTICATION FAILURE: server={self.connector._server}, "
                        f"login={self.connector._login}. Operations blocked. (FR-021)",
                        metadata={
                            "server": self.connector._server,
                            "login": self.connector._login,
                            "auth_failure_count": self.connector._auth_failure_count,
                        },
                    )
        except Exception as e:
            logger.error(f"Failed to log auth failure event: {e}")

    async def stop(self):
        """Stop MT5 service."""
        self._running = False
        await self.connector.disconnect()
        logger.info("MT5 service stopped")

    async def get_status(self) -> Dict[str, Any]:
        """Get comprehensive MT5 connection status."""
        connected = self.connector.is_connected
        info = await self.connector.get_account_info() if connected else None
        positions = await self.connector.get_positions() if connected else []

        return {
            "connected": connected,
            "server": self.connector._server,
            "login": self.connector._login,
            "login_mode": self.connector.login_mode,
            "balance": float(info["balance"]) if info else 0.0,
            "equity": float(info["equity"]) if info else 0.0,
            "margin": float(info["margin"]) if info else 0.0,
            "free_margin": float(info["free_margin"]) if info else 0.0,
            "margin_level": float(info["margin_level"]) if info and info["margin_level"] else 0.0,
            "open_positions": len(positions),
            "positions": positions,
            "last_tick_time": self.connector._last_tick_time,
            "auth_failure_blocked": self.connector.is_auth_blocked,  # FR-021
            "auth_failure_count": self.connector._auth_failure_count,  # FR-021
        }

    async def get_all_ticks(self, symbols: List[str]) -> Dict[str, Optional[Dict]]:
        """Get latest ticks for list of symbols."""
        ticks = {}
        for symbol in symbols:
            tick = await self.connector.get_tick(symbol)
            ticks[symbol] = tick
        return ticks

    async def get_historical_data(
        self, symbol: str, timeframe_name: str, count: int = 100
    ) -> Optional[List[Dict]]:
        """Get historical rates for backtesting."""
        tf = TIMEFRAMES.get(timeframe_name)
        if not tf:
            logger.error(f"Invalid timeframe: {timeframe_name}")
            return None
        return await self.connector.get_rates(symbol, tf, count)

    async def execute_market_order(
        self,
        symbol: str,
        direction: str,
        volume: float,
        sl: Optional[float] = None,
        tp: Optional[float] = None,
        comment: str = "TraderAI",
    ) -> Tuple[bool, Optional[int], str]:
        """Execute a market order."""
        if not self.connector.is_connected:
            return False, None, "Not connected to MT5"
        # FR-021: Check auth block
        if self.connector.is_auth_blocked:
            return False, None, "Operations blocked due to MT5 authentication failure (FR-021)"

        order_type = mt5.ORDER_TYPE_BUY if direction.lower() == "buy" else mt5.ORDER_TYPE_SELL
        return await self.connector.place_order(
            symbol=symbol,
            order_type=order_type,
            volume=volume,
            sl=sl,
            tp=tp,
            comment=comment,
        )

    async def update_trailing_stop(
        self, ticket: int, current_price: float, open_price: float,
        activation_pips: float, trail_distance: float,
        symbol_info: Dict, direction: str
    ) -> Tuple[bool, str]:
        """Update trailing stop if price moved in favor."""
        if self.connector.is_auth_blocked:
            return False, "Operations blocked due to MT5 authentication failure (FR-021)"
        positions = await self.connector.get_positions()
        pos = next((p for p in positions if p["ticket"] == ticket), None)
        if not pos:
            return False, "Position not found"

        point = symbol_info.get("point", 0.0001)

        if direction == "buy":
            profit_pips = (current_price - open_price) / point
            if profit_pips >= activation_pips:
                new_sl = current_price - (trail_distance * point)
                if new_sl > (pos["sl"] or 0):
                    return await self.connector.modify_position(ticket, sl=new_sl)
        else:  # sell
            profit_pips = (open_price - current_price) / point
            if profit_pips >= activation_pips:
                new_sl = current_price + (trail_distance * point)
                if new_sl < (pos["sl"] or float('inf')):
                    return await self.connector.modify_position(ticket, sl=new_sl)

        return False, "Trailing stop not triggered"

    async def sync_positions_from_mt5(self) -> List[Dict]:
        """Synchronize positions from MT5 (source of truth)."""
        return await self.connector.get_positions()

    async def emergency_close_all(self) -> Tuple[int, List[str]]:
        """Emergency close all positions."""
        logger.warning("EMERGENCY: Closing all positions")
        return await self.connector.close_all_positions()
