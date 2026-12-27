import talib.abstract as ta
from pandas import DataFrame

from freqtrade.strategy import IStrategy


class EmaCrossDemo(IStrategy):
    """Teaching example, not a profitable strategy.

    Buy when the 20-hour average crosses above the 50-hour average while the price is
    above its 200-hour average. Sell on the opposite cross, or at a 5% loss.
    """

    INTERFACE_VERSION = 3
    timeframe = "1h"
    can_short = False
    process_only_new_candles = True
    startup_candle_count = 400

    minimal_roi = {}
    stoploss = -0.05

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        for length in (20, 50, 200):
            dataframe[f"ema{length}"] = ta.EMA(dataframe, timeperiod=length)
        above = dataframe["ema20"] > dataframe["ema50"]
        before = dataframe["ema20"].shift(1) > dataframe["ema50"].shift(1)
        ready = dataframe["ema50"].shift(1).notna()
        dataframe["cross_up"] = ready & above & ~before
        dataframe["cross_down"] = ready & ~above & before
        return dataframe

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        rising = dataframe["close"] > dataframe["ema200"]
        traded = dataframe["volume"] > 0
        dataframe.loc[dataframe["cross_up"] & rising & traded, "enter_long"] = 1
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe.loc[dataframe["cross_down"], "exit_long"] = 1
        return dataframe
