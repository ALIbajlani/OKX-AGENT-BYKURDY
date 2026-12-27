"""Exit study, change 2 of 2: the baseline, which also gives up on a trade that is not ahead after two days.

Entries and exits are those of AgentSlowTrend, unchanged. One way out is added: from two days
after the entry on, the trade is closed at the first hour that closes at or below the price paid.
Two days is the time the baseline's own exit looks back, so no new number was chosen.
The question is whether break-outs that go nowhere can be left before they reach the two-day low.

Experimental. Fixed before it was studied, and studied once.
"""

from datetime import timedelta

from AgentSlowTrend import TWO_DAYS, SlowTrendAnalyst
from pandas import DataFrame

from okx_agent.analyst import Proposal
from okx_agent.gated import GatedStrategy


PATIENCE = timedelta(hours=TWO_DAYS)


class TimeExitAnalyst:
    """Fixed rules, not a language model. It reads candles and proposes, and can do nothing else."""

    name = "time-exit-v1"

    def __init__(self) -> None:
        self.baseline = SlowTrendAnalyst()

    def propose(self, pair: str, candles: DataFrame) -> Proposal:
        return self.baseline.propose(pair, candles)

    def gives_up(self, proposal: Proposal, held: timedelta, entry: float) -> bool:
        """Asked by the gate about a trade this analyst opened: how long it has been held, and the price paid."""
        return held >= PATIENCE and proposal.evidence.get("close", float("inf")) <= entry


class SlowTrendTimed(GatedStrategy):
    analysts = (TimeExitAnalyst,)
