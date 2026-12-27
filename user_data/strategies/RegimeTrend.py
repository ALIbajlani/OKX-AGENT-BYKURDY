"""New generation, strategy 1: follow a trend only while the state of the market agrees with it.

It buys a new one-week high while the market is rising, and leaves when the price has given back
what the market usually travels in a day, or when the market turns down. Experimental: its rules
were fixed before it was studied, and nothing here says it gains.
"""

from pandas import DataFrame

from okx_agent import regime
from okx_agent.analyst import WINDOW, Proposal
from okx_agent.gated import GatedStrategy


WEEK = 168  # hours


class RegimeTrendAnalyst:
    """Fixed rules, not a language model. It reads candles and proposes, and can do nothing else."""

    name = "regime-trend-v1"

    def propose(self, pair: str, candles: DataFrame) -> Proposal:
        candle = candles["date"].iloc[-1].to_pydatetime()
        if len(candles) < WINDOW:
            return Proposal(pair, candle, "hold", 0.0, f"needs {WINDOW} candles")
        recent = candles.iloc[-WINDOW:]
        close = recent["close"].to_numpy(dtype=float)
        trend = regime.label(recent).iloc[-1].split(",")[0]  # up, down or flat
        top = close[-WEEK:].max()
        reach = float(regime.reach(recent.iloc[-(regime.WEEK + regime.DAY) :]).iloc[-1])
        evidence = {
            "close": close[-1],
            "high168": close[-1 - WEEK : -1].max(),
            "top168": top,
            "reach": reach,
            "floor": top * (1 - reach),
        }
        e = evidence = {name: round(float(value), 6) for name, value in evidence.items()}
        if trend == "down":
            return Proposal(pair, candle, "sell", 1.0, "the market turned down", evidence)
        if e["close"] < e["floor"]:
            return Proposal(pair, candle, "sell", 1.0, "close a usual day's range below the week's highest close", evidence)
        checks = {
            "the market is rising": trend == "up",
            "close above the highest close of the last 168 hours": e["close"] > e["high168"],
        }
        passed = [name for name, ok in checks.items() if ok]
        action = "buy" if len(passed) == len(checks) else "hold"
        return Proposal(pair, candle, action, len(passed) / len(checks), "; ".join(passed) or "no check passed", evidence)


class RegimeTrend(GatedStrategy):
    analysts = (RegimeTrendAnalyst,)
