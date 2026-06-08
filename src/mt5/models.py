"""Data models for MT5 connector."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Optional


@dataclass
class TickData:
    """Real-time tick data from MT5."""
    symbol: str
    bid: Decimal
    ask: Decimal
    spread: Decimal
    volume: Decimal
    tick_timestamp: datetime
    received_at: datetime


@dataclass
class OrderResult:
    """Result of an order operation."""
    ticket: Optional[int]
    retcode: int
    comment: str
    executed_price: Optional[Decimal]
    executed_volume: Optional[Decimal]
    error_description: Optional[str] = None

    @property
    def success(self) -> bool:
        return self.retcode == 10009  # TRADE_RETCODE_DONE


@dataclass
class AccountInfo:
    """Account information from MT5."""
    login: int
    server: str
    balance: Decimal
    equity: Decimal
    margin: Decimal
    free_margin: Decimal
    currency: str
    margin_level: Optional[Decimal] = None
    leverage: Optional[int] = None


@dataclass
class PositionInfo:
    """Position information from MT5."""
    ticket: int
    symbol: str
    type: int  # 0=buy, 1=sell
    volume: Decimal
    price_open: Decimal
    price_current: Decimal
    sl: Optional[Decimal]
    tp: Optional[Decimal]
    profit: Decimal
    swap: Decimal
    commission: Decimal
    open_time: datetime
    magic: int
    comment: str
