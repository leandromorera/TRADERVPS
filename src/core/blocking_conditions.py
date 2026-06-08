"""Ten blocking conditions checker — gate before any trade execution."""

import uuid
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from typing import Optional, Dict, Any, List, Tuple

from src.exceptions import (
    NoConnectionError, SpreadOutOfBounds, DrawdownLimitExceeded,
    DailyLossExceeded, NewsBlockError, StopLossNotDefined,
    RiskLimitExceeded, StrategyNotApproved, ModeBlockError,
    LowLiquidityError, TraderBaseError,
)


class BlockingConditionResult:
    """Result of a blocking condition check."""

    def __init__(self):
        self.blocked: bool = False
        self.reasons: List[str] = []
        self.severity: str = "info"  # info, warning, critical

    def add_block(self, reason: str, severity: str = "critical"):
        self.blocked = True
        self.reasons.append(reason)
        if severity == "critical":
            self.severity = "critical"
        elif self.severity != "critical" and severity == "warning":
            self.severity = "warning"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "blocked": self.blocked,
            "reasons": self.reasons,
            "severity": self.severity,
        }


class BlockingConditionsChecker:
    """
    Validates all 10 blocking conditions before trade execution.
    Order: (1) MT5 connection → (2) spread → (3) drawdown → (4) daily loss →
    (5) news → (6) SL defined → (7) lot risk → (8) backtest approved →
    (9) mode → (10) liquidity

    FR-014: Non-backtested strategies are blocked in automatic AND semiautomatic
    modes. They are only allowed in demo and paper_trading modes.
    """

    def __init__(self, system_state_provider):
        """
        system_state_provider: object with methods to fetch current system state.
        """
        self._state = system_state_provider

    async def check_all(
        self,
        symbol: str,
        direction: str,
        lot_size: Optional[Decimal] = None,
        stop_loss: Optional[float] = None,
        strategy_type: Optional[str] = None,
        strategy_id: Optional[str] = None,
    ) -> BlockingConditionResult:
        """Run all 10 blocking condition checks."""
        result = BlockingConditionResult()

        # (1) MT5 Connection
        await self._check_connection(result)

        if result.blocked:
            return result

        # (2) Spread within limit
        await self._check_spread(result, symbol)

        # (3) Drawdown within limit
        await self._check_drawdown(result)

        # (4) Daily loss not exceeded
        await self._check_daily_loss(result)

        # (5) No T1/T2 news nearby
        await self._check_news(result, symbol)

        # (6) SL defined
        self._check_stop_loss(result, stop_loss)

        # (7) Lot within risk
        await self._check_lot_risk(result, lot_size)

        # (8) Strategy backtest approved (for automatic AND semiautomatic modes)
        if strategy_type or strategy_id:
            await self._check_backtest_approved(result, strategy_type, strategy_id)

        # (9) Mode not pause/emergency
        await self._check_mode(result)

        # (10) Sufficient liquidity
        await self._check_liquidity(result, symbol)

        return result

    async def _check_connection(self, result: BlockingConditionResult):
        """(1) MT5 connection active."""
        connected = await self._state.is_mt5_connected()
        if not connected:
            result.add_block("MT5 connection is not active", "critical")

    async def _check_spread(self, result: BlockingConditionResult, symbol: str):
        """(2) Spread within limit for symbol."""
        spread_info = await self._state.get_spread_info(symbol)
        if spread_info:
            current = spread_info.get("current", 0)
            max_allowed = spread_info.get("max_allowed", 999999)
            if current > max_allowed:
                result.add_block(
                    f"Spread {current} exceeds max {max_allowed} for {symbol}",
                    "warning",
                )

    async def _check_drawdown(self, result: BlockingConditionResult):
        """(3) Drawdown within limit."""
        dd_info = await self._state.get_drawdown_info()
        if dd_info:
            dd_pct = dd_info.get("current_drawdown_pct", 0)
            max_dd = dd_info.get("max_drawdown_pct", 100)
            if dd_pct >= max_dd:
                result.add_block(
                    f"Drawdown {dd_pct:.1f}% exceeds limit {max_dd:.1f}%",
                    "critical",
                )

    async def _check_daily_loss(self, result: BlockingConditionResult):
        """(4) Daily loss not exceeded."""
        loss_info = await self._state.get_daily_loss_info()
        if loss_info:
            current_loss_pct = loss_info.get("current_loss_pct", 0)
            max_daily_loss = loss_info.get("max_daily_loss_pct", 5)
            if current_loss_pct >= max_daily_loss:
                result.add_block(
                    f"Daily loss {current_loss_pct:.1f}% exceeds limit {max_daily_loss:.1f}%",
                    "critical",
                )

    async def _check_news(self, result: BlockingConditionResult, symbol: str):
        """(5) No T1/T2 news events near trading time."""
        news_block = await self._state.get_news_block_for_symbol(symbol)
        if news_block:
            result.add_block(
                f"News event blocking: {news_block.get('title', 'Unknown')} "
                f"(impact={news_block.get('impact_level', 'T1')})",
                "critical",
            )

    def _check_stop_loss(self, result: BlockingConditionResult, stop_loss: Optional[float]):
        """(6) Stop loss defined."""
        if stop_loss is None or stop_loss == 0:
            result.add_block("Stop loss not defined", "critical")

    async def _check_lot_risk(self, result: BlockingConditionResult, lot_size: Optional[Decimal]):
        """(7) Lot size within risk parameters."""
        if lot_size is None:
            return
        risk_info = await self._state.get_risk_limits()
        if risk_info:
            max_lot = risk_info.get("max_lot_for_risk", None)
            if max_lot is not None and lot_size > max_lot:
                result.add_block(
                    f"Lot size {lot_size} exceeds risk limit {max_lot}",
                    "warning",
                )

    async def _check_backtest_approved(
        self, result: BlockingConditionResult,
        strategy_type: Optional[str], strategy_id: Optional[str],
    ):
        """
        (8) Strategy has approved backtest for automatic AND semiautomatic modes.
        FR-014: Non-backtested strategies only allowed in demo or paper_trading.
        """
        current_mode = await self._state.get_current_mode()
        # Block in automatic AND semiautomatic modes — not just automatic
        if current_mode in ("automatic", "semiautomatic") and strategy_id:
            is_approved = await self._state.is_strategy_backtested(strategy_id)
            if not is_approved:
                result.add_block(
                    f"Strategy {strategy_type or strategy_id} has not passed backtesting. "
                    f"Non-backtested strategies are only allowed in demo or paper_trading modes (FR-014).",
                    "critical",
                )

    async def _check_mode(self, result: BlockingConditionResult):
        """(9) Mode is not pause or emergency."""
        current_mode = await self._state.get_current_mode()
        if current_mode in ("paused", "emergency"):
            result.add_block(
                f"Operation mode '{current_mode}' blocks execution",
                "critical",
            )

    async def _check_liquidity(self, result: BlockingConditionResult, symbol: str):
        """(10) Sufficient liquidity."""
        liquidity_info = await self._state.get_liquidity_info(symbol)
        if liquidity_info:
            is_liquid = liquidity_info.get("is_liquid", True)
            if not is_liquid:
                result.add_block(
                    f"Insufficient liquidity for {symbol}",
                    "warning",
                )
