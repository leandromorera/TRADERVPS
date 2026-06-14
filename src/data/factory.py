"""Build the configured DataProvider from application settings."""

from src.data.provider import CachingProvider, DataProvider
from src.logger import get_logger

logger = get_logger("data_factory")

# Timeframe string → minutes (matches MT5 service naming)
TF_MINUTES = {
    "M1": 1, "M5": 5, "M15": 15, "M30": 30,
    "H1": 60, "H4": 240, "D1": 1440,
}

# Symbols and timeframes used for the startup audit
AUDIT_SYMBOLS = ["EURUSD", "XAUUSD", "USDJPY"]
AUDIT_TIMEFRAMES = [15, 30, 60, 240]  # M15, M30, H1, H4


def build_provider() -> CachingProvider:
    """
    Construct and return the configured DataProvider wrapped in a bar-aligned cache.

    Priority (set DATA_PROVIDER in .env):
      1. 'oanda'      — real-time, free practice account
      2. 'twelvedata' — ~5s delay, 800 credits/day free tier
      3. 'yfinance'   — 15-min delay, no API key needed (default)

    The returned provider is always a CachingProvider so callers never worry
    about cache management.
    """
    from src.config import settings

    provider_name = settings.data_provider.lower()

    if provider_name == "oanda":
        if not settings.oanda_api_key or not settings.oanda_account_id:
            logger.warning(
                "DATA_PROVIDER=oanda but OANDA_API_KEY / OANDA_ACCOUNT_ID not set — "
                "falling back to yfinance (15-min delay)."
            )
            inner = _build_yfinance()
        else:
            inner = _build_oanda(settings)

    elif provider_name == "twelvedata":
        if not settings.twelvedata_api_key:
            logger.warning(
                "DATA_PROVIDER=twelvedata but TWELVEDATA_API_KEY not set — "
                "falling back to yfinance (15-min delay)."
            )
            inner = _build_yfinance()
        else:
            inner = _build_twelvedata(settings)

    else:
        if provider_name != "yfinance":
            logger.warning(f"Unknown DATA_PROVIDER='{provider_name}', defaulting to yfinance")
        inner = _build_yfinance()

    provider = CachingProvider(inner)
    logger.info(f"Data provider: {provider.name} (typical delay: {inner.typical_delay_seconds}s)")
    return provider


def _build_oanda(settings) -> DataProvider:
    from src.data.oanda import OANDAProvider
    return OANDAProvider(
        api_key=settings.oanda_api_key,
        account_id=settings.oanda_account_id,
        practice=settings.oanda_practice,
    )


def _build_twelvedata(settings) -> DataProvider:
    from src.data.twelvedata import TwelveDataProvider
    return TwelveDataProvider(api_key=settings.twelvedata_api_key)


def _build_yfinance() -> DataProvider:
    from src.data.yfinance_provider import YFinanceProvider
    return YFinanceProvider()
