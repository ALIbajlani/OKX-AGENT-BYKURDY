"""Phase 2, analyst 2: the baseline's purchases, taken only while the four-hour candles agree with the hourly ones.

Two clocks, both read from the same 400 hours: the hourly candles as the baseline reads them, and the
four-hour candles those hours make. A four-hour candle counts only once it has closed: the hours of one that
is still open are left out, so between two closes the four-hour picture stands still. (The longer clocks of
the plan, twelve hours and a day, have 33 and 16 candles in 400 hours, too few for an average: they are not
used, as agreed.)

The analyst proposes nothing of its own. It takes the three checks of the baseline and adds two: the last
closed four-hour candle closed above its 20-candle average, and that average stands above the 50-candle one.
Leaving is exactly the baseline's, on the hourly candles, and never waits for the four-hour ones.

Five more checks grade the agreement and decide nothing by themselves. With the five that must hold they
make ten, and the confidence is the share that passed. The gate refuses less than 80%, so a purchase needs
three of the five.

Every number was fixed before the strategy was studied (averages of 20 and 50 candles, RSI 14 between 50 and
75, a day and a week of four-hour candles). None was tried against another. Experimental: nothing here says
it gains.
"""

import talib
from pandas import DataFrame

from okx_agent.analyst import WINDOW, Proposal, plain
from okx_agent.gated import GatedStrategy


TREND, DAY, WEEK, TWO_DAYS = 200, 24, 168, 48  # hours, as the baseline
HOURS = 4  # in one candle of the slower clock; OKX opens them at 00:00, 04:00, ... UTC
FAST, SLOW, MOMENTUM = 20, 50, 14  # candles: the two averages of the slower clock, and its RSI
FEWEST = SLOW + 10  # closed four-hour candles needed before its averages mean anything
DAY_4H, WEEK_4H = DAY // HOURS, WEEK // HOURS


class TimeframeConsensusAnalyst:
    """Fixed rules, not a language model. It reads candles and proposes, and can do nothing else."""

    name = "timeframe-consensus-v1"

    def propose(self, pair: str, candles: DataFrame) -> Proposal:
        candle = candles["date"].iloc[-1].to_pydatetime()
        if len(candles) < WINDOW:
            return Proposal(pair, candle, "hold", 0.0, f"needs {WINDOW} candles")
        recent = candles.iloc[-WINDOW:]
        close = recent["close"].to_numpy(dtype=float)
        # A four-hour candle closes where its last hour closes. Every hour kept here is such a last hour that
        # has closed, so nothing of a candle still open is read.
        slow = recent["close"][recent["date"].dt.hour % HOURS == HOURS - 1].to_numpy(dtype=float)
        if len(slow) < FEWEST:
            return Proposal(pair, candle, "hold", 0.0, f"needs {FEWEST} closed four-hour candles")
        average = talib.EMA(close, TREND)
        evidence = {
            "close": close[-1],
            "ema200": average[-1],
            "ema200_day_ago": average[-1 - DAY],
            "ema50": talib.EMA(close, 50)[-1],
            "high168": close[-1 - WEEK : -1].max(),
            "low48": close[-1 - TWO_DAYS : -1].min(),
            "close_4h": slow[-1],
            "ema20_4h": talib.EMA(slow, FAST)[-1],
            "ema50_4h": talib.EMA(slow, SLOW)[-1],
            "rsi14_4h": talib.RSI(slow, MOMENTUM)[-1],
            "close_4h_before": slow[-2],
            "close_4h_day_ago": slow[-1 - DAY_4H],
            "high_4h_week": slow[-1 - WEEK_4H : -1].max(),
        }
        e = evidence = plain(evidence)
        if e["close"] < e["low48"]:
            return Proposal(pair, candle, "sell", 1.0, "close below the lowest close of the last 48 hours", evidence)
        hourly = {
            "price above EMA200": e["close"] > e["ema200"],
            "EMA200 above its value a day ago": e["ema200"] > e["ema200_day_ago"],
            "close above the highest close of the last 168 hours": e["close"] > e["high168"],
        }
        slower = {
            "four-hour close above its 20-candle average": e["close_4h"] > e["ema20_4h"],
            "four-hour 20-candle average above the 50-candle one": e["ema20_4h"] > e["ema50_4h"],
        }
        grades = {
            "four-hour close above the one a day before": e["close_4h"] > e["close_4h_day_ago"],
            "the last four-hour candle closed higher": e["close_4h"] > e["close_4h_before"],
            "four-hour RSI between 50 and 75": 50 <= e["rsi14_4h"] <= 75,
            "four-hour close is the highest of its week": e["close_4h"] > e["high_4h_week"],
            "hourly EMA50 above EMA200": e["ema50"] > e["ema200"],
        }
        passed = [name for name, ok in (hourly | slower | grades).items() if ok]
        agree = all(slower.values())
        action = "buy" if all(hourly.values()) and agree else "hold"
        said = "the clocks agree" if agree else "the four-hour clock does not agree"
        return Proposal(pair, candle, action, len(passed) / 10, f"{said}; " + ("; ".join(passed) or "no check passed"), evidence)


class TimeframeConsensus(GatedStrategy):
    analysts = (TimeframeConsensusAnalyst,)
