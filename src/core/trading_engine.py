"""
Trading Engine — the core signal-scan loop.

Periodically loads all active strategies, generates signals across their
configured symbols, runs each through the 3-stage validation pipeline,
and executes approved trades via MT5.

Without this loop, the pipeline infrastructure is never driven — no signals
are generated and no positions are opened automatically.
"""

import asyncio
from decimal import Decimal
from typing import Optional

from src.config import settings
from src.core.mtf_filter import MultiTimeframeFilter
from src.data.factory import TF_MINUTES
from src.data.provider import check_freshness
from src.db.repositories import StrategyConfigRepository
from src.logger import get_logger
from src.strategies.base import StrategyConfig, StrategyType
from src.strategies.strategies import STRATEGY_MAP

logger = get_logger("trading_engine")

# Timeframe scan priority: faster frames catch intraday moves first
_TF_PRIORITY = ["M15", "H1", "H4", "M5", "D1"]

# Target risk per trade as a fraction of account balance (0.7% = mid-range of 0.5–1%)
_TARGET_RISK_PCT = 0.7


def _compute_lot_size(
    entry: float,
    stop_loss: float,
    symbol: str,
    balance: float,
    min_lot: float = 0.01,
    max_lot: float = 100.0,
) -> Decimal:
    """
    Compute lot size so the trade risks exactly _TARGET_RISK_PCT of balance.
    Uses the same contract-size table as the risk agent to stay consistent.
    """
    SYMBOL_CONTRACT_SIZES = {
        "XAUUSD": 100,
        "XAGUSD": 5000,
        "XTIUSD": 1000,
    }
    pip_distance = abs(entry - stop_loss)
    if pip_distance == 0:
        return Decimal(str(min_lot))

    contract_size = SYMBOL_CONTRACT_SIZES.get(symbol, 100000)
    target_risk = balance * _TARGET_RISK_PCT / 100
    lot = target_risk / (pip_distance * contract_size)
    lot = max(min_lot, min(max_lot, round(lot, 2)))
    return Decimal(str(lot))


class TradingEngine:
    """
    Autonomous trading loop.

    Call ``start()`` from an asyncio background task. The loop runs every
    ``interval`` seconds, scanning all active strategies across their symbols.
    """

    def __init__(self, mt5_service, pipeline, session_factory, mode_manager):
        self._mt5 = mt5_service
        self._pipeline = pipeline
        self._session_factory = session_factory
        self._mode_manager = mode_manager
        self._mtf = MultiTimeframeFilter(mt5_service)
        self._running = False

    async def start(self, interval: int = 60) -> None:
        self._running = True
        logger.info(f"Trading engine started — scan interval {interval}s")
        while self._running:
            try:
                await self._scan_cycle()
            except Exception as exc:
                logger.error(f"Scan cycle error: {exc}", exc_info=True)
            await asyncio.sleep(interval)

    async def stop(self) -> None:
        self._running = False
        logger.info("Trading engine stopped")

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    async def _scan_cycle(self) -> None:
        """One full scan across all active strategies and their symbols."""
        mode = self._mode_manager.current_mode.value
        if mode in ("paused", "emergency"):
            logger.debug(f"Scan skipped — mode={mode}")
            return

        if not self._mt5.connector.is_connected:
            logger.warning("Scan skipped — MT5 not connected")
            return

        async with self._session_factory() as session:
            repo = StrategyConfigRepository(session)
            db_strategies = await repo.get_active()

        if not db_strategies:
            logger.debug("No active strategies in DB")
            return

        logger.info(f"Scan cycle: {len(db_strategies)} strategies")
        for db_strat in db_strategies:
            await self._run_strategy(db_strat)

    async def _run_strategy(self, db_strat) -> None:
        """Run one strategy across all its configured symbols."""
        strategy_class = STRATEGY_MAP.get(StrategyType(db_strat.type))
        if not strategy_class:
            logger.warning(f"Unknown strategy type '{db_strat.type}' — skipping")
            return

        # Pick best timeframe available for this strategy
        timeframe = next(
            (tf for tf in _TF_PRIORITY if tf in (db_strat.timeframes or [])),
            "H1",
        )

        config = StrategyConfig(
            id=str(db_strat.id),
            name=db_strat.name,
            type=StrategyType(db_strat.type),
            parameters=db_strat.parameters or {},
            filters=db_strat.filters or {},
            priority=db_strat.priority,
            symbols=db_strat.symbols or [],
            timeframes=db_strat.timeframes or [],
            is_active=db_strat.is_active,
            is_backtested=db_strat.is_backtested,
        )
        strategy_instance = strategy_class(config)

        for symbol in db_strat.symbols or []:
            await self._process_symbol(strategy_instance, config, db_strat, symbol, timeframe)

    async def _process_symbol(self, strategy, config, db_strat, symbol: str, timeframe: str) -> None:
        """Generate and process a signal for one strategy+symbol pair."""
        try:
            candles = await self._mt5.get_historical_data(symbol, timeframe, 200)
            if not candles or len(candles) < 60:
                logger.debug(f"Insufficient candles for {symbol}/{timeframe}: {len(candles) if candles else 0}")
                return

            # Reject stale data before generating any signal
            tf_minutes = TF_MINUTES.get(timeframe, 60)
            is_fresh, age_s, freshness_msg = check_freshness(candles, tf_minutes, symbol)
            if not is_fresh:
                logger.warning(f"Stale data — skipping {symbol}/{timeframe}: {freshness_msg}")
                return

            tick = await self._mt5.connector.get_tick(symbol)
            if not tick:
                logger.debug(f"No tick data for {symbol}")
                return

            bid = float(tick.get("bid", 0))
            ask = float(tick.get("ask", 0))
            if bid <= 0 or ask <= 0:
                return

            # Use mid-price as reference; strategies compute SL/TP relative to it
            mid_price = Decimal(str((bid + ask) / 2))
            spread = Decimal(str(ask - bid))

            signal = await strategy.generate_signal(symbol, candles, mid_price, spread)
            if not signal:
                logger.debug(f"No signal: {config.name}/{symbol}")
                return

            # Multi-timeframe trend alignment check
            # Only skip MTF check when entry timeframe is already H4 or slower
            if timeframe not in ("H4", "D1"):
                aligned, mtf_report = await self._mtf.check(symbol, signal.direction, entry_timeframe=timeframe)
                if not aligned:
                    logger.info(
                        f"MTF rejected {config.name}/{symbol} {signal.direction}: "
                        f"{mtf_report.get('agreements', 0)}/{len(mtf_report.get('tfs', {}))} TFs aligned"
                    )
                    return

            # Size the position to target _TARGET_RISK_PCT risk
            balance = float(settings.initial_balance)
            signal.lot_size = _compute_lot_size(
                entry=float(signal.entry_price),
                stop_loss=float(signal.stop_loss),
                symbol=symbol,
                balance=balance,
            )

            logger.info(
                f"Signal → {config.name}/{symbol} {signal.direction} "
                f"@ {signal.entry_price} conf={signal.confidence:.2f} lot={signal.lot_size}"
            )

            strategy_config_dict = {
                "id": str(db_strat.id),
                "name": db_strat.name,
                "type": db_strat.type,
                "parameters": db_strat.parameters or {},
                "is_backtested": db_strat.is_backtested,
            }

            async with self._session_factory() as session:
                pipeline_result = await self._pipeline.process_signal(
                    signal, strategy_config_dict, session
                )

            decision = pipeline_result.get("final_decision")
            if pipeline_result.get("approved"):
                await self._execute(signal, pipeline_result)
            else:
                logger.info(f"Signal rejected ({decision}): {config.name}/{symbol}")

        except Exception as exc:
            logger.error(f"Error in {config.name}/{symbol}: {exc}", exc_info=True)

    async def _execute(self, signal, pipeline_result: dict) -> None:
        """Send an approved signal to MT5 as a market order."""
        success, ticket, message = await self._mt5.execute_market_order(
            symbol=signal.symbol,
            direction=signal.direction,
            volume=float(signal.lot_size),
            sl=float(signal.stop_loss) if signal.stop_loss else None,
            tp=float(signal.take_profit) if signal.take_profit else None,
            comment=f"TraderAI:{signal.strategy_name[:18]}",
        )
        if success:
            logger.info(
                f"Trade executed ✓ {signal.symbol} {signal.direction} "
                f"lot={signal.lot_size} ticket={ticket}"
            )
        else:
            logger.error(f"Trade execution failed: {message} ({signal.symbol})")
