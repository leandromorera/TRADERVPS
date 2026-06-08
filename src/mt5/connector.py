"""MetaTrader 5 connector with reconnection logic, heartbeat, and tick streaming.

FR-021: Tracks authentication failures and blocks operations on auth failure.
On startup, if MT5 credentials fail, sets auth_failure_blocked flag which
prevents all trade operations until credentials are updated and reconnection succeeds.
"""

import asyncio
import logging
import time
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional, Dict, Any, List, Tuple, Set, Callable

# Use compat shim — works on any platform, raises informative error if used on Linux
from src.mt5.compat import _mt5_module as mt5

from src.config import settings

logger = logging.getLogger(__name__)


class MT5ConnectionError(Exception):
    """Raised when MT5 connection fails."""
    pass


class MT5TradeError(Exception):
    """Raised when a trade operation fails."""
    pass


class MT5Connector:
    """MetaTrader 5 connector with heartbeat, reconnection, and tick streaming."""

    def __init__(self):
        self._connected = False
        self._login_mode = "trading"  # 'trading' or 'readonly'
        self._server = settings.mt5_server
        self._login = settings.mt5_login
        self._trading_password = settings.mt5_trading_password
        self._readonly_password = settings.mt5_readonly_password
        self._last_tick_time: Optional[datetime] = None
        self._account_info: Optional[Dict[str, Any]] = None
        self._heartbeat_task: Optional[asyncio.Task] = None
        self._reconnect_task: Optional[asyncio.Task] = None
        self._tick_stream_task: Optional[asyncio.Task] = None
        self._running = False
        self._tick_callbacks: List[Callable] = []
        self._symbols_to_stream: List[str] = []
        # FR-021: Track auth failures to block operations until credentials updated
        self._auth_failure_count: int = 0
        self._auth_failure_blocked: bool = False

    @property
    def is_connected(self) -> bool:
        return self._connected

    @property
    def login_mode(self) -> str:
        return self._login_mode

    @property
    def is_auth_blocked(self) -> bool:
        """FR-021: True if auth failure has blocked operations until credentials updated."""
        return self._auth_failure_blocked

    async def initialize(self) -> bool:
        """Initialize MT5 connection with trading credentials."""
        return await self._connect_with_password(self._trading_password, "trading")

    async def initialize_readonly(self) -> bool:
        """Initialize MT5 connection with read-only credentials."""
        return await self._connect_with_password(self._readonly_password, "readonly")

    async def _connect_with_password(self, password: str, mode: str) -> bool:
        """Connect to MT5 with specified password."""
        def _do_connect():
            if not mt5.initialize():
                error = mt5.last_error()
                logger.error(f"MT5 initialize failed: {error}")
                return False

            authorized = mt5.login(
                login=self._login,
                password=password,
                server=self._server,
            )
            if not authorized:
                error = mt5.last_error()
                logger.error(f"MT5 login failed (mode={mode}): {error}")
                mt5.shutdown()
                return False

            return True

        loop = asyncio.get_event_loop()
        try:
            result = await loop.run_in_executor(None, _do_connect)
            if result:
                self._connected = True
                self._login_mode = mode
                # FR-021: Reset auth failure tracking on successful connection
                self._auth_failure_count = 0
                self._auth_failure_blocked = False
                logger.info(f"Connected to MT5 (mode={mode}, server={self._server}, login={self._login})")
                # Fetch initial account info
                await self._update_account_info()
                return True
            # FR-021: Track auth failure — block operations until credentials updated
            self._auth_failure_count += 1
            self._auth_failure_blocked = True
            logger.critical(f"MT5 AUTHENTICATION FAILED (mode={mode}). "
                          f"Operations blocked until credentials are updated. "
                          f"Server={self._server}, login={self._login}")
            return False
        except Exception as e:
            logger.error(f"Connection error: {e}")
            # FR-021: Track auth failure
            self._auth_failure_count += 1
            self._auth_failure_blocked = True
            return False

    async def _update_account_info(self):
        """Update cached account information."""
        def _get_info():
            info = mt5.account_info()
            if info:
                return {
                    "balance": info.balance,
                    "equity": info.equity,
                    "margin": info.margin,
                    "free_margin": info.margin_free,
                    "margin_level": info.margin_level,
                    "currency": info.currency,
                    "name": info.name,
                    "server": info.server,
                    "login": info.login,
                }
            return None

        loop = asyncio.get_event_loop()
        try:
            info = await loop.run_in_executor(None, _get_info)
            if info:
                self._account_info = info
                logger.debug(f"Account info updated: balance={info['balance']}, equity={info['equity']}")
        except Exception as e:
            logger.error(f"Failed to update account info: {e}")

    async def get_account_info(self) -> Optional[Dict[str, Any]]:
        """Get cached account information."""
        # Refresh on every call to keep data current
        await self._update_account_info()
        return self._account_info

    async def get_symbol_info(self, symbol: str) -> Optional[Dict[str, Any]]:
        """Get symbol information."""
        def _get_info():
            info = mt5.symbol_info(symbol)
            if info:
                return {
                    "name": info.name,
                    "digits": info.digits,
                    "spread": info.spread,
                    "trade_mode": info.trade_mode,
                    "min_lot": info.volume_min,
                    "max_lot": info.volume_max,
                    "lot_step": info.volume_step,
                    "contract_size": info.trade_contract_size,
                    "point": info.point,
                    "tick_size": info.trade_tick_size,
                    "tick_value": info.trade_tick_value,
                    "margin_initial": info.margin_initial,
                    "margin_maintenance": info.margin_maintenance,
                }
            return None

        loop = asyncio.get_event_loop()
        try:
            return await loop.run_in_executor(None, _get_info)
        except Exception as e:
            logger.error(f"Failed to get symbol info for {symbol}: {e}")
            return None

    async def get_tick(self, symbol: str) -> Optional[Dict[str, Any]]:
        """Get latest tick for a symbol."""
        def _get_tick():
            tick = mt5.symbol_info_tick(symbol)
            if tick:
                return {
                    "bid": tick.bid,
                    "ask": tick.ask,
                    "spread": tick.spread,
                    "volume": tick.volume,
                    "time": datetime.fromtimestamp(tick.time, tz=timezone.utc),
                    "symbol": symbol,
                }
            return None

        loop = asyncio.get_event_loop()
        try:
            tick = await loop.run_in_executor(None, _get_tick)
            if tick:
                self._last_tick_time = tick["time"]
            return tick
        except Exception as e:
            logger.error(f"Failed to get tick for {symbol}: {e}")
            return None

    async def get_rates(
        self, symbol: str, timeframe: int, count: int = 100
    ) -> Optional[List[Dict[str, Any]]]:
        """Get historical rates."""
        def _get_rates():
            rates = mt5.copy_rates_from_pos(symbol, timeframe, 0, count)
            if rates is not None and len(rates) > 0:
                result = []
                for r in rates:
                    result.append({
                        "time": datetime.fromtimestamp(r.time, tz=timezone.utc),
                        "open": r.open,
                        "high": r.high,
                        "low": r.low,
                        "close": r.close,
                        "volume": r.tick_volume,
                        "spread": r.spread,
                    })
                return result
            return None

        loop = asyncio.get_event_loop()
        try:
            return await loop.run_in_executor(None, _get_rates)
        except Exception as e:
            logger.error(f"Failed to get rates for {symbol}: {e}")
            return None

    async def get_positions(self) -> List[Dict[str, Any]]:
        """Get all open positions from MT5 (source of truth)."""
        def _get_positions():
            positions = mt5.positions_get()
            if positions is None:
                return []
            result = []
            for p in positions:
                result.append({
                    "ticket": p.ticket,
                    "symbol": p.symbol,
                    "type": "buy" if p.type == 0 else "sell",
                    "volume": p.volume,
                    "open_price": p.price_open,
                    "current_price": p.price_current,
                    "sl": p.sl,
                    "tp": p.tp,
                    "profit": p.profit,
                    "swap": p.swap,
                    "commission": p.commission,
                    "open_time": datetime.fromtimestamp(p.time, tz=timezone.utc),
                    "comment": p.comment,
                })
            return result

        loop = asyncio.get_event_loop()
        try:
            return await loop.run_in_executor(None, _get_positions)
        except Exception as e:
            logger.error(f"Failed to get positions: {e}")
            return []

    async def place_order(
        self,
        symbol: str,
        order_type: int,  # mt5.ORDER_TYPE_BUY or mt5.ORDER_TYPE_SELL
        volume: float,
        price: Optional[float] = None,
        sl: Optional[float] = None,
        tp: Optional[float] = None,
        comment: str = "TraderAI",
        magic: int = 123456,
    ) -> Tuple[bool, Optional[int], str]:
        """Place a market order. Returns (success, ticket, message)."""
        if not self._connected:
            return False, None, "Not connected to MT5"
        if self._login_mode != "trading":
            return False, None, "Read-only mode — cannot execute orders"
        # FR-021: Block operations if auth failure detected
        if self._auth_failure_blocked:
            return False, None, "Operations blocked: MT5 authentication failed. Update credentials and restart."

        def _do_order():
            tick = mt5.symbol_info_tick(symbol)
            if tick is None:
                return False, None, "Cannot get price for symbol"

            price_to_use = price if price else (
                tick.ask if order_type == mt5.ORDER_TYPE_BUY else tick.bid
            )

            request = {
                "action": mt5.TRADE_ACTION_DEAL,
                "symbol": symbol,
                "volume": volume,
                "type": order_type,
                "price": price_to_use,
                "sl": sl if sl else 0.0,
                "tp": tp if tp else 0.0,
                "deviation": 20,
                "magic": magic,
                "comment": comment,
                "type_time": mt5.ORDER_TIME_GTC,
                "type_filling": mt5.ORDER_FILLING_IOC,
            }

            result = mt5.order_send(request)
            if result is None:
                return False, None, "Order send returned None"

            if result.retcode != mt5.TRADE_RETCODE_DONE:
                return False, None, f"Order failed: retcode={result.retcode}, comment={result.comment}"

            return True, result.order, "Order executed successfully"

        loop = asyncio.get_event_loop()
        try:
            return await loop.run_in_executor(None, _do_order)
        except Exception as e:
            logger.error(f"Failed to place order: {e}")
            return False, None, str(e)

    async def modify_position(
        self,
        ticket: int,
        sl: Optional[float] = None,
        tp: Optional[float] = None,
    ) -> Tuple[bool, str]:
        """Modify position SL/TP."""
        if not self._connected:
            return False, "Not connected"
        # FR-021: Block operations if auth failure detected
        if self._auth_failure_blocked:
            return False, "Operations blocked: MT5 authentication failed. Update credentials and restart."

        def _do_modify():
            position = mt5.positions_get(ticket=ticket)
            if position is None or len(position) == 0:
                return False, "Position not found"

            pos = position[0]
            request = {
                "action": mt5.TRADE_ACTION_SLTP,
                "position": ticket,
                "symbol": pos.symbol,
                "sl": sl if sl is not None else pos.sl,
                "tp": tp if tp is not None else pos.tp,
                "magic": 123456,
                "comment": "TraderAI Modify",
            }

            result = mt5.order_send(request)
            if result is None:
                return False, "Modify returned None"

            if result.retcode != mt5.TRADE_RETCODE_DONE:
                return False, f"Modify failed: retcode={result.retcode}"

            return True, "Position modified"

        loop = asyncio.get_event_loop()
        try:
            return await loop.run_in_executor(None, _do_modify)
        except Exception as e:
            logger.error(f"Failed to modify position: {e}")
            return False, str(e)

    async def close_position(
        self, ticket: int, symbol: Optional[str] = None
    ) -> Tuple[bool, str]:
        """Close a specific position."""
        if not self._connected:
            return False, "Not connected"
        if self._login_mode != "trading":
            return False, "Read-only mode — cannot close positions"
        # FR-021: Block operations if auth failure detected
        if self._auth_failure_blocked:
            return False, "Operations blocked: MT5 authentication failed. Update credentials and restart."

        def _do_close():
            position = mt5.positions_get(ticket=ticket)
            if position is None or len(position) == 0:
                return False, "Position not found"

            pos = position[0]
            tick = mt5.symbol_info_tick(pos.symbol)
            if tick is None:
                return False, "Cannot get tick for symbol"

            close_type = mt5.ORDER_TYPE_BUY if pos.type == 1 else mt5.ORDER_TYPE_SELL
            close_price = tick.bid if pos.type == 0 else tick.ask

            request = {
                "action": mt5.TRADE_ACTION_DEAL,
                "symbol": pos.symbol,
                "volume": pos.volume,
                "type": close_type,
                "position": ticket,
                "price": close_price,
                "deviation": 20,
                "magic": 123456,
                "comment": "TraderAI Close",
                "type_time": mt5.ORDER_TIME_GTC,
                "type_filling": mt5.ORDER_FILLING_IOC,
            }

            result = mt5.order_send(request)
            if result is None:
                return False, "Close returned None"

            if result.retcode != mt5.TRADE_RETCODE_DONE:
                return False, f"Close failed: retcode={result.retcode}"

            return True, "Position closed"

        loop = asyncio.get_event_loop()
        try:
            return await loop.run_in_executor(None, _do_close)
        except Exception as e:
            logger.error(f"Failed to close position: {e}")
            return False, str(e)

    async def close_all_positions(self) -> Tuple[int, List[str]]:
        """Close all open positions. Returns (closed_count, errors)."""
        # FR-021: Allow emergency close even if auth blocked
        # But if we can't even read positions, return error
        if self._auth_failure_blocked:
            return 0, ["Cannot close positions: MT5 authentication failed. Manual intervention required."]
        positions = await self.get_positions()
        closed = 0
        errors = []

        for pos in positions:
            success, msg = await self.close_position(pos["ticket"], pos["symbol"])
            if success:
                closed += 1
            else:
                errors.append(f"Failed to close {pos['symbol']} ticket={pos['ticket']}: {msg}")

        return closed, errors

    async def ping(self) -> bool:
        """Check if connection is alive."""
        def _ping():
            try:
                info = mt5.account_info()
                return info is not None
            except Exception:
                return False

        loop = asyncio.get_event_loop()
        try:
            result = await loop.run_in_executor(None, _ping)
            if result:
                self._connected = True
            return result
        except Exception:
            self._connected = False
            return False

    async def disconnect(self):
        """Shutdown MT5 connection."""
        self._running = False
        if self._heartbeat_task:
            self._heartbeat_task.cancel()
            self._heartbeat_task = None
        if self._reconnect_task:
            self._reconnect_task.cancel()
            self._reconnect_task = None
        if self._tick_stream_task:
            self._tick_stream_task.cancel()
            self._tick_stream_task = None

        def _shutdown():
            mt5.shutdown()

        loop = asyncio.get_event_loop()
        try:
            await loop.run_in_executor(None, _shutdown)
        except Exception as e:
            logger.error(f"Error during disconnect: {e}")
        finally:
            self._connected = False
            self._auth_failure_blocked = False
            logger.info("Disconnected from MT5")

    # --- Tick Streaming ---
    def on_tick(self, callback: Callable):
        """Register a tick callback."""
        if callback not in self._tick_callbacks:
            self._tick_callbacks.append(callback)

    def remove_tick_callback(self, callback: Callable):
        """Remove a tick callback."""
        if callback in self._tick_callbacks:
            self._tick_callbacks.remove(callback)

    async def start_tick_stream(self, symbols: List[str], interval_ms: float = 50.0):
        """Start streaming ticks for symbols at the given interval."""
        self._symbols_to_stream = symbols
        self._running = True

        async def _tick_loop():
            logger.info(f"Starting tick stream for {symbols} at {interval_ms}ms interval")
            while self._running and self._connected:
                for symbol in symbols:
                    try:
                        tick = await self.get_tick(symbol)
                        if tick:
                            # Notify callbacks
                            for cb in self._tick_callbacks:
                                try:
                                    if asyncio.iscoroutinefunction(cb):
                                        await cb(tick)
                                    else:
                                        cb(tick)
                                except Exception as e:
                                    logger.error(f"Tick callback error: {e}")
                    except Exception as e:
                        logger.error(f"Tick stream error for {symbol}: {e}")

                await asyncio.sleep(interval_ms / 1000.0)

        self._tick_stream_task = asyncio.create_task(_tick_loop())

    async def stop_tick_stream(self):
        """Stop the tick streaming loop."""
        self._running = False
        if self._tick_stream_task:
            self._tick_stream_task.cancel()
            self._tick_stream_task = None

    # --- Heartbeat ---
    async def start_heartbeat(self):
        """Start heartbeat check loop."""
        self._running = True

        async def _heartbeat_loop():
            while self._running:
                await asyncio.sleep(settings.mt5_heartbeat_interval)
                try:
                    alive = await self.ping()
                    if not alive and self._connected:
                        logger.warning("MT5 heartbeat failed, starting reconnection")
                        self._connected = False
                        asyncio.create_task(self._reconnect_with_backoff())
                    elif alive and not self._connected:
                        logger.info("MT5 connection restored")
                        self._connected = True
                except Exception as e:
                    logger.error(f"Heartbeat error: {e}")

        self._heartbeat_task = asyncio.create_task(_heartbeat_loop())

    async def _reconnect_with_backoff(self):
        """Exponential backoff reconnection."""
        base_delay = settings.mt5_reconnect_base_delay
        max_delay = settings.mt5_reconnect_max_delay
        attempt = 0
        max_attempts = settings.mt5_reconnect_attempts

        while attempt < max_attempts and not self._connected:
            delay = min(base_delay * (2 ** attempt), max_delay)
            logger.info(f"Reconnection attempt {attempt + 1}/{max_attempts} in {delay}s")
            await asyncio.sleep(delay)

            try:
                success = await self.initialize()
                if success:
                    logger.info("Reconnection successful")
                    return
            except Exception as e:
                logger.error(f"Reconnection attempt {attempt + 1} failed: {e}")

            attempt += 1

        logger.error(f"Failed to reconnect after {max_attempts} attempts.")
        self._connected = False

    async def get_auth_failure_count(self) -> int:
        """FR-021: Get number of authentication failures since last successful connection."""
        return self._auth_failure_count

    async def clear_auth_block(self):
        """FR-021: Manually clear auth block state (e.g., after credentials are updated externally)."""
        if not self._connected:
            self._auth_failure_blocked = False
            self._auth_failure_count = 0
            logger.info("Auth block cleared — waiting for reconnection")
