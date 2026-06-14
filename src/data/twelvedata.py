"""
Twelve Data REST provider — real-time forex/gold prices, free tier.

Setup (one-time):
  1. Register at https://twelvedata.com/register (no credit card)
  2. Copy your API key from the dashboard
  3. Add to .env:
       DATA_PROVIDER=twelvedata
       TWELVEDATA_API_KEY=your_key_here

Free tier limits:
  - 800 API credits / day
  - 8 credits / minute (hard rate cap)
  - /price       → 1 credit  (current mid-price)
  - /time_series → 1 credit  (up to 5000 OHLCV bars)

Credit budget with bar-aligned caching:
  OHLCV: spent only when a bar closes (M15 = at most 4/hour per symbol).
  Ticks: spent every scan cycle (default 60s). At 5 symbols that's 5/min —
         right at the 8/min cap. Add symbols or shorten the scan interval
         and you'll need a paid plan ($8/mo removes the daily cap entirely).

Symbol format:   EUR/USD  (slash separator, uppercase)
Interval codes:  1min  5min  15min  30min  1h  4h  1day
Values order:    newest first in the response — we reverse before returning.
"""

from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

import httpx

from src.data.provider import DataProvider
from src.logger import get_logger

logger = get_logger("twelvedata")

_BASE_URL = "https://api.twelvedata.com"

# MT5 symbol → Twelve Data symbol
TD_SYMBOLS: Dict[str, str] = {
    "EURUSD": "EUR/USD",
    "GBPUSD": "GBP/USD",
    "USDJPY": "USD/JPY",
    "USDCHF": "USD/CHF",
    "USDMXN": "USD/MXN",
    "XAUUSD": "XAU/USD",
    "AUDUSD": "AUD/USD",
    "USDCAD": "USD/CAD",
    "NZDUSD": "NZD/USD",
    "EURGBP": "EUR/GBP",
    "EURJPY": "EUR/JPY",
    "GBPJPY": "GBP/JPY",
}

# Timeframe in minutes → Twelve Data interval string
TD_INTERVALS: Dict[int, str] = {
    1:    "1min",
    5:    "5min",
    15:   "15min",
    30:   "30min",
    60:   "1h",
    240:  "4h",
    1440: "1day",
}

# Simulated spreads (Twelve Data REST doesn't expose bid/ask on free tier)
_SPREADS: Dict[str, float] = {
    "EURUSD": 0.00012, "GBPUSD": 0.00015, "USDJPY": 0.012,
    "USDMXN": 0.002,   "XAUUSD": 0.30,    "USDCHF": 0.00013,
    "AUDUSD": 0.00014, "USDCAD": 0.00013, "NZDUSD": 0.00020,
    "EURGBP": 0.00010, "EURJPY": 0.015,   "GBPJPY": 0.020,
}


def _parse_td_datetime(dt_str: str) -> datetime:
    """Parse '2024-01-15 14:00:00' → UTC datetime."""
    try:
        dt = datetime.strptime(dt_str, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        dt = datetime.strptime(dt_str, "%Y-%m-%d")
    return dt.replace(tzinfo=timezone.utc)


class TwelveDataProvider(DataProvider):
    """
    Real-time forex/gold data via Twelve Data REST API.

    Provides current price and historical OHLCV bars with ~1-5s delay
    (vs yfinance's 15-minute delay). No bid/ask spread from the API on
    the free tier — spread is synthesised from the typical-spread table.
    """

    def __init__(self, api_key: str):
        self._api_key = api_key
        self._params_base = {"apikey": api_key}

    @property
    def name(self) -> str:
        return "twelvedata"

    @property
    def typical_delay_seconds(self) -> int:
        return 5

    async def get_tick(self, symbol: str) -> Optional[Dict]:
        """Fetch current mid-price via /price endpoint (1 credit)."""
        td_sym = TD_SYMBOLS.get(symbol)
        if not td_sym:
            logger.warning(f"TwelveData: no mapping for {symbol}")
            return None

        url = f"{_BASE_URL}/price"
        params = {**self._params_base, "symbol": td_sym}

        try:
            async with httpx.AsyncClient(timeout=5) as client:
                resp = await client.get(url, params=params)
                resp.raise_for_status()
                data = resp.json()

            if data.get("status") == "error":
                logger.error(f"TwelveData price error for {symbol}: {data.get('message')}")
                return None

            price = float(data.get("price", 0))
            if price <= 0:
                return None

            spread = _SPREADS.get(symbol, 0.0002)
            return {
                "bid":    round(price - spread / 2, 6),
                "ask":    round(price + spread / 2, 6),
                "spread": spread,
                "time":   datetime.now(timezone.utc).isoformat(),
                "symbol": symbol,
            }

        except httpx.HTTPStatusError as e:
            if e.response.status_code == 429:
                logger.warning(f"TwelveData rate limit hit — reduce scan frequency or upgrade plan")
            else:
                logger.error(f"TwelveData price HTTP error for {symbol}: {e.response.status_code}")
            return None
        except Exception as e:
            logger.error(f"TwelveData tick fetch failed for {symbol}: {e}")
            return None

    async def get_ohlcv(
        self, symbol: str, timeframe_minutes: int, count: int
    ) -> Optional[List[Dict]]:
        """Fetch historical OHLCV bars via /time_series endpoint (1 credit)."""
        td_sym = TD_SYMBOLS.get(symbol)
        if not td_sym:
            logger.warning(f"TwelveData: no mapping for {symbol}")
            return None

        interval = TD_INTERVALS.get(timeframe_minutes)
        if not interval:
            logger.warning(f"TwelveData: unsupported timeframe {timeframe_minutes}min")
            return None

        url = f"{_BASE_URL}/time_series"
        params = {
            **self._params_base,
            "symbol":     td_sym,
            "interval":   interval,
            "outputsize": min(count, 5000),
            "type":       "price",        # midpoint prices for forex
        }

        try:
            async with httpx.AsyncClient(timeout=15) as client:
                resp = await client.get(url, params=params)
                resp.raise_for_status()
                data = resp.json()

            if data.get("status") == "error":
                logger.error(f"TwelveData OHLCV error for {symbol}/{interval}: {data.get('message')}")
                return None

            values = data.get("values", [])
            if not values:
                return None

            spread = _SPREADS.get(symbol, 0.0002)
            result = []
            # Values arrive newest-first — reverse so oldest is index 0
            for bar in reversed(values):
                ts = _parse_td_datetime(bar.get("datetime", ""))
                result.append({
                    "time":   ts,
                    "open":   float(bar.get("open",   0)),
                    "high":   float(bar.get("high",   0)),
                    "low":    float(bar.get("low",    0)),
                    "close":  float(bar.get("close",  0)),
                    "volume": int(float(bar.get("volume", 0))),
                    "spread": spread,
                })

            return result if result else None

        except httpx.HTTPStatusError as e:
            if e.response.status_code == 429:
                logger.warning(f"TwelveData rate limit hit — reduce scan frequency or upgrade plan")
            else:
                logger.error(f"TwelveData OHLCV HTTP error {symbol}/{interval}: {e.response.status_code}")
            return None
        except Exception as e:
            logger.error(f"TwelveData OHLCV fetch failed for {symbol}/{interval}: {e}")
            return None

    async def validate_credentials(self) -> Tuple[bool, str]:
        """
        Test the API key by fetching EURUSD price.
        Returns (ok, message).
        """
        url = f"{_BASE_URL}/api_usage"
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.get(url, params=self._params_base)
                resp.raise_for_status()
                data = resp.json()
            used = data.get("current_usage", "?")
            limit = data.get("plan_limit", "?")
            plan = data.get("plan", "?")
            msg = f"TwelveData connected — plan={plan} credits_used={used}/{limit}"
            logger.info(msg)
            return True, msg
        except Exception as e:
            msg = f"TwelveData credential validation failed: {e}"
            logger.error(msg)
            return False, msg
