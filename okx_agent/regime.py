"""Names the state of the market at every hour, from that hour's past only."""

import numpy as np
import talib
from pandas import DataFrame, Series


TREND, DAY, USUAL = 200, 24, 720  # hours: the long average, its slope, and what volatility is compared with


def label(candles: DataFrame) -> Series:
    """"up, calm", "down, wild", "flat, calm" and so on. "unknown" until there is enough past."""
    close = candles["close"].astype(float)
    average = Series(talib.EMA(close.to_numpy(), TREND), index=close.index)
    before = average.shift(DAY)
    trend = np.select(
        [(close > average) & (average > before), (close < average) & (average < before)],
        ["up", "down"],
        "flat",
    )
    swings = close.pct_change().rolling(DAY).std()
    usual = swings.rolling(USUAL, min_periods=USUAL // 3).median()
    mood = np.where(swings > usual, "wild", "calm")
    known = before.notna() & usual.notna()
    return Series(np.where(known, trend + ", " + mood, "unknown"), index=candles.index)
