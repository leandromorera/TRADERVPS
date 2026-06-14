"""
yfinance DataProvider wrapper — fallback when no real-time API key is configured.

Delay: ~15 minutes during market hours for intraday data.
       Market-closed bars (weekends, holidays) will show age in hours/days.

For M15/M30 trading: NOT RECOMMENDED — 15-min delay = 1 full bar blind spot.
For H1/H4 trading:   ACCEPTABLE — 15-min delay is 6-25% of a bar period.
"""

import asyncio
from datetime import datetime, timezone
from typing import Dict, List, Optional

from src.data.provider import DataProvider
from src.logger import get_logger

logger = get_logger("yfinance_provider")

# Reuse the existing maps from paper_connector to avoid duplication
from src.mt5.paper_connector import SYMBOL_MAP, SPREADS, TF_MAP, _get_price, _get_ohlcv


class YFinanceProvider(DataProvider):
    """Wraps the existing yfinance functions as a DataProvider."""

    @property
    def name(self) -> str:
        return "yfinance"

    @property
    def typical_delay_seconds(self) -> int:
        return 900  # 15 minutes

    async def get_tick(self, symbol: str) -> Optional[Dict]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, _get_price, symbol)

    async def get_ohlcv(self, symbol: str, timeframe_minutes: int, count: int) -> Optional[List[Dict]]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, _get_ohlcv, symbol, timeframe_minutes, count)
