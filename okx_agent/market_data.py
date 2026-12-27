"""Where candles come from. Knows nothing about orders."""

from pathlib import Path
from typing import Protocol

from freqtrade.data.history import load_pair_history
from pandas import DataFrame


OKX_DATA = Path(__file__).parent.parent / "user_data" / "data" / "okx"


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
