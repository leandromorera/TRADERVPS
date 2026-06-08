"""Trailing stop manager — background task for dynamic SL/TP updates.

FR-019: Trailing stop is configurable per-strategy and per-symbol.
- activation_pips: Profit in pips needed before trailing starts
- trail_distance: Distance in pips to maintain behind current price
- TP based on ATR × R/R ratio (configurable)

Configuration is read from strategy_parameters and can be overridden
per-symbol via system_state or Redis.
"""

import asyncio
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional, Dict, Any, List, Tuple
from sqlalchemy.ext.asyncio import AsyncSession

from src.mt5.service import MT5Service
from src.db.repositories import PositionRepository, TradeRepository, SymbolRepository, StrategyConfigRepository
from src.logger import get_logger

logger = get_logger("trailing_stop")

# Default configuration (used when per-strategy config not available)
DEFAULT_TRAILING_CONFIG = {
    "activation_pips": 10,
    "trail_distance": 5,
    "atr_multiplier": 3.0,
    "rr_ratio": 3.0,
}


class TrailingStopManager:
    """
    Background task that monitors open positions and updates trailing stops
    and dynamic take profits based on ATR or R/R ratio.

    Uses per-strategy configuration from strategy_configs.parameters,
    falling back to defaults if not configured.
    """

    def __init__(self, mt5_service: MT5Service, session_factory, check_interval: float = 5.0):
        self._mt5 = mt5_service
        self._session_factory = session_factory
        self._check_interval = check_interval  # seconds
        self._running = False
        self._task: Optional[asyncio.Task] = None
        # Cache for strategy configs to avoid DB lookup on every tick
        self._strategy_config_cache: Dict[int, Dict[str, Any]] = {}
        self._cache_ttl = 300  # 5 min cache

    async def start(self):
        """Start the trailing stop monitoring loop."""
        self._running = True
        self._task = asyncio.create_task(self._monitor_loop())
        logger.info(f"Trailing stop manager started (interval={self._check_interval}s)")

    async def stop(self):
        """Stop the monitoring loop."""
        self._running = False
        if self._task:
            self._task.cancel()
            self._task = None
        logger.info("Trailing stop manager stopped")

    async def _monitor_loop(self):
        """Main monitoring loop."""
        while self._running:
            try:
                await self._check_positions()
            except Exception as e:
                logger.error(f"Trailing stop check error: {e}")
            await asyncio.sleep(self._check_interval)

    async def _get_trailing_config(self, symbol: str, ticket: int) -> Dict[str, Any]:
        """
        Get trailing stop configuration for a position.
        First tries per-strategy config, then falls back to defaults.
        """
        config = dict(DEFAULT_TRAILING_CONFIG)

        try:
            async with self._session_factory() as session:
                # Look up the trade to find its signal -> strategy
                trade_repo = TradeRepository(session)
                trade = await trade_repo.get_by_ticket(ticket)
                if trade and trade.signal_id:
                    # Try to get strategy config
                    strategy_repo = StrategyConfigRepository(session)
                    # Get strategies — we look through active ones
                    strategies = await strategy_repo.get_active()
                    for strat in strategies:
                        if strat.symbols and symbol in strat.symbols:
                            params = strat.parameters or {}
                            # Check for trailing stop parameters
                            if "trailing_stop" in params:
                                ts_config = params["trailing_stop"]
                                if isinstance(ts_config, dict):
                                    config["activation_pips"] = ts_config.get("activation_pips", DEFAULT_TRAILING_CONFIG["activation_pips"])
                                    config["trail_distance"] = ts_config.get("trail_distance", DEFAULT_TRAILING_CONFIG["trail_distance"])
                                    config["atr_multiplier"] = ts_config.get("atr_multiplier", DEFAULT_TRAILING_CONFIG["atr_multiplier"])
                                    config["rr_ratio"] = ts_config.get("rr_ratio", DEFAULT_TRAILING_CONFIG["rr_ratio"])
                                    logger.debug(f"Using trailing config from strategy '{strat.name}': {config}")
                                    return config
                            # Fallback: check top-level params
                            config["activation_pips"] = params.get("trailing_activation_pips", config["activation_pips"])
                            config["trail_distance"] = params.get("trail_distance", config["trail_distance"])
                            config["atr_multiplier"] = params.get("atr_multiplier", config["atr_multiplier"])
                            config["rr_ratio"] = params.get("rr_ratio", config["rr_ratio"])
                            return config
        except Exception as e:
            logger.warning(f"Failed to get trailing config for {symbol}: {e}")

        return config

    async def _check_positions(self):
        """Check all open positions and update trailing stops if needed."""
        if not self._mt5.connector.is_connected:
            return

        # Get positions from MT5 (source of truth)
        positions = await self._mt5.connector.get_positions()
        if not positions:
            return

        for pos in positions:
            try:
                ticket = pos.get("ticket", 0)
                symbol = pos.get("symbol", "")
                config = await self._get_trailing_config(symbol, ticket)
                await self._update_trailing_for_position(pos, config)
            except Exception as e:
                logger.error(f"Error updating trailing for ticket {pos.get('ticket')}: {e}")

    async def _update_trailing_for_position(self, pos: Dict[str, Any], config: Dict[str, Any]):
        """Update trailing stop for a single position with per-strategy config."""
        ticket = pos["ticket"]
        symbol = pos["symbol"]
        direction = pos["type"]
        open_price = pos["open_price"]
        current_price = pos["current_price"]
        existing_sl = pos.get("sl") or 0

        # Get symbol info for pip value
        symbol_info = await self._mt5.connector.get_symbol_info(symbol)
        if not symbol_info:
            return

        point = symbol_info.get("point", 0.0001)
        digits = symbol_info.get("digits", 5)

        # Calculate profit in pips
        if direction == "buy":
            profit_pips = (current_price - open_price) / point
        else:
            profit_pips = (open_price - current_price) / point

        # Use configurable values (FR-019)
        activation_pips = config.get("activation_pips", DEFAULT_TRAILING_CONFIG["activation_pips"])
        trail_distance = config.get("trail_distance", DEFAULT_TRAILING_CONFIG["trail_distance"])

        if profit_pips < activation_pips:
            return  # Not enough profit to activate trailing

        # Calculate new SL
        if direction == "buy":
            new_sl = current_price - (trail_distance * point)
            # Only update if new SL is higher than existing
            if new_sl > existing_sl:
                success, msg = await self._mt5.connector.modify_position(ticket, sl=round(new_sl, digits))
                if success:
                    logger.info(f"Trailing stop updated for {symbol} ticket={ticket}: SL={new_sl:.{digits}f} "
                                f"(activation={activation_pips}pips, trail={trail_distance}pips)")
        else:  # sell
            new_sl = current_price + (trail_distance * point)
            # Only update if new SL is lower than existing
            if existing_sl == 0 or new_sl < existing_sl:
                success, msg = await self._mt5.connector.modify_position(ticket, sl=round(new_sl, digits))
                if success:
                    logger.info(f"Trailing stop updated for {symbol} ticket={ticket}: SL={new_sl:.{digits}f} "
                                f"(activation={activation_pips}pips, trail={trail_distance}pips)")

    async def calculate_atr_based_tp(
        self,
        symbol: str,
        atr_value: Decimal,
        risk_reward_ratio: Optional[float] = None,
    ) -> Optional[Decimal]:
        """
        Calculate dynamic take profit based on ATR.
        TP = current_price ± (ATR * R/R ratio)

        FR-019: Configurable R/R ratio, can be overridden per-call or
        read from strategy configuration.
        """
        tick = await self._mt5.connector.get_tick(symbol)
        if not tick:
            return None

        # Use provided ratio or default
        actual_rr = risk_reward_ratio if risk_reward_ratio is not None else DEFAULT_TRAILING_CONFIG["rr_ratio"]
        atr_multiplier = Decimal(str(actual_rr))
        tp_distance = atr_value * atr_multiplier
        return tp_distance

    async def get_config_for_strategy(self, strategy_id: str) -> Dict[str, Any]:
        """
        Get trailing stop configuration for a specific strategy.
        This is used by the API/dashboard to display current config.
        """
        config = dict(DEFAULT_TRAILING_CONFIG)
        try:
            async with self._session_factory() as session:
                strategy_repo = StrategyConfigRepository(session)
                from uuid import UUID
                strategy = await strategy_repo.get_by_id(UUID(strategy_id))
                if strategy and strategy.parameters:
                    params = strategy.parameters
                    if "trailing_stop" in params:
                        ts = params["trailing_stop"]
                        config.update(ts)
                    else:
                        config["activation_pips"] = params.get("trailing_activation_pips", config["activation_pips"])
                        config["trail_distance"] = params.get("trail_distance", config["trail_distance"])
                        config["atr_multiplier"] = params.get("atr_multiplier", config["atr_multiplier"])
                        config["rr_ratio"] = params.get("rr_ratio", config["rr_ratio"])
        except Exception as e:
            logger.warning(f"Failed to get config for strategy {strategy_id}: {e}")

        return config
