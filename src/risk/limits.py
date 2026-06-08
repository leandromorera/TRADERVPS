"""Risk limits configuration and enforcement."""

from decimal import Decimal
from dataclasses import dataclass
from typing import Optional


@dataclass
class RiskLimits:
    """Per-symbol and global risk limits."""
    # Per-trade limits
    risk_per_trade_min_pct: float = 0.5
    risk_per_trade_max_pct: float = 1.0

    # Daily/Weekly loss limits
    max_daily_loss_pct: float = 5.0
    max_weekly_loss_pct: float = 10.0

    # Drawdown limits
    max_drawdown_pct: float = 20.0

    # Position limits
    max_positions_open: int = 10
    max_positions_per_day: int = 20
    max_positions_per_symbol: int = 2

    # Backtest validation
    backtest_min_trades: int = 50
    backtest_min_profit_factor: float = 1.2

    # Default values
    default_balance: float = 100000.0


# Per-symbol exposure limits
SYMBOL_EXPOSURE_LIMITS = {
    "EURUSD": Decimal("50000.0"),
    "GBPUSD": Decimal("50000.0"),
    "USDJPY": Decimal("50000.0"),
    "XAUUSD": Decimal("100000.0"),
    "USDMXN": Decimal("30000.0"),
}

# Per-symbol max spread limits
SYMBOL_SPREAD_LIMITS = {
    "EURUSD": Decimal("30"),
    "GBPUSD": Decimal("35"),
    "USDJPY": Decimal("30"),
    "XAUUSD": Decimal("80"),
    "USDMXN": Decimal("150"),
}
