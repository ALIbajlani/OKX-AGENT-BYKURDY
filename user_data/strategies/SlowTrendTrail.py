"""Exit study, change 1 of 2: the baseline, which also leaves a usual day's range below the week's highest close.

Entries are those of AgentSlowTrend, unchanged, and so is its own exit at a two-day low. One way
out is added, the one RegimeTrend already had, with the same distance: nothing new was chosen.
The question is whether leaving failed break-outs sooner saves more than it costs the long trades.

Experimental. Fixed before it was studied, and studied once.
"""

from dataclasses import replace

from AgentSlowTrend import SlowTrendAnalyst
from pandas import DataFrame

from okx_agent import regime
from okx_agent.analyst import WINDOW, Proposal
from okx_agent.gated import GatedStrategy


WEEK = 168  # hours


class TrailExitAnalyst:
    """Fixed rules, not a language model. It reads candles and proposes, and can do nothing else."""

    name = "trail-exit-v1"

    def __init__(self) -> None:
        self.baseline = SlowTrendAnalyst()

    def propose(self, pair: str, candles: DataFrame) -> Proposal:
        found = self.baseline.propose(pair, candles)
        if len(candles) < WINDOW:
            return found
        recent = candles.iloc[-WINDOW:]
        top = float(recent["close"].iloc[-WEEK:].max())
        reach = float(regime.reach(recent.iloc[-(regime.WEEK + regime.DAY) :]).iloc[-1])
        numbers = {"top168": top, "reach": reach, "floor": top * (1 - reach)}
        found = replace(found, evidence=found.evidence | {name: round(value, 6) for name, value in numbers.items()})
        # A new week high is its own top, so a purchase is never turned into a sale here.
        if found.action == "hold" and found.evidence["close"] < found.evidence["floor"]:
            return replace(found, action="sell", confidence=1.0, reason="close a usual day's range below the week's highest close")
        return found


class SlowTrendTrail(GatedStrategy):
    analysts = (TrailExitAnalyst,)
