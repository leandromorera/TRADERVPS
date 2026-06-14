"""
Market data provider abstraction.

Pluggable data sources ranked by quality:
  1. OANDA v20     — real-time, free practice account, best for forex
  2. Twelve Data   — real-time, free tier (800 credits/day), great for H1+
  3. yfinance      — ~15 min delay during market hours, good enough for H1/H4

Selection: set DATA_PROVIDER env var to 'oanda', 'twelvedata', or 'yfinance'.

Bar-Aligned Cache
-----------------
OHLCV bars only change when a new bar closes. An M15 bar opened at 13:00
is identical at 13:01 and at 13:14 — re-fetching 14 times per bar wastes
API quota and adds latency. The cache returns the stored data until the
current bar closes, then fetches fresh.

Freshness Validation
--------------------
During weekends or broker maintenance windows, the most recent candle may
be many hours old. The engine calls `check_freshness()` before trading to
avoid acting on stale structure.
"""

import asyncio
import math
from abc import ABC, abstractmethod
from datetime import datetime, timezone, timedelta
from typing import Dict, List, Optional, Tuple

from src.logger import get_logger

logger = get_logger("data_provider")

# Maximum allowed age of the most recent bar relative to the timeframe period.
# 1.5× the bar period means "the current bar might just be delayed,
# but 2× means the market is probably closed or data is broken."
MAX_BAR_AGE_MULTIPLIER = 2.5

# TF int (minutes) → human readable
TF_NAMES = {1: "M1", 5: "M5", 15: "M15", 30: "M30",
            60: "H1", 240: "H4", 1440: "D1"}


# ---------------------------------------------------------------------------
# Abstract base
# ---------------------------------------------------------------------------

class DataProvider(ABC):
    """Abstract market data provider."""

    @abstractmethod
    async def get_tick(self, symbol: str) -> Optional[Dict]:
        """Return current bid/ask/spread dict or None."""

    @abstractmethod
    async def get_ohlcv(self, symbol: str, timeframe_minutes: int, count: int) -> Optional[List[Dict]]:
        """Return list of OHLCV dicts ordered oldest→newest, or None."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Provider display name."""

    @property
    def typical_delay_seconds(self) -> int:
        """Typical data lag in seconds (used for freshness reporting)."""
        return 0


# ---------------------------------------------------------------------------
# Bar-aligned cache
# ---------------------------------------------------------------------------

class BarAlignedCache:
    """
    Caches OHLCV results until the current bar closes.

    A 15-minute bar that opened at 13:00 UTC is valid until 13:15 UTC.
    Fetching it 60 times during that window is pure waste.
    """

    def __init__(self):
        # key: (symbol, timeframe_minutes) → (data, expires_at_utc)
        self._cache: Dict[Tuple[str, int], Tuple[List[Dict], datetime]] = {}

    def get(self, symbol: str, tf_minutes: int) -> Optional[List[Dict]]:
        key = (symbol, tf_minutes)
        entry = self._cache.get(key)
        if not entry:
            return None
        data, expires = entry
        if datetime.now(timezone.utc) < expires:
            return data
        del self._cache[key]
        return None

    def set(self, symbol: str, tf_minutes: int, data: List[Dict]) -> None:
        now = datetime.now(timezone.utc)
        # Next bar boundary: round up to next multiple of tf_minutes
        minutes_since_epoch = int(now.timestamp() / 60)
        bars_elapsed = minutes_since_epoch // tf_minutes
        next_bar_epoch = (bars_elapsed + 1) * tf_minutes * 60
        expires = datetime.fromtimestamp(next_bar_epoch, tz=timezone.utc)
        # Safety margin: expire 30 seconds before bar close to allow re-fetch
        expires -= timedelta(seconds=30)
        self._cache[(symbol, tf_minutes)] = (data, expires)

    def invalidate(self, symbol: Optional[str] = None) -> None:
        if symbol:
            keys = [k for k in self._cache if k[0] == symbol]
            for k in keys:
                del self._cache[k]
        else:
            self._cache.clear()

    def age_seconds(self, symbol: str, tf_minutes: int) -> Optional[float]:
        """Return how old the cached data is, or None if not cached."""
        key = (symbol, tf_minutes)
        entry = self._cache.get(key)
        if not entry:
            return None
        data, expires = entry
        # Cache was set when the current bar started, expires at bar close
        bar_start = expires + timedelta(seconds=30) - timedelta(minutes=tf_minutes)
        return (datetime.now(timezone.utc) - bar_start).total_seconds()


# ---------------------------------------------------------------------------
# Freshness checker
# ---------------------------------------------------------------------------

def check_freshness(
    candles: List[Dict],
    tf_minutes: int,
    symbol: str,
) -> Tuple[bool, float, str]:
    """
    Check if the most recent candle is acceptably fresh.

    Returns:
        (is_fresh, age_seconds, human_readable_msg)
    """
    if not candles:
        return False, float("inf"), f"{symbol}: no candle data"

    last = candles[-1]
    ts = last.get("time")
    if not ts:
        return False, float("inf"), f"{symbol}: candle has no timestamp"

    if isinstance(ts, str):
        ts = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)

    age_s = (datetime.now(timezone.utc) - ts).total_seconds()
    max_age_s = tf_minutes * 60 * MAX_BAR_AGE_MULTIPLIER
    is_fresh = age_s <= max_age_s

    tf_name = TF_NAMES.get(tf_minutes, f"{tf_minutes}m")
    msg = (
        f"{symbol}/{tf_name}: last bar is {_fmt_age(age_s)} old"
        f" (max allowed: {_fmt_age(max_age_s)})"
        f" — {'OK' if is_fresh else 'STALE'}"
    )
    return is_fresh, age_s, msg


def _fmt_age(seconds: float) -> str:
    if seconds < 120:
        return f"{int(seconds)}s"
    if seconds < 3600:
        return f"{int(seconds/60)}m"
    if seconds < 86400:
        return f"{seconds/3600:.1f}h"
    return f"{seconds/86400:.1f}d"


# ---------------------------------------------------------------------------
# Caching data provider wrapper
# ---------------------------------------------------------------------------

class CachingProvider(DataProvider):
    """
    Wraps any DataProvider with a bar-aligned OHLCV cache.
    Tick data is never cached (always fresh).
    """

    def __init__(self, inner: DataProvider):
        self._inner = inner
        self._cache = BarAlignedCache()

    @property
    def name(self) -> str:
        return f"{self._inner.name}+cache"

    @property
    def typical_delay_seconds(self) -> int:
        return self._inner.typical_delay_seconds

    async def get_tick(self, symbol: str) -> Optional[Dict]:
        return await self._inner.get_tick(symbol)

    async def get_ohlcv(self, symbol: str, timeframe_minutes: int, count: int) -> Optional[List[Dict]]:
        cached = self._cache.get(symbol, timeframe_minutes)
        if cached is not None:
            logger.debug(f"Cache hit: {symbol}/{TF_NAMES.get(timeframe_minutes, timeframe_minutes)}")
            return cached
        data = await self._inner.get_ohlcv(symbol, timeframe_minutes, count)
        if data:
            self._cache.set(symbol, timeframe_minutes, data)
        return data

    def invalidate(self, symbol: Optional[str] = None) -> None:
        self._cache.invalidate(symbol)


# ---------------------------------------------------------------------------
# Audit report
# ---------------------------------------------------------------------------

async def audit_data_freshness(provider: DataProvider, symbols: List[str], timeframes: List[int]) -> Dict:
    """
    Run a latency/freshness audit for all symbol×TF combos.
    Returns a report dict with per-symbol results.
    Useful to call at startup to surface data quality issues early.
    """
    report = {"provider": provider.name, "typical_delay_s": provider.typical_delay_seconds, "symbols": {}}
    worst_age = 0.0
    all_fresh = True

    for sym in symbols:
        report["symbols"][sym] = {"timeframes": {}, "tick": None}
        try:
            tick = await provider.get_tick(sym)
            report["symbols"][sym]["tick"] = {
                "bid": tick.get("bid") if tick else None,
                "ask": tick.get("ask") if tick else None,
                "ok": tick is not None,
            }
        except Exception as e:
            report["symbols"][sym]["tick"] = {"ok": False, "error": str(e)}

        for tf in timeframes:
            tf_name = TF_NAMES.get(tf, f"{tf}m")
            try:
                candles = await provider.get_ohlcv(sym, tf, 5)  # minimal fetch for audit
                is_fresh, age_s, msg = check_freshness(candles or [], tf, sym)
                report["symbols"][sym]["timeframes"][tf_name] = {
                    "age_s": round(age_s, 1),
                    "fresh": is_fresh,
                    "msg": msg,
                }
                if age_s > worst_age:
                    worst_age = age_s
                if not is_fresh:
                    all_fresh = False
                logger.info(f"DATA AUDIT — {msg}")
            except Exception as e:
                report["symbols"][sym]["timeframes"][tf_name] = {"error": str(e), "fresh": False}
                all_fresh = False

    report["worst_age_s"] = round(worst_age, 1)
    report["worst_age_human"] = _fmt_age(worst_age)
    report["all_fresh"] = all_fresh
    if not all_fresh:
        logger.warning(f"DATA AUDIT FAILED — worst delay: {_fmt_age(worst_age)} (provider={provider.name})")
    else:
        logger.info(f"DATA AUDIT PASSED — worst delay: {_fmt_age(worst_age)} (provider={provider.name})")
    return report
