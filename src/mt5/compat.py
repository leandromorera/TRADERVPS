"""MetaTrader5 compatibility shim.

On Windows: uses the official MetaTrader5 package directly.
On Linux/macOS: uses mt5linux, which connects to a bridge server running on a
Windows machine (or Wine). Start the bridge on Windows with:
    pip install mt5linux
    python -m mt5linux --port 18812
Then set MT5_BRIDGE_HOST=<windows-ip> in .env.
"""

import sys
import logging

logger = logging.getLogger(__name__)

# MT5 constants (used by the rest of the codebase regardless of platform)
ORDER_TYPE_BUY = 0
ORDER_TYPE_SELL = 1
ORDER_TYPE_BUY_LIMIT = 2
ORDER_TYPE_SELL_LIMIT = 3
ORDER_TYPE_BUY_STOP = 4
ORDER_TYPE_SELL_STOP = 5

TRADE_ACTION_DEAL = 1
TRADE_ACTION_SLTP = 5

ORDER_TIME_GTC = 0
ORDER_TIME_DAY = 1
ORDER_TIME_SPECIFIED = 2
ORDER_TIME_SPECIFIED_DAY = 3

ORDER_FILLING_FOK = 0
ORDER_FILLING_IOC = 1
ORDER_FILLING_RETURN = 2

TRADE_RETCODE_DONE = 10009

TIMEFRAME_M1 = 1
TIMEFRAME_M5 = 5
TIMEFRAME_M15 = 15
TIMEFRAME_M30 = 30
TIMEFRAME_H1 = 60
TIMEFRAME_H4 = 240
TIMEFRAME_D1 = 1440
TIMEFRAME_W1 = 10080
TIMEFRAME_MN1 = 43200

_MT5_AVAILABLE = False
_stub_instance = None


class _StubMT5:
    """Returned when neither MetaTrader5 nor mt5linux bridge is reachable."""

    ORDER_TYPE_BUY = ORDER_TYPE_BUY
    ORDER_TYPE_SELL = ORDER_TYPE_SELL
    ORDER_TYPE_BUY_LIMIT = ORDER_TYPE_BUY_LIMIT
    ORDER_TYPE_SELL_LIMIT = ORDER_TYPE_SELL_LIMIT
    ORDER_TYPE_BUY_STOP = ORDER_TYPE_BUY_STOP
    ORDER_TYPE_SELL_STOP = ORDER_TYPE_SELL_STOP
    TRADE_ACTION_DEAL = TRADE_ACTION_DEAL
    TRADE_ACTION_SLTP = TRADE_ACTION_SLTP
    ORDER_TIME_GTC = ORDER_TIME_GTC
    ORDER_TIME_DAY = ORDER_TIME_DAY
    ORDER_TIME_SPECIFIED = ORDER_TIME_SPECIFIED
    ORDER_TIME_SPECIFIED_DAY = ORDER_TIME_SPECIFIED_DAY
    ORDER_FILLING_FOK = ORDER_FILLING_FOK
    ORDER_FILLING_IOC = ORDER_FILLING_IOC
    ORDER_FILLING_RETURN = ORDER_FILLING_RETURN
    TRADE_RETCODE_DONE = TRADE_RETCODE_DONE
    TIMEFRAME_M1 = TIMEFRAME_M1
    TIMEFRAME_M5 = TIMEFRAME_M5
    TIMEFRAME_M15 = TIMEFRAME_M15
    TIMEFRAME_M30 = TIMEFRAME_M30
    TIMEFRAME_H1 = TIMEFRAME_H1
    TIMEFRAME_H4 = TIMEFRAME_H4
    TIMEFRAME_D1 = TIMEFRAME_D1
    TIMEFRAME_W1 = TIMEFRAME_W1
    TIMEFRAME_MN1 = TIMEFRAME_MN1

    def _err(self, *a, **kw):
        raise RuntimeError(
            "MT5 bridge not reachable. "
            "On Windows run: python -m mt5linux --port 18812  "
            "then set MT5_BRIDGE_HOST=<windows-ip> in .env"
        )

    initialize = login = shutdown = account_info = _err
    symbol_info = symbol_info_tick = _err
    copy_rates_from_pos = positions_get = order_send = _err

    def last_error(self, *a, **kw):
        return (1, "MT5 bridge not reachable")

    def version(self):
        return (0, 0, 0)


def _get_mt5():
    global _stub_instance

    # --- Windows: use the official package directly ---
    if sys.platform == "win32":
        try:
            import MetaTrader5 as real_mt5
            logger.info("MetaTrader5 loaded (Windows native)")
            return real_mt5
        except ImportError:
            logger.warning("On Windows but MetaTrader5 not installed — pip install MetaTrader5")
            raise

    # --- Linux/macOS: try mt5linux bridge ---
    try:
        from src.config import settings
        host = settings.mt5_bridge_host
        port = settings.mt5_bridge_port
    except Exception:
        host, port = "127.0.0.1", 18812

    try:
        from mt5linux import MetaTrader5 as LinuxMT5
        mt5 = LinuxMT5(host=host, port=port)
        logger.info(f"mt5linux loaded — bridge at {host}:{port}")
        return mt5
    except Exception as exc:
        logger.warning(
            f"mt5linux could not connect to bridge at {host}:{port}: {exc}. "
            "Using stub. Set MT5_BRIDGE_HOST=<windows-ip> in .env and run "
            "'python -m mt5linux --port 18812' on the Windows machine."
        )
        if _stub_instance is None:
            _stub_instance = _StubMT5()
        return _stub_instance


_mt5_module = _get_mt5()

for _attr in dir(_mt5_module):
    if not _attr.startswith('_') or _attr == '__version__':
        globals()[_attr] = getattr(_mt5_module, _attr)
