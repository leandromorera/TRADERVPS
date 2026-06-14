"""Base strategy class and signal result model."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
from typing import Optional, List, Dict, Any


class StrategyType(str, Enum):
    EMA_CROSSOVER = "ema_crossover"
    RSI_TREND = "rsi_trend"
    MACD = "macd"
    BOLLINGER = "bollinger"
    BREAKOUT = "breakout"
    MEAN_REVERSION = "mean_reversion"
    PRICE_ACTION = "price_action"


@dataclass
class SignalResult:
    """Result from a strategy signal generation."""
    strategy_id: str
    strategy_name: str
    symbol: str
    direction: str  # "buy" or "sell"
    entry_price: Decimal
    stop_loss: Decimal
    take_profit: Optional[Decimal] = None
    confidence: float = 0.0
    lot_size: Decimal = Decimal("0.01")
    metadata: Dict[str, Any] = field(default_factory=dict)
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def is_valid(self) -> bool:
        """Check if signal has basic required fields."""
        return (
            self.direction in ("buy", "sell")
            and self.entry_price > 0
            and self.stop_loss > 0
        )


@dataclass
class StrategyConfig:
    """Strategy configuration."""
    id: str
    name: str
    type: StrategyType
    parameters: Dict[str, Any] = field(default_factory=dict)
    filters: Dict[str, Any] = field(default_factory=dict)
    priority: int = 0
    symbols: List[str] = field(default_factory=list)
    timeframes: List[str] = field(default_factory=list)
    is_active: bool = False
    is_backtested: bool = False


class BaseStrategy(ABC):
    """Base class for all trading strategies."""

    def __init__(self, config: StrategyConfig):
        self.config = config
        self.type = config.type

    @abstractmethod
    async def generate_signal(
        self,
        symbol: str,
        candles: List[Dict[str, Any]],
        current_price: Decimal,
        current_spread: Decimal,
    ) -> Optional[SignalResult]:
        """Generate a trading signal based on strategy logic."""
        pass

    def apply_filters(
        self,
        signal: SignalResult,
        atr_value: Optional[Decimal] = None,
        current_spread: Optional[Decimal] = None,
    ) -> bool:
        """Apply common filters to the signal."""
        filters = self.config.filters
        if not filters:
            return True

        # ATR volatility filter
        if atr_value and filters.get("max_atr"):
            if atr_value > Decimal(str(filters["max_atr"])):
                return False

        # Spread filter
        if current_spread and filters.get("max_spread"):
            if current_spread > Decimal(str(filters["max_spread"])):
                return False

        # Time filter — accepts list [start_hour, end_hour] or dict {"start": "HH:MM", "end": "HH:MM"}
        now = datetime.now(timezone.utc)
        trading_hours = filters.get("trading_hours")
        if trading_hours:
            hour = now.hour
            if isinstance(trading_hours, dict):
                start_h = int(str(trading_hours.get("start", "0:00")).split(":")[0])
                end_h = int(str(trading_hours.get("end", "23:00")).split(":")[0])
            else:
                start_h, end_h = int(trading_hours[0]), int(trading_hours[1])
            if end_h < start_h:  # overnight window e.g. 22:00–06:00
                if not (hour >= start_h or hour < end_h):
                    return False
            else:
                if not (start_h <= hour < end_h):
                    return False

        return True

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
        """Calculate position size based on risk management."""
        risk_amount = account_balance * (risk_percent / Decimal("100"))
        if stop_loss_pips <= 0 or pip_value <= 0:
            return min_lot

        lot_size = risk_amount / (stop_loss_pips * pip_value)
        # Round to lot step
        lot_size = Decimal(str(round(float(lot_size / lot_step))) * float(lot_step))
        # Clamp to min/max
        lot_size = max(min_lot, min(max_lot, lot_size))
        return lot_size
