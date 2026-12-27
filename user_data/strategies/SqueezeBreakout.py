"""New generation, strategy 2: buy the break out of a quiet stretch, when trading confirms it.

It waits for the price to have moved unusually little, then buys a close above the upper band on
heavy volume in a market that is liquid and not falling, and leaves when the close is back below
its 20-hour mean. Experimental: its rules were fixed before it was studied, and nothing here says
it gains.
"""

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from pandas import DataFrame

from okx_agent import regime
from okx_agent.analyst import WINDOW, Proposal
from okx_agent.gated import GatedStrategy


BAND, WIDE = 20, 2.0  # hours in the mean, and how many usual swings the band lies away from it
RECENT, DAY, WEEK = 12, 24, 168  # hours
SQUEEZED, BUSY, THIN = 0.2, 1.5, 0.5  # the narrowest fifth of the week; volume against its mean; turnover against the usual


class SqueezeBreakoutAnalyst:
    """Fixed rules, not a language model. It reads candles and proposes, and can do nothing else."""

    name = "squeeze-breakout-v1"

    def propose(self, pair: str, candles: DataFrame) -> Proposal:
        candle = candles["date"].iloc[-1].to_pydatetime()
        if len(candles) < WINDOW:
            return Proposal(pair, candle, "hold", 0.0, f"needs {WINDOW} candles")
        recent = candles.iloc[-WINDOW:]
        close = recent["close"].to_numpy(dtype=float)
        volume = recent["volume"].to_numpy(dtype=float)
        bands = sliding_window_view(close, BAND)[-WEEK:]  # every 20 hours of the last week, the newest last
        mean, swing = bands.mean(axis=1), bands.std(axis=1)
        width = 2 * WIDE * swing / mean
        days = sliding_window_view(close * volume, DAY).sum(axis=1)  # USDT traded in every 24 hours
        evidence = {
            "close": close[-1],
            "mean20": mean[-1],
            "upper20": mean[-1] + WIDE * swing[-1],
            "narrowest12": width[-RECENT:].min(),
            "narrow_fifth168": np.quantile(width, SQUEEZED),
            "volume": volume[-1],
            "volume24": volume[-1 - DAY : -1].mean(),
            "turnover24": days[-1],
            "turnover_usual": np.median(days),
        }
        e = evidence = {name: round(float(value), 6) for name, value in evidence.items()}
        if e["close"] < e["mean20"]:
            return Proposal(pair, candle, "sell", 1.0, "close below its 20-hour mean", evidence)
        checks = {
            "a squeeze in the last 12 hours": e["narrowest12"] <= e["narrow_fifth168"],
            "close above the upper band": e["close"] > e["upper20"],
            "volume at least 1.5 times its 24-hour mean": e["volume"] >= BUSY * e["volume24"],
            "a day's turnover at least half the usual": e["turnover24"] >= THIN * e["turnover_usual"],
            "the market is not falling": regime.label(recent).iloc[-1].split(",")[0] in ("up", "flat"),
        }
        passed = [name for name, ok in checks.items() if ok]
        action = "buy" if len(passed) == len(checks) else "hold"
        return Proposal(pair, candle, action, len(passed) / len(checks), "; ".join(passed) or "no check passed", evidence)


class SqueezeBreakout(GatedStrategy):
    analysts = (SqueezeBreakoutAnalyst,)
