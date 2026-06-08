"""Implementation of all 7 trading strategies."""

from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional, List, Dict, Any

import numpy as np
import pandas as pd
from src.strategies import ta_compat as ta

from src.logger import get_logger
from src.strategies.base import BaseStrategy, StrategyConfig, SignalResult, StrategyType

logger = get_logger("strategies")


class EMACrossoverStrategy(BaseStrategy):
    """EMA Crossover strategy (20/50)."""

    def __init__(self, config: StrategyConfig):
        super().__init__(config)
        self.fast_period = config.parameters.get("fast_period", 20)
        self.slow_period = config.parameters.get("slow_period", 50)

    async def generate_signal(
        self,
        symbol: str,
        candles: List[Dict[str, Any]],
        current_price: Decimal,
        current_spread: Decimal,
    ) -> Optional[SignalResult]:
        if len(candles) < self.slow_period + 10:
            return None

        close_prices = [float(c["close"]) for c in candles]
        df = pd.DataFrame({"close": close_prices})

        ema_fast = ta.ema(df["close"], length=self.fast_period)
        ema_slow = ta.ema(df["close"], length=self.slow_period)

        if ema_fast is None or ema_slow is None:
            return None

        ema_fast_values = ema_fast.dropna().values
        ema_slow_values = ema_slow.dropna().values

        if len(ema_fast_values) < 2 or len(ema_slow_values) < 2:
            return None

        # Cross detection
        prev_fast = ema_fast_values[-2]
        prev_slow = ema_slow_values[-2]
        curr_fast = ema_fast_values[-1]
        curr_slow = ema_slow_values[-1]

        # Calculate ATR for SL/TP
        atr = ta.atr(
            pd.DataFrame({"high": [float(c["high"]) for c in candles]}).squeeze(),
            pd.DataFrame({"low": [float(c["low"]) for c in candles]}).squeeze(),
            pd.DataFrame({"close": close_prices}).squeeze(),
            length=14,
        )
        atr_value = Decimal(str(atr.dropna().values[-1])) if atr is not None and len(atr.dropna()) > 0 else Decimal("0.001")

        direction = None
        if prev_fast <= prev_slow and curr_fast > curr_slow:
            direction = "buy"
        elif prev_fast >= prev_slow and curr_fast < curr_slow:
            direction = "sell"

        if direction is None:
            return None

        sl_distance = atr_value * Decimal("2")
        tp_distance = atr_value * Decimal("3")

        if direction == "buy":
            sl = current_price - sl_distance
            tp = current_price + tp_distance
        else:
            sl = current_price + sl_distance
            tp = current_price - tp_distance

        signal = SignalResult(
            strategy_id=self.config.id,
            strategy_name=self.config.name,
            symbol=symbol,
            direction=direction,
            entry_price=current_price,
            stop_loss=sl,
            take_profit=tp,
            confidence=0.7,
        )

        if self.apply_filters(signal, atr_value, current_spread):
            return signal
        return None


class RSITrendStrategy(BaseStrategy):
    """RSI + Trend strategy."""

    def __init__(self, config: StrategyConfig):
        super().__init__(config)
        self.rsi_period = config.parameters.get("rsi_period", 14)
        self.oversold = config.parameters.get("oversold", 30)
        self.overbought = config.parameters.get("overbought", 70)

    async def generate_signal(
        self,
        symbol: str,
        candles: List[Dict[str, Any]],
        current_price: Decimal,
        current_spread: Decimal,
    ) -> Optional[SignalResult]:
        if len(candles) < self.rsi_period + 10:
            return None

        close_prices = [float(c["close"]) for c in candles]
        df = pd.DataFrame({"close": close_prices})

        rsi = ta.rsi(df["close"], length=self.rsi_period)
        if rsi is None or len(rsi.dropna()) < 2:
            return None

        rsi_values = rsi.dropna().values
        current_rsi = rsi_values[-1]
        prev_rsi = rsi_values[-2]

        # Trend confirmation with EMA 200
        ema_200 = ta.ema(df["close"], length=200)
        trend_up = ema_200 is not None and len(ema_200.dropna()) > 0 and current_price > Decimal(str(ema_200.dropna().values[-1]))

        atr = ta.atr(
            pd.DataFrame({"high": [float(c["high"]) for c in candles]}).squeeze(),
            pd.DataFrame({"low": [float(c["low"]) for c in candles]}).squeeze(),
            pd.DataFrame({"close": close_prices}).squeeze(),
            length=14,
        )
        atr_value = Decimal(str(atr.dropna().values[-1])) if atr is not None and len(atr.dropna()) > 0 else Decimal("0.001")

        direction = None
        confidence = 0.0

        # RSI oversold bounce with uptrend
        if current_rsi < self.oversold and prev_rsi >= current_rsi and trend_up:
            direction = "buy"
            confidence = 0.65
        # RSI overbought drop with downtrend
        elif current_rsi > self.overbought and prev_rsi <= current_rsi and not trend_up:
            direction = "sell"
            confidence = 0.65
        # RSI crosses above oversold
        elif prev_rsi <= self.oversold and current_rsi > self.oversold and trend_up:
            direction = "buy"
            confidence = 0.6
        # RSI crosses below overbought
        elif prev_rsi >= self.overbought and current_rsi < self.overbought and not trend_up:
            direction = "sell"
            confidence = 0.6

        if direction is None:
            return None

        sl_distance = atr_value * Decimal("2")
        tp_distance = atr_value * Decimal("3")

        sl = (current_price - sl_distance) if direction == "buy" else (current_price + sl_distance)
        tp = (current_price + tp_distance) if direction == "buy" else (current_price - tp_distance)

        signal = SignalResult(
            strategy_id=self.config.id,
            strategy_name=self.config.name,
            symbol=symbol,
            direction=direction,
            entry_price=current_price,
            stop_loss=sl,
            take_profit=tp,
            confidence=confidence,
        )

        if self.apply_filters(signal, atr_value, current_spread):
            return signal
        return None


class MACDStrategy(BaseStrategy):
    """MACD strategy."""

    def __init__(self, config: StrategyConfig):
        super().__init__(config)
        self.fast = config.parameters.get("fast", 12)
        self.slow = config.parameters.get("slow", 26)
        self.signal = config.parameters.get("signal", 9)

    async def generate_signal(
        self,
        symbol: str,
        candles: List[Dict[str, Any]],
        current_price: Decimal,
        current_spread: Decimal,
    ) -> Optional[SignalResult]:
        if len(candles) < self.slow + self.signal + 10:
            return None

        close_prices = [float(c["close"]) for c in candles]
        df = pd.DataFrame({"close": close_prices})

        macd = ta.macd(df["close"], fast=self.fast, slow=self.slow, signal=self.signal)
        if macd is None:
            return None

        macd_line = macd[f"MACD_{self.fast}_{self.slow}_{self.signal}"].dropna().values
        signal_line = macd[f"MACDs_{self.fast}_{self.slow}_{self.signal}"].dropna().values
        histogram = macd[f"MACDh_{self.fast}_{self.slow}_{self.signal}"].dropna().values

        if len(macd_line) < 2 or len(signal_line) < 2:
            return None

        atr = ta.atr(
            pd.DataFrame({"high": [float(c["high"]) for c in candles]}).squeeze(),
            pd.DataFrame({"low": [float(c["low"]) for c in candles]}).squeeze(),
            pd.DataFrame({"close": close_prices}).squeeze(),
            length=14,
        )
        atr_value = Decimal(str(atr.dropna().values[-1])) if atr is not None and len(atr.dropna()) > 0 else Decimal("0.001")

        direction = None
        confidence = 0.0

        # MACD line crosses above signal line
        if macd_line[-2] <= signal_line[-2] and macd_line[-1] > signal_line[-1]:
            direction = "buy"
            confidence = 0.7
        # MACD line crosses below signal line
        elif macd_line[-2] >= signal_line[-2] and macd_line[-1] < signal_line[-1]:
            direction = "sell"
            confidence = 0.7
        # Histogram reversal (weaker signal)
        elif len(histogram) >= 3:
            if histogram[-3] < 0 and histogram[-2] < 0 and histogram[-1] > histogram[-2]:
                direction = "buy"
                confidence = 0.5
            elif histogram[-3] > 0 and histogram[-2] > 0 and histogram[-1] < histogram[-2]:
                direction = "sell"
                confidence = 0.5

        if direction is None:
            return None

        sl_distance = atr_value * Decimal("2")
        tp_distance = atr_value * Decimal("3")

        sl = (current_price - sl_distance) if direction == "buy" else (current_price + sl_distance)
        tp = (current_price + tp_distance) if direction == "buy" else (current_price - tp_distance)

        signal = SignalResult(
            strategy_id=self.config.id,
            strategy_name=self.config.name,
            symbol=symbol,
            direction=direction,
            entry_price=current_price,
            stop_loss=sl,
            take_profit=tp,
            confidence=confidence,
        )

        if self.apply_filters(signal, atr_value, current_spread):
            return signal
        return None


class BollingerBandsStrategy(BaseStrategy):
    """Bollinger Bands strategy."""

    def __init__(self, config: StrategyConfig):
        super().__init__(config)
        self.period = config.parameters.get("period", 20)
        self.std_dev = config.parameters.get("std_dev", 2.0)

    async def generate_signal(
        self,
        symbol: str,
        candles: List[Dict[str, Any]],
        current_price: Decimal,
        current_spread: Decimal,
    ) -> Optional[SignalResult]:
        if len(candles) < self.period + 10:
            return None

        close_prices = [float(c["close"]) for c in candles]
        df = pd.DataFrame({"close": close_prices})

        bb = ta.bbands(df["close"], length=self.period, std=self.std_dev)
        if bb is None:
            return None

        upper = bb[f"BBU_{self.period}_{self.std_dev}"].dropna().values
        middle = bb[f"BBM_{self.period}_{self.std_dev}"].dropna().values
        lower = bb[f"BBL_{self.period}_{self.std_dev}"].dropna().values

        if len(upper) < 2:
            return None

        price_float = float(current_price)
        atr = ta.atr(
            pd.DataFrame({"high": [float(c["high"]) for c in candles]}).squeeze(),
            pd.DataFrame({"low": [float(c["low"]) for c in candles]}).squeeze(),
            pd.DataFrame({"close": close_prices}).squeeze(),
            length=14,
        )
        atr_value = Decimal(str(atr.dropna().values[-1])) if atr is not None and len(atr.dropna()) > 0 else Decimal("0.001")

        direction = None
        confidence = 0.0

        # Price touches or crosses lower band (oversold) - potential buy
        if price_float <= lower[-1]:
            direction = "buy"
            confidence = 0.6
        # Price touches or crosses upper band (overbought) - potential sell
        elif price_float >= upper[-1]:
            direction = "sell"
            confidence = 0.6
        # Price bounces from lower band
        elif len(lower) >= 3 and close_prices[-3] <= lower[-3] and close_prices[-1] > lower[-1]:
            direction = "buy"
            confidence = 0.7
        # Price rejects upper band
        elif len(upper) >= 3 and close_prices[-3] >= upper[-3] and close_prices[-1] < upper[-1]:
            direction = "sell"
            confidence = 0.7

        if direction is None:
            return None

        sl_distance = atr_value * Decimal("2")
        tp_distance = atr_value * Decimal("3")

        sl = (current_price - sl_distance) if direction == "buy" else (current_price + sl_distance)
        tp = (current_price + tp_distance) if direction == "buy" else (current_price - tp_distance)

        signal = SignalResult(
            strategy_id=self.config.id,
            strategy_name=self.config.name,
            symbol=symbol,
            direction=direction,
            entry_price=current_price,
            stop_loss=sl,
            take_profit=tp,
            confidence=confidence,
        )

        if self.apply_filters(signal, atr_value, current_spread):
            return signal
        return None


class BreakoutStrategy(BaseStrategy):
    """Breakout strategy using support/resistance levels."""

    def __init__(self, config: StrategyConfig):
        super().__init__(config)
        self.lookback = config.parameters.get("lookback", 20)
        self.breakout_multiplier = config.parameters.get("breakout_multiplier", 1.5)

    async def generate_signal(
        self,
        symbol: str,
        candles: List[Dict[str, Any]],
        current_price: Decimal,
        current_spread: Decimal,
    ) -> Optional[SignalResult]:
        if len(candles) < self.lookback + 5:
            return None

        recent = candles[-self.lookback:]
        highs = [float(c["high"]) for c in recent]
        lows = [float(c["low"]) for c in recent]
        closes = [float(c["close"]) for c in recent]

        resistance = max(highs)
        support = min(lows)
        range_size = resistance - support

        price_float = float(current_price)

        atr = ta.atr(
            pd.DataFrame({"high": highs}).squeeze(),
            pd.DataFrame({"low": lows}).squeeze(),
            pd.DataFrame({"close": closes}).squeeze(),
            length=14,
        )
        atr_value = Decimal(str(atr.dropna().values[-1])) if atr is not None and len(atr.dropna()) > 0 else Decimal("0.001")

        direction = None
        confidence = 0.0

        # Breakout above resistance
        if price_float > resistance and closes[-2] <= resistance:
            direction = "buy"
            confidence = 0.65
        # Breakdown below support
        elif price_float < support and closes[-2] >= support:
            direction = "sell"
            confidence = 0.65

        if direction is None:
            return None

        sl_distance = atr_value * Decimal("2")
        tp_distance = Decimal(str(range_size)) * Decimal(str(self.breakout_multiplier))

        sl = (current_price - sl_distance) if direction == "buy" else (current_price + sl_distance)
        tp = (current_price + Decimal(str(tp_distance))) if direction == "buy" else (current_price - Decimal(str(tp_distance)))

        signal = SignalResult(
            strategy_id=self.config.id,
            strategy_name=self.config.name,
            symbol=symbol,
            direction=direction,
            entry_price=current_price,
            stop_loss=sl,
            take_profit=tp,
            confidence=confidence,
        )

        if self.apply_filters(signal, atr_value, current_spread):
            return signal
        return None


class MeanReversionStrategy(BaseStrategy):
    """Mean Reversion strategy."""

    def __init__(self, config: StrategyConfig):
        super().__init__(config)
        self.period = config.parameters.get("period", 20)
        self.std_dev_threshold = config.parameters.get("std_dev_threshold", 2.0)

    async def generate_signal(
        self,
        symbol: str,
        candles: List[Dict[str, Any]],
        current_price: Decimal,
        current_spread: Decimal,
    ) -> Optional[SignalResult]:
        if len(candles) < self.period + 5:
            return None

        close_prices = [float(c["close"]) for c in candles]
        df = pd.DataFrame({"close": close_prices})

        sma = ta.sma(df["close"], length=self.period)
        if sma is None or len(sma.dropna()) < 2:
            return None

        sma_values = sma.dropna().values
        mean_price = sma_values[-1]

        # Calculate standard deviation
        recent_closes = close_prices[-self.period:]
        std = np.std(recent_closes)

        price_float = float(current_price)

        atr = ta.atr(
            pd.DataFrame({"high": [float(c["high"]) for c in candles]}).squeeze(),
            pd.DataFrame({"low": [float(c["low"]) for c in candles]}).squeeze(),
            pd.DataFrame({"close": close_prices}).squeeze(),
            length=14,
        )
        atr_value = Decimal(str(atr.dropna().values[-1])) if atr is not None and len(atr.dropna()) > 0 else Decimal("0.001")

        upper_threshold = mean_price + (std * self.std_dev_threshold)
        lower_threshold = mean_price - (std * self.std_dev_threshold)

        direction = None
        confidence = 0.0

        if price_float <= lower_threshold:
            direction = "buy"
            confidence = 0.6
        elif price_float >= upper_threshold:
            direction = "sell"
            confidence = 0.6

        if direction is None:
            return None

        sl_distance = atr_value * Decimal("2")
        target_price = Decimal(str(mean_price))
        tp_distance = abs(current_price - target_price)

        sl = (current_price - sl_distance) if direction == "buy" else (current_price + sl_distance)
        tp = (current_price + tp_distance) if direction == "buy" else (current_price - tp_distance)

        signal = SignalResult(
            strategy_id=self.config.id,
            strategy_name=self.config.name,
            symbol=symbol,
            direction=direction,
            entry_price=current_price,
            stop_loss=sl,
            take_profit=tp,
            confidence=confidence,
        )

        if self.apply_filters(signal, atr_value, current_spread):
            return signal
        return None


class PriceActionStrategy(BaseStrategy):
    """Price Action strategy based on candlestick patterns."""

    def __init__(self, config: StrategyConfig):
        super().__init__(config)

    async def generate_signal(
        self,
        symbol: str,
        candles: List[Dict[str, Any]],
        current_price: Decimal,
        current_spread: Decimal,
    ) -> Optional[SignalResult]:
        if len(candles) < 5:
            return None

        atr = ta.atr(
            pd.DataFrame({"high": [float(c["high"]) for c in candles]}).squeeze(),
            pd.DataFrame({"low": [float(c["low"]) for c in candles]}).squeeze(),
            pd.DataFrame({"close": [float(c["close"]) for c in candles]}).squeeze(),
            length=14,
        )
        atr_value = Decimal(str(atr.dropna().values[-1])) if atr is not None and len(atr.dropna()) > 0 else Decimal("0.001")

        # Analyze last 3 candles
        last_3 = candles[-3:]
        c1, c2, c3 = last_3

        o1, h1, l1, c1_close = float(c1["open"]), float(c1["high"]), float(c1["low"]), float(c1["close"])
        o2, h2, l2, c2_close = float(c2["open"]), float(c2["high"]), float(c2["low"]), float(c2["close"])
        o3, h3, l3, c3_close = float(c3["open"]), float(c3["high"]), float(c3["low"]), float(c3["close"])

        direction = None
        confidence = 0.0

        # Bullish Engulfing
        if c2_close < o2 and c3_close > o3 and c3_close > c2_close and o3 < o2:
            direction = "buy"
            confidence = 0.7
        # Bearish Engulfing
        elif c2_close > o2 and c3_close < o3 and c3_close < c2_close and o3 > o2:
            direction = "sell"
            confidence = 0.7
        # Doji at support (potential reversal)
        elif abs(c3_close - o3) / (h3 - l3) < 0.1 and (h3 - l3) > (h2 - l2) * 1.5:
            if c3_close < c2_close and c3_close < c1_close:
                direction = "buy"
                confidence = 0.55
            elif c3_close > c2_close and c3_close > c1_close:
                direction = "sell"
                confidence = 0.55
        # Three white soldiers
        elif c1_close > o1 and c2_close > o2 and c3_close > o3:
            if c2_close > c1_close and c3_close > c2_close:
                direction = "buy"
                confidence = 0.6
        # Three black crows
        elif c1_close < o1 and c2_close < o2 and c3_close < o3:
            if c2_close < c1_close and c3_close < c2_close:
                direction = "sell"
                confidence = 0.6

        if direction is None:
            return None

        sl_distance = atr_value * Decimal("2")
        tp_distance = atr_value * Decimal("3")

        sl = (current_price - sl_distance) if direction == "buy" else (current_price + sl_distance)
        tp = (current_price + tp_distance) if direction == "buy" else (current_price - tp_distance)

        signal = SignalResult(
            strategy_id=self.config.id,
            strategy_name=self.config.name,
            symbol=symbol,
            direction=direction,
            entry_price=current_price,
            stop_loss=sl,
            take_profit=tp,
            confidence=confidence,
        )

        if self.apply_filters(signal, atr_value, current_spread):
            return signal
        return None


STRATEGY_MAP = {
    StrategyType.EMA_CROSSOVER: EMACrossoverStrategy,
    StrategyType.RSI_TREND: RSITrendStrategy,
    StrategyType.MACD: MACDStrategy,
    StrategyType.BOLLINGER: BollingerBandsStrategy,
    StrategyType.BREAKOUT: BreakoutStrategy,
    StrategyType.MEAN_REVERSION: MeanReversionStrategy,
    StrategyType.PRICE_ACTION: PriceActionStrategy,
}
