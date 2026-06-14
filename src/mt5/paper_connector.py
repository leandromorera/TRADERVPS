"""Paper trading connector — real Forex data, simulated execution.

Provides the same interface as MT5Connector so the rest of the system
works unchanged. Used automatically when MT5 bridge is unavailable.

Data source: configured DataProvider (default: yfinance, 15-min delay;
             upgrade to OANDA for real-time zero-delay data).
Execution: virtual positions tracked in memory + DB.
"""

import asyncio
import logging
from datetime import datetime, timezone
from typing import Optional, Dict, Any, List, Tuple, Callable, TYPE_CHECKING

if TYPE_CHECKING:
    from src.data.provider import DataProvider

logger = logging.getLogger(__name__)

# yfinance symbol map: MT5 symbol → Yahoo Finance ticker
# All tickers ending in =X give the standard quote (how many quote-currency per base)
SYMBOL_MAP = {
    "EURUSD": "EURUSD=X",
    "GBPUSD": "GBPUSD=X",
    "USDJPY": "USDJPY=X",
    "USDMXN": "USDMXN=X",
    "XAUUSD": "GC=F",     # Gold futures (USD per troy oz ≈ XAUUSD)
    "USDCHF": "USDCHF=X",
    "AUDUSD": "AUDUSD=X",
    "USDCAD": "USDCAD=X",
    "NZDUSD": "NZDUSD=X",
}

# Typical spreads in pips for simulation
SPREADS = {
    "EURUSD": 0.00012, "GBPUSD": 0.00015, "USDJPY": 0.012,
    "USDMXN": 0.002,   "XAUUSD": 0.30,    "USDCHF": 0.00013,
    "AUDUSD": 0.00014, "USDCAD": 0.00013, "NZDUSD": 0.00020,
}

# MT5 timeframe int → yfinance interval string
TF_MAP = {
    1:    "1m",   5:    "5m",   15:   "15m",  30:  "30m",
    60:   "1h",   240:  "1h",   1440: "1d",   10080: "1wk",
}

# Contract size and pip value per lot for P&L simulation
CONTRACT_SIZE = 100_000  # standard lot
PIP_POSITION = {  # how many decimals is 1 pip
    "EURUSD": 4, "GBPUSD": 4, "USDJPY": 2, "USDMXN": 4,
    "XAUUSD": 1, "USDCHF": 4, "AUDUSD": 4, "USDCAD": 4, "NZDUSD": 4,
}


def _yf_ticker(symbol: str):
    """Get yfinance Ticker for an MT5 symbol."""
    import yfinance as yf
    yf_sym = SYMBOL_MAP.get(symbol, symbol + "=X")
    return yf.Ticker(yf_sym)


def _get_price(symbol: str) -> Optional[Dict[str, float]]:
    """Fetch current bid/ask for a symbol (blocking, run in executor)."""
    try:
        ticker = _yf_ticker(symbol)
        info = ticker.fast_info
        price = info.last_price
        if not price:
            return None
        spread = SPREADS.get(symbol, 0.0002)
        bid = round(price - spread / 2, 5)
        ask = round(price + spread / 2, 5)
        return {
            "bid": bid, "ask": ask, "spread": spread,
            "time": datetime.now(timezone.utc).isoformat(),
            "symbol": symbol,
        }
    except Exception as e:
        logger.debug(f"Price fetch error for {symbol}: {e}")
        return None


def _get_ohlcv(symbol: str, timeframe: int, count: int) -> Optional[List[Dict]]:
    """Fetch OHLCV bars (blocking, run in executor)."""
    try:
        import yfinance as yf
        yf_sym = SYMBOL_MAP.get(symbol, symbol + "=X")
        interval = TF_MAP.get(timeframe, "1h")

        # Determine period to fetch enough bars
        tf_minutes = timeframe
        total_minutes = tf_minutes * count * 1.5  # buffer
        if total_minutes <= 60 * 24 * 7:
            period = "7d"
        elif total_minutes <= 60 * 24 * 30:
            period = "30d"
        elif total_minutes <= 60 * 24 * 60:
            period = "60d"
        else:
            period = "1y"

        df = yf.download(yf_sym, period=period, interval=interval,
                         progress=False, auto_adjust=True)
        if df is None or df.empty:
            return None
        df = df.tail(count)

        result = []
        for ts, row in df.iterrows():
            result.append({
                "time": ts.to_pydatetime().replace(tzinfo=timezone.utc)
                        if ts.tzinfo is None else ts.to_pydatetime(),
                "open":   float(row["Open"]),
                "high":   float(row["High"]),
                "low":    float(row["Low"]),
                "close":  float(row["Close"]),
                "volume": int(row.get("Volume", 0)),
                "spread": int(SPREADS.get(symbol, 0.0002) * 10000),
            })
        return result
    except Exception as e:
        logger.error(f"OHLCV fetch error for {symbol}: {e}")
        return None


class PaperConnector:
    """Drop-in replacement for MT5Connector backed by a DataProvider + paper trades."""

    def __init__(self, data_provider: "Optional[DataProvider]" = None):
        self._connected = False
        self._login_mode = "trading"
        self._running = False
        self._tick_callbacks: List[Callable] = []
        self._symbols_to_stream: List[str] = []
        self._tick_stream_task: Optional[asyncio.Task] = None
        self._heartbeat_task: Optional[asyncio.Task] = None
        self._reconnect_task = None
        self._auth_failure_count = 0
        self._auth_failure_blocked = False
        # Paper positions: ticket → position dict
        self._positions: Dict[int, Dict[str, Any]] = {}
        self._next_ticket = 100001
        # Account state
        self._balance = 100_000.0
        self._equity = 100_000.0
        # Pluggable data source — None means use legacy yfinance functions directly
        self._provider: "Optional[DataProvider]" = data_provider

    @property
    def is_connected(self) -> bool:
        return self._connected

    @property
    def login_mode(self) -> str:
        return self._login_mode

    @property
    def is_auth_blocked(self) -> bool:
        return self._auth_failure_blocked

    async def initialize(self) -> bool:
        """Connect to the data feed (OANDA or yfinance)."""
        provider_name = self._provider.name if self._provider else "yfinance"
        logger.info(f"Paper connector: connecting via {provider_name}…")
        try:
            tick = await self.get_tick("EURUSD")
            if tick is None:
                logger.warning(f"Paper connector: could not fetch EURUSD price via {provider_name} — network issue?")
            self._connected = True
            self._auth_failure_blocked = False
            logger.info(f"Paper connector ready ({provider_name})")
            return True
        except Exception as e:
            logger.error(f"Paper connector init failed: {e}")
            self._connected = True  # allow startup even if network is temporarily down
            return True

    async def initialize_readonly(self) -> bool:
        return await self.initialize()

    async def get_account_info(self) -> Optional[Dict[str, Any]]:
        # Update equity based on open position P&L
        floating = sum(p.get("profit", 0) for p in self._positions.values())
        self._equity = round(self._balance + floating, 2)
        return {
            "balance": self._balance,
            "equity": self._equity,
            "margin": sum(p.get("margin", 0) for p in self._positions.values()),
            "free_margin": self._equity,
            "margin_level": 0.0,
            "currency": "USD",
            "name": "Leandro Morera",
            "server": "MetaQuotes-Demo (Paper)",
            "login": 108028173,
        }

    async def get_symbol_info(self, symbol: str) -> Optional[Dict[str, Any]]:
        digits = PIP_POSITION.get(symbol, 4)
        spread = SPREADS.get(symbol, 0.0002)
        return {
            "name": symbol, "digits": digits,
            "spread": int(spread * 10 ** digits),
            "trade_mode": 0, "min_lot": 0.01, "max_lot": 100.0,
            "lot_step": 0.01, "contract_size": CONTRACT_SIZE,
            "point": 10 ** (-digits), "tick_size": 10 ** (-digits),
            "tick_value": 10.0, "margin_initial": 1000.0, "margin_maintenance": 0.0,
        }

    async def get_tick(self, symbol: str) -> Optional[Dict[str, Any]]:
        if self._provider:
            return await self._provider.get_tick(symbol)
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, _get_price, symbol)

    async def get_rates(
        self, symbol: str, timeframe: int, count: int = 100
    ) -> Optional[List[Dict[str, Any]]]:
        if self._provider:
            return await self._provider.get_ohlcv(symbol, timeframe, count)
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, _get_ohlcv, symbol, timeframe, count)

    async def get_positions(self) -> List[Dict[str, Any]]:
        """Return current paper positions with updated P&L."""
        result = []
        for ticket, pos in self._positions.items():
            sym = pos["symbol"]
            tick = await self.get_tick(sym)
            if tick:
                current = tick["bid"] if pos["type"] == "buy" else tick["ask"]
                digits = PIP_POSITION.get(sym, 4)
                pip_val = 10 ** (-digits)
                if pos["type"] == "buy":
                    pips = (current - pos["open_price"]) / pip_val
                else:
                    pips = (pos["open_price"] - current) / pip_val
                profit = round(pips * pip_val * CONTRACT_SIZE * pos["volume"], 2)
                pos["current_price"] = current
                pos["profit"] = profit
            result.append(dict(pos))
        return result

    async def place_order(
        self,
        symbol: str,
        order_type: int,
        volume: float,
        price: Optional[float] = None,
        sl: Optional[float] = None,
        tp: Optional[float] = None,
        comment: str = "PaperTrader",
        magic: int = 123456,
    ) -> Tuple[bool, Optional[int], str]:
        tick = await self.get_tick(symbol)
        if not tick:
            return False, None, f"Cannot get price for {symbol}"

        is_buy = (order_type == 0)
        fill_price = tick["ask"] if is_buy else tick["bid"]
        ticket = self._next_ticket
        self._next_ticket += 1
        margin = fill_price * volume * CONTRACT_SIZE / 100  # 1% margin approx

        self._positions[ticket] = {
            "ticket": ticket, "symbol": symbol,
            "type": "buy" if is_buy else "sell",
            "volume": volume, "open_price": fill_price,
            "current_price": fill_price, "sl": sl or 0.0, "tp": tp or 0.0,
            "profit": 0.0, "swap": 0.0, "commission": round(-volume * 3.5, 2),
            "open_time": datetime.now(timezone.utc).isoformat(),
            "comment": comment, "margin": margin,
        }
        logger.info(f"Paper order filled: {symbol} {'BUY' if is_buy else 'SELL'} "
                    f"{volume} lots @ {fill_price} ticket={ticket}")
        return True, ticket, "Paper order executed"

    async def modify_position(
        self, ticket: int, sl: Optional[float] = None, tp: Optional[float] = None
    ) -> Tuple[bool, str]:
        if ticket not in self._positions:
            return False, f"Position #{ticket} not found"
        if sl is not None:
            self._positions[ticket]["sl"] = sl
        if tp is not None:
            self._positions[ticket]["tp"] = tp
        return True, "Position modified"

    async def close_position(
        self, ticket: int, symbol: Optional[str] = None
    ) -> Tuple[bool, str]:
        if ticket not in self._positions:
            return False, f"Position #{ticket} not found"
        pos = self._positions.pop(ticket)
        tick = await self.get_tick(pos["symbol"])
        if tick:
            close_price = tick["bid"] if pos["type"] == "buy" else tick["ask"]
            digits = PIP_POSITION.get(pos["symbol"], 4)
            pip_val = 10 ** (-digits)
            if pos["type"] == "buy":
                pips = (close_price - pos["open_price"]) / pip_val
            else:
                pips = (pos["open_price"] - close_price) / pip_val
            profit = round(pips * pip_val * CONTRACT_SIZE * pos["volume"], 2)
            self._balance = round(self._balance + profit, 2)
            logger.info(f"Paper position #{ticket} closed: profit={profit:+.2f}")
        return True, "Position closed"

    async def close_all_positions(self) -> Tuple[int, List[str]]:
        tickets = list(self._positions.keys())
        closed, errors = 0, []
        for ticket in tickets:
            ok, msg = await self.close_position(ticket)
            if ok:
                closed += 1
            else:
                errors.append(msg)
        return closed, errors

    async def ping(self) -> bool:
        return self._connected

    async def disconnect(self):
        self._running = False
        self._connected = False
        if self._tick_stream_task:
            self._tick_stream_task.cancel()
        if self._heartbeat_task:
            self._heartbeat_task.cancel()
        logger.info("Paper connector disconnected")

    def on_tick(self, callback: Callable):
        if callback not in self._tick_callbacks:
            self._tick_callbacks.append(callback)

    def remove_tick_callback(self, callback: Callable):
        if callback in self._tick_callbacks:
            self._tick_callbacks.remove(callback)

    async def start_tick_stream(self, symbols: List[str], interval_ms: float = 5000.0):
        """Stream ticks — poll data provider every 5 s (rate-limit friendly)."""
        self._symbols_to_stream = symbols
        self._running = True

        async def _loop():
            logger.info(f"Paper tick stream started for {symbols}")
            while self._running and self._connected:
                for sym in symbols:
                    try:
                        tick = await self.get_tick(sym)
                        if tick:
                            for cb in self._tick_callbacks:
                                try:
                                    if asyncio.iscoroutinefunction(cb):
                                        await cb(tick)
                                    else:
                                        cb(tick)
                                except Exception as e:
                                    logger.error(f"Tick cb error: {e}")
                    except Exception as e:
                        logger.error(f"Paper tick error {sym}: {e}")
                await asyncio.sleep(5)  # poll every 5 s

        self._tick_stream_task = asyncio.create_task(_loop())

    async def stop_tick_stream(self):
        self._running = False
        if self._tick_stream_task:
            self._tick_stream_task.cancel()

    async def start_heartbeat(self):
        pass  # always connected

    async def get_auth_failure_count(self) -> int:
        return 0

    async def clear_auth_block(self):
        pass
