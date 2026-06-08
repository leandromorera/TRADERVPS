"""Backtesting engine that runs strategies against historical data."""

import uuid
import asyncio
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from typing import Optional, Dict, Any, List
from sqlalchemy.ext.asyncio import AsyncSession

import numpy as np
import pandas as pd

from src.config import settings
from src.db.models import BacktestResult, MarketCandle, StrategyConfig, Symbol
from src.db.repositories import (
    MarketCandleRepository, StrategyConfigRepository,
    SymbolRepository, BacktestResultRepository,
)
from src.strategies.base import SignalResult, StrategyType
from src.strategies.strategies import STRATEGY_MAP
from src.backtesting.metrics import BacktestMetricsCalculator
from src.logger import get_logger

logger = get_logger("backtesting")


class BacktestError(Exception):
    """Backtesting operation error."""
    pass


class BacktestEngine:
    """
    Offline backtesting engine using historical data from PostgreSQL.
    Runs strategies against historical candles and calculates performance metrics.
    """

    def __init__(self):
        self._running = False

    async def run_backtest(
        self,
        strategy_id: str,
        symbol_name: str,
        timeframe: str,
        date_from: datetime,
        date_to: datetime,
        session: AsyncSession,
        parameters: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Run a full backtest for a strategy on historical data.
        Must complete < 5 min for 1 year M15 data.
        """
        start_time = datetime.now(timezone.utc)
        logger.info(
            f"Starting backtest: strategy={strategy_id}, symbol={symbol_name}, "
            f"tf={timeframe}, from={date_from.isoformat()}, to={date_to.isoformat()}"
        )

        # Get DB entities
        symbol_repo = SymbolRepository(session)
        symbol_db = await symbol_repo.get_by_name(symbol_name)
        if not symbol_db:
            raise BacktestError(f"Symbol {symbol_name} not found")

        strategy_repo = StrategyConfigRepository(session)
        strategy_db = await strategy_repo.get_by_id(strategy_id)
        if not strategy_db:
            raise BacktestError(f"Strategy {strategy_id} not found")

        # Get historical candles
        candle_repo = MarketCandleRepository(session)
        candles = await candle_repo.get_candles(
            symbol_id=symbol_db.id,
            timeframe=timeframe,
            from_time=date_from,
            to_time=date_to,
        )

        if not candles or len(candles) < 50:
            raise BacktestError(
                f"Insufficient historical data: found {len(candles)} candles, need at least 50"
            )

        logger.info(f"Loaded {len(candles)} candles for backtesting")

        # Initialize strategy
        strategy_type = StrategyType(strategy_db.type)
        strategy_class = STRATEGY_MAP.get(strategy_type)
        if not strategy_class:
            raise BacktestError(f"Unknown strategy type: {strategy_type}")

        # Create config for the strategy
        from src.strategies.base import StrategyConfig as StratConfig
        strat_config = StratConfig(
            id=str(strategy_db.id),
            name=strategy_db.name,
            type=strategy_type,
            parameters=parameters or (strategy_db.parameters or {}),
            filters=strategy_db.filters or {},
            symbols=strategy_db.symbols or [],
            timeframes=strategy_db.timeframes or [],
            is_active=True,
            is_backtested=False,
        )
        strategy = strategy_class(strat_config)

        # Run simulation
        trades = await self._simulate_trades(
            strategy=strategy,
            candles=candles,
            symbol_name=symbol_name,
        )

        logger.info(f"Backtest generated {len(trades)} trades")

        # Calculate metrics
        calculator = BacktestMetricsCalculator()
        metrics = calculator.calculate(trades)

        # Create backtest result record
        result_id = uuid.uuid4()
        backtest_record = BacktestResult(
            id=result_id,
            strategy_id=strategy_db.id,
            symbol_id=symbol_db.id,
            timeframe=timeframe,
            date_from=date_from,
            date_to=date_to,
            total_trades=metrics["total_trades"],
            win_rate=Decimal(str(round(metrics["win_rate"], 2))),
            profit_factor=Decimal(str(round(metrics["profit_factor"], 2))),
            sharpe_ratio=Decimal(str(round(metrics["sharpe_ratio"], 4))),
            max_drawdown=Decimal(str(round(metrics["max_drawdown"], 2))),
            total_pnl=Decimal(str(round(metrics["total_pnl"], 2))),
            avg_profit=Decimal(str(round(metrics["avg_profit"], 2))),
            avg_loss=Decimal(str(round(metrics["avg_loss"], 2))),
            max_consecutive_losses=metrics["max_consecutive_losses"],
            results_detail={"trades": trades},
        )

        bt_repo = BacktestResultRepository(session)
        await bt_repo.save(backtest_record)

        # Update strategy's backtest status
        await strategy_repo.update_backtest_status(strategy_id, str(result_id), is_backtested=True)

        elapsed = (datetime.now(timezone.utc) - start_time).total_seconds()
        logger.info(
            f"Backtest completed in {elapsed:.1f}s: {metrics['total_trades']} trades, "
            f"WR={metrics['win_rate']:.1f}%, PF={metrics['profit_factor']:.2f}, "
            f"DD={metrics['max_drawdown']:.1f}%"
        )

        return {
            "id": str(result_id),
            "metrics": metrics,
            "trades": trades,
            "elapsed_seconds": elapsed,
        }

    async def _simulate_trades(
        self,
        strategy,
        candles: List[MarketCandle],
        symbol_name: str,
    ) -> List[Dict[str, Any]]:
        """
        Simulate trading on historical candle data.
        Walks through candles sequentially, generating signals at each step.
        """
        trades = []
        open_trade = None

        # Convert candles to dict format expected by strategies
        candle_dicts = []
        for c in candles:
            candle_dicts.append({
                "time": c.open_time,
                "open": float(c.open),
                "high": float(c.high),
                "low": float(c.low),
                "close": float(c.close),
                "volume": float(c.volume),
                "spread": float(c.spread_avg) if c.spread_avg else 0,
            })

        min_candles = 60  # Need minimum history for indicators

        for i in range(min_candles, len(candle_dicts)):
            current_candle = candle_dicts[i]
            current_price = Decimal(str(current_candle["close"]))
            current_spread = Decimal(str(current_candle.get("spread", 0)))

            # Generate signal using up-to-current data
            signal = await strategy.generate_signal(
                symbol=symbol_name,
                candles=candle_dicts[:i + 1],
                current_price=current_price,
                current_spread=current_spread,
            )

            if signal and signal.direction and open_trade is None:
                # Open a new trade
                entry_price = float(signal.entry_price)
                stop_loss = float(signal.stop_loss) if signal.stop_loss else None
                take_profit = float(signal.take_profit) if signal.take_profit else None

                open_trade = {
                    "entry_time": current_candle["time"].isoformat() if hasattr(current_candle["time"], 'isoformat') else str(current_candle["time"]),
                    "entry_price": entry_price,
                    "direction": signal.direction,
                    "stop_loss": stop_loss,
                    "take_profit": take_profit,
                    "volume": float(signal.lot_size),
                }

            elif open_trade is not None:
                # Check if we need to close the trade
                close_reason = None
                close_price = None
                high = current_candle["high"]
                low = current_candle["low"]
                close = current_candle["close"]

                if open_trade["direction"] == "buy":
                    # Check stop loss
                    if open_trade["stop_loss"] and low <= open_trade["stop_loss"]:
                        close_reason = "stop_loss"
                        close_price = open_trade["stop_loss"]
                    # Check take profit
                    elif open_trade["take_profit"] and high >= open_trade["take_profit"]:
                        close_reason = "take_profit"
                        close_price = open_trade["take_profit"]
                    # Check reverse signal
                    elif signal and signal.direction == "sell":
                        close_reason = "reverse_signal"
                        close_price = close
                else:  # sell
                    if open_trade["stop_loss"] and high >= open_trade["stop_loss"]:
                        close_reason = "stop_loss"
                        close_price = open_trade["stop_loss"]
                    elif open_trade["take_profit"] and low <= open_trade["take_profit"]:
                        close_reason = "take_profit"
                        close_price = open_trade["take_profit"]
                    elif signal and signal.direction == "buy":
                        close_reason = "reverse_signal"
                        close_price = close

                if close_reason:
                    entry = open_trade["entry_price"]
                    close_price = close_price or close

                    if open_trade["direction"] == "buy":
                        pnl = (close_price - entry) * open_trade["volume"] * 100000
                    else:
                        pnl = (entry - close_price) * open_trade["volume"] * 100000

                    trades.append({
                        **open_trade,
                        "exit_time": current_candle["time"].isoformat() if hasattr(current_candle["time"], 'isoformat') else str(current_candle["time"]),
                        "exit_price": close_price,
                        "profit": round(pnl, 2),
                        "close_reason": close_reason,
                    })

                    open_trade = None

        # Close any remaining open trade at last price
        if open_trade and candle_dicts:
            last = candle_dicts[-1]
            close_price = float(last["close"])
            entry = open_trade["entry_price"]

            if open_trade["direction"] == "buy":
                pnl = (close_price - entry) * open_trade["volume"] * 100000
            else:
                pnl = (entry - close_price) * open_trade["volume"] * 100000

            trades.append({
                **open_trade,
                "exit_time": last["time"].isoformat() if hasattr(last["time"], 'isoformat') else str(last["time"]),
                "exit_price": close_price,
                "profit": round(pnl, 2),
                "close_reason": "end_of_data",
            })

        return trades
