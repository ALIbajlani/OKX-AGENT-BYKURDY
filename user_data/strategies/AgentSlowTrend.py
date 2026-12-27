"""BASELINE, kept for comparison only. The second rules of the agent (rules-v2): fewer and slower trades.

They wait for a new one-week high in a rising market and leave at a two-day low. On the studied
period they gained a little, from two of its four quarters, and nothing that chance cannot explain.
"""

import talib
from pandas import DataFrame

from okx_agent.analyst import WINDOW, Proposal
from okx_agent.gated import GatedStrategy


TREND, DAY, WEEK, TWO_DAYS = 200, 24, 168, 48  # hours


class SlowTrendAnalyst:
    """Fixed rules, not a language model. It reads candles and proposes, and can do nothing else."""

    name = "rules-v2"

    def propose(self, pair: str, candles: DataFrame) -> Proposal:
        candle = candles["date"].iloc[-1].to_pydatetime()
        if len(candles) < WINDOW:
            return Proposal(pair, candle, "hold", 0.0, f"needs {WINDOW} candles")
        close = candles["close"].iloc[-WINDOW:].to_numpy(dtype=float)
        average = talib.EMA(close, TREND)
        evidence = {
            "close": close[-1],
            "ema200": average[-1],
            "ema200_day_ago": average[-1 - DAY],
            "high168": close[-1 - WEEK : -1].max(),
            "low48": close[-1 - TWO_DAYS : -1].min(),
        }
        e = evidence = {name: round(float(value), 6) for name, value in evidence.items()}
        if e["close"] < e["low48"]:
            return Proposal(pair, candle, "sell", 1.0, "close below the lowest close of the last 48 hours", evidence)
        checks = {
            "price above EMA200": e["close"] > e["ema200"],
            "EMA200 above its value a day ago": e["ema200"] > e["ema200_day_ago"],
            "close above the highest close of the last 168 hours": e["close"] > e["high168"],
        }
        passed = [name for name, ok in checks.items() if ok]
        action = "buy" if len(passed) == len(checks) else "hold"
        return Proposal(pair, candle, action, len(passed) / len(checks), "; ".join(passed) or "no check passed", evidence)


class AgentSlowTrend(GatedStrategy):
    analysts = (SlowTrendAnalyst,)
