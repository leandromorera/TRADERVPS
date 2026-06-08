"""Risk management engine — position sizing, loss tracking, exposure limits."""

from decimal import Decimal
from datetime import datetime, timezone, timedelta
from typing import Optional, Dict, Any

from src.config import settings
from src.logger import get_logger

logger = get_logger("risk_engine")


class RiskEngine:
    """
    Central risk management engine.
    Handles: position sizing, daily/weekly loss tracking,
    drawdown monitoring, per-symbol exposure, SL enforcement.
    """

    def __init__(self, system_state_provider=None):
        self._state = system_state_provider

    def calculate_position_size(
        self,
        account_balance: Decimal,
        risk_percent: Decimal,
        stop_loss_pips: Decimal,
        pip_value: Decimal,
        min_lot: Decimal,
        max_lot: Decimal,
        lot_step: Decimal,
    ) -> Decimal:
        """
        Calculate optimal lot size based on risk parameters.
        risk_percent: 0.5% - 1% of account balance
        """
        if stop_loss_pips <= 0 or pip_value <= 0:
            return min_lot

        risk_amount = account_balance * (risk_percent / Decimal("100"))
        lot_size = risk_amount / (stop_loss_pips * pip_value)

        # Round to lot step
        lot_step_float = float(lot_step)
        lot_size_float = round(float(lot_size) / lot_step_float) * lot_step_float
        lot_size = Decimal(str(lot_size_float))

        # Clamp to min/max
        lot_size = max(min_lot, min(max_lot, lot_size))
        return lot_size

    async def check_daily_loss_limit(self, account_balance: Decimal, daily_pnl: Decimal) -> bool:
        """Check if daily loss limit has been reached. Returns True if blocked."""
        max_loss_pct = Decimal(str(settings.max_daily_loss_pct))
        max_loss_amount = account_balance * (max_loss_pct / Decimal("100"))

        if abs(daily_pnl) >= max_loss_amount and daily_pnl < 0:
            logger.warning(
                f"Daily loss limit reached: {float(daily_pnl):.2f} / {float(max_loss_amount):.2f}"
            )
            return True
        return False

    async def check_weekly_loss_limit(self, account_balance: Decimal, weekly_pnl: Decimal) -> bool:
        """Check if weekly loss limit has been reached. Returns True if blocked."""
        max_loss_pct = Decimal(str(settings.max_weekly_loss_pct))
        max_loss_amount = account_balance * (max_loss_pct / Decimal("100"))

        if abs(weekly_pnl) >= max_loss_amount and weekly_pnl < 0:
            logger.warning(
                f"Weekly loss limit reached: {float(weekly_pnl):.2f} / {float(max_loss_amount):.2f}"
            )
            return True
        return False

    async def check_drawdown_limit(self, account_balance: Decimal, equity: Decimal) -> bool:
        """Check if drawdown limit has been reached."""
        if account_balance <= 0:
            return False

        dd_pct = (account_balance - equity) / account_balance * Decimal("100")
        max_dd = Decimal(str(settings.backtest_max_drawdown))

        if dd_pct >= max_dd:
            logger.warning(f"Drawdown limit reached: {float(dd_pct):.1f}% / {float(max_dd):.1f}%")
            return True
        return False

    async def check_exposure_limit(
        self,
        symbol_exposure: Decimal,
        symbol_max_exposure: Decimal,
    ) -> bool:
        """Check if per-symbol exposure limit has been reached."""
        if symbol_exposure >= symbol_max_exposure:
            logger.warning(
                f"Symbol exposure limit reached: {float(symbol_exposure):.2f} / {float(symbol_max_exposure):.2f}"
            )
            return True
        return False

    def validate_stop_loss(self, stop_loss: Optional[float], direction: str, entry_price: float) -> bool:
        """
        Validate that stop loss is defined and on the correct side.
        Returns True if SL is valid.
        """
        if stop_loss is None or stop_loss <= 0:
            logger.warning("Stop loss not defined")
            return False

        if direction == "buy" and stop_loss >= entry_price:
            logger.warning(f"Stop loss {stop_loss} must be below entry {entry_price} for buy")
            return False
        elif direction == "sell" and stop_loss <= entry_price:
            logger.warning(f"Stop loss {stop_loss} must be above entry {entry_price} for sell")
            return False

        return True
