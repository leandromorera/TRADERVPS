"""
OANDA v20 Real-Time Data Provider.

OANDA offers free practice accounts with real-time streaming prices and
historical candles with zero artificial delay — the closest thing to
exchange-quality data for retail forex traders without a paid subscription.

Setup (one-time):
  1. Create free practice account at https://www.oanda.com/register/
  2. Go to Manage API Access → Generate API Token
  3. Add to .env:
       OANDA_API_KEY=your_token_here
       OANDA_ACCOUNT_ID=your_account_id
       OANDA_PRACTICE=true   # false for live account

Symbol mapping (MT5 → OANDA):
  EURUSD → EUR_USD   GBPUSD → GBP_USD   USDJPY → USD_JPY
  XAUUSD → XAU_USD   USDMXN → USD_MXN

Granularity codes accepted by OANDA:
  M1 M2 M4 M5 M10 M15 M30 H1 H2 H3 H4 H6 H8 H12 D W M

Rate limit: 120 requests/second per token — effectively unlimited for us.
Historical data: all of OANDA's stored history, no artificial delay.
"""

from datetime import datetime, timezone
from typing import Dict, List, Optional

import httpx

from src.data.provider import DataProvider
from src.logger import get_logger

logger = get_logger("oanda")

# OANDA API endpoints
_PRACTICE_URL = "https://api-fxpractice.oanda.com"
_LIVE_URL = "https://api-fxtrade.oanda.com"

# MT5 symbol → OANDA instrument name
OANDA_SYMBOLS: Dict[str, str] = {
    "EURUSD": "EUR_USD",
    "GBPUSD": "GBP_USD",
    "USDJPY": "USD_JPY",
    "USDCHF": "USD_CHF",
    "USDMXN": "USD_MXN",
    "XAUUSD": "XAU_USD",   # Spot gold
    "AUDUSD": "AUD_USD",
    "USDCAD": "USD_CAD",
    "NZDUSD": "NZD_USD",
    "EURGBP": "EUR_GBP",
    "EURJPY": "EUR_JPY",
    "GBPJPY": "GBP_JPY",
}

# Timeframe in minutes → OANDA granularity string
OANDA_GRANULARITY: Dict[int, str] = {
    1:    "M1",
    5:    "M5",
    15:   "M15",
    30:   "M30",
    60:   "H1",
    240:  "H4",
    1440: "D",
}

# Typical spreads for OANDA practice (pip units)
_SPREADS = {
    "EURUSD": 0.00012, "GBPUSD": 0.00015, "USDJPY": 0.012,
    "USDMXN": 0.002,   "XAUUSD": 0.30,    "USDCHF": 0.00013,
    "AUDUSD": 0.00014, "USDCAD": 0.00013, "NZDUSD": 0.00020,
}


class OANDAProvider(DataProvider):
    """
    Real-time forex data via OANDA v20 REST API.

    Provides zero-delay OHLCV candles and live bid/ask pricing.
    Requires a free OANDA practice (or live) account.
    """

    def __init__(self, api_key: str, account_id: str, practice: bool = True):
        self._api_key = api_key
        self._account_id = account_id
        self._base_url = _PRACTICE_URL if practice else _LIVE_URL
        self._headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        self._env = "practice" if practice else "live"

    @property
    def name(self) -> str:
        return f"oanda-{self._env}"

    @property
    def typical_delay_seconds(self) -> int:
        return 0  # Truly real-time

    async def get_tick(self, symbol: str) -> Optional[Dict]:
        """Fetch current bid/ask from OANDA pricing endpoint."""
        instrument = OANDA_SYMBOLS.get(symbol)
        if not instrument:
            logger.warning(f"OANDA: no mapping for symbol {symbol}")
            return None

        url = f"{self._base_url}/v3/accounts/{self._account_id}/pricing"
        params = {"instruments": instrument}

        try:
            async with httpx.AsyncClient(timeout=5) as client:
                resp = await client.get(url, headers=self._headers, params=params)
                resp.raise_for_status()
                data = resp.json()

            prices = data.get("prices", [])
            if not prices:
                return None

            p = prices[0]
            bids = p.get("bids", [])
            asks = p.get("asks", [])
            bid = float(bids[0]["price"]) if bids else 0.0
            ask = float(asks[0]["price"]) if asks else 0.0
            spread = round(ask - bid, 6)

            return {
                "bid": bid,
                "ask": ask,
                "spread": spread,
                "time": p.get("time", datetime.now(timezone.utc).isoformat()),
                "symbol": symbol,
                "tradeable": p.get("tradeable", True),
            }
        except httpx.HTTPStatusError as e:
            logger.error(f"OANDA pricing error for {symbol}: {e.response.status_code} {e.response.text[:200]}")
            return None
        except Exception as e:
            logger.error(f"OANDA tick fetch failed for {symbol}: {e}")
            return None

    async def get_ohlcv(self, symbol: str, timeframe_minutes: int, count: int) -> Optional[List[Dict]]:
        """Fetch historical candles from OANDA — no artificial delay."""
        instrument = OANDA_SYMBOLS.get(symbol)
        if not instrument:
            logger.warning(f"OANDA: no mapping for symbol {symbol}")
            return None

        granularity = OANDA_GRANULARITY.get(timeframe_minutes)
        if not granularity:
            logger.warning(f"OANDA: unsupported timeframe {timeframe_minutes}min")
            return None

        url = f"{self._base_url}/v3/instruments/{instrument}/candles"
        params = {
            "count": min(count, 5000),
            "granularity": granularity,
            "price": "M",   # midpoint candles (bid+ask)/2
        }

        try:
            async with httpx.AsyncClient(timeout=15) as client:
                resp = await client.get(url, headers=self._headers, params=params)
                resp.raise_for_status()
                data = resp.json()

            candles_raw = data.get("candles", [])
            if not candles_raw:
                return None

            result = []
            spread = _SPREADS.get(symbol, 0.0002)
            for c in candles_raw:
                if not c.get("complete", True):
                    # Skip the currently-forming (incomplete) bar
                    continue
                mid = c.get("mid", {})
                ts_str = c.get("time", "")
                ts = datetime.fromisoformat(ts_str.replace("Z", "+00:00")) if ts_str else datetime.now(timezone.utc)
                result.append({
                    "time":   ts,
                    "open":   float(mid.get("o", 0)),
                    "high":   float(mid.get("h", 0)),
                    "low":    float(mid.get("l", 0)),
                    "close":  float(mid.get("c", 0)),
                    "volume": int(c.get("volume", 0)),
                    "spread": spread,
                })

            return result if result else None

        except httpx.HTTPStatusError as e:
            logger.error(f"OANDA candle error {symbol}/{granularity}: {e.response.status_code} {e.response.text[:200]}")
            return None
        except Exception as e:
            logger.error(f"OANDA OHLCV fetch failed for {symbol}/{granularity}: {e}")
            return None

    async def validate_credentials(self) -> bool:
        """Test credentials and print account summary."""
        url = f"{self._base_url}/v3/accounts/{self._account_id}/summary"
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.get(url, headers=self._headers)
                resp.raise_for_status()
                data = resp.json()
            acc = data.get("account", {})
            logger.info(
                f"OANDA connected — account={self._account_id} "
                f"currency={acc.get('currency')} "
                f"balance={acc.get('balance')} "
                f"env={self._env}"
            )
            return True
        except Exception as e:
            logger.error(f"OANDA credential validation failed: {e}")
            return False
