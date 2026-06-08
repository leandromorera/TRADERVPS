"""pandas-ta compatibility shim backed by the TA-Lib C library."""
import numpy as np
import pandas as pd


def _arr(s):
    if isinstance(s, pd.Series):
        return s.values.astype(float)
    return np.asarray(s, dtype=float)


def _series(arr):
    return pd.Series(arr)


def ema(close, length=20, **_):
    import talib
    return _series(talib.EMA(_arr(close), timeperiod=length))


def sma(close, length=20, **_):
    import talib
    return _series(talib.SMA(_arr(close), timeperiod=length))


def rsi(close, length=14, **_):
    import talib
    return _series(talib.RSI(_arr(close), timeperiod=length))


def atr(high, low, close, length=14, **_):
    import talib
    return _series(talib.ATR(_arr(high), _arr(low), _arr(close), timeperiod=length))


def macd(close, fast=12, slow=26, signal=9, **_):
    import talib
    m, s, h = talib.MACD(_arr(close), fastperiod=fast, slowperiod=slow, signalperiod=signal)
    return pd.DataFrame({
        f"MACD_{fast}_{slow}_{signal}": m,
        f"MACDs_{fast}_{slow}_{signal}": s,
        f"MACDh_{fast}_{slow}_{signal}": h,
    })


def bbands(close, length=20, std=2.0, **_):
    import talib
    upper, middle, lower = talib.BBANDS(_arr(close), timeperiod=length, nbdevup=std, nbdevdn=std)
    return pd.DataFrame({
        f"BBU_{length}_{std}": upper,
        f"BBM_{length}_{std}": middle,
        f"BBL_{length}_{std}": lower,
    })
