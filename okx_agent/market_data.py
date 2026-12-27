"""Where candles come from. Knows nothing about orders."""

from pathlib import Path
from typing import Protocol

from freqtrade.data.history import load_pair_history
from pandas import DataFrame, Timedelta, Timestamp


OKX_DATA = Path(__file__).parent.parent / "user_data" / "data" / "okx"


HOUR = Timedelta(hours=1)


def gaps(candles: DataFrame) -> list[tuple[Timestamp, Timestamp]]:
    """First and last missing hour of every hole in 1h candles."""
    dates = candles["date"]
    after = dates[dates.diff() > HOUR]
    return [(dates[row - 1] + HOUR, late - HOUR) for row, late in after.items()]


def unbroken(frames: list[DataFrame]) -> tuple[Timestamp, Timestamp]:
    """The newest stretch of hours that every pair has without a hole."""
    starts = [(gaps(frame) or [(None, frame["date"].iloc[0] - HOUR)])[-1][1] + HOUR for frame in frames]
    first, last = max(starts), min(frame["date"].iloc[-1] for frame in frames)
    if first >= last:
        raise ValueError("the pairs have no recent hours in common")
    return first, last


class MarketData(Protocol):
    def candles(self, pair: str, timeframe: str) -> DataFrame: ...


class LocalOkxCandles:
    """OKX history already on disk, in Freqtrade's own format. Never uses the network."""

    def __init__(self, folder: Path = OKX_DATA) -> None:
        self.folder = folder

    def candles(self, pair: str, timeframe: str) -> DataFrame:
        frame = load_pair_history(pair, timeframe, self.folder, fill_up_missing=False)
        if frame.empty:
            raise FileNotFoundError(f"No local OKX candles for {pair} {timeframe} in {self.folder}")
        return frame
