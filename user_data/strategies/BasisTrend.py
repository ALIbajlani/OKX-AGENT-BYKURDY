"""A second source that is not the candles: the trend rules of AgentSlowTrend, bought only while the swap is not dearer than usual.

The basis is how far a coin's perpetual swap stands above the coin itself. When it is high, those
betting on a rise are paying more for the swap than the coin costs, and a new high has less left to
run on. These are the rules of FundingTrend with the source exchanged, so that any difference between
the two comes from the source alone: the basis can only take a purchase away, it never proposes one,
and it never stops a sale. Where the basis is not known, nothing is bought.

Experimental. Its rules were fixed before any swap candle had been downloaded.
"""

from dataclasses import replace
from datetime import timedelta

import numpy as np
from AgentSlowTrend import SlowTrendAnalyst
from numpy.lib.stride_tricks import sliding_window_view
from pandas import DataFrame, Series, Timestamp

from okx_agent import basis, live_feed
from okx_agent.analyst import Proposal
from okx_agent.gated import GatedStrategy


DAY = 24  # hours whose mean is "today"
MONTH = timedelta(days=30)  # what today's basis is compared with
FEWEST = 360  # hours of that month that must be there (720 when none is missing)
CROWDED = 0.8  # basis above this share of the month's days: the bet on a rise is crowded


def decide(technical: Proposal, hours: Series) -> Proposal:
    """What becomes of a purchase the technical analyst proposes, once the basis has been heard."""
    # Up to the candle the proposal was built on: its close, and so its basis, is known at the decision.
    candle = Timestamp(technical.candle)
    past = hours[(hours.index <= candle) & (hours.index > candle - MONTH)]
    numbers = {"basis_hours": len(past)}
    if len(past) < FEWEST or past.index[-1] != candle:
        said, confidence = ["basis: not known for this hour"], 0.0
    else:
        days = sliding_window_view(past.to_numpy(dtype=float), DAY).mean(axis=1)
        today, ceiling = days[-1], np.quantile(days, CROWDED)
        # In percent of the coin's price.
        numbers |= {"basis_pct": 100 * today, "basis_ceiling_pct": 100 * ceiling}
        if today > ceiling:
            said, confidence = ["basis is known", "basis: the bet on a rise is crowded"], 0.5
        else:
            said, confidence = ["basis is known", "the swap is not dearer than usual"], 1.0
            if today < 0:
                said.append("basis: the swap is cheaper than the coin")
    evidence = technical.evidence | {name: round(float(value), 6) for name, value in numbers.items()}
    # The confidence is the weaker of the two views, so the risk gate refuses whatever the basis objects to.
    return replace(
        technical, confidence=min(technical.confidence, confidence),
        reason="; ".join([technical.reason, *said]), evidence=evidence,
    )  # fmt: skip


class BasisTrendAnalyst:
    """Fixed rules, not a language model. It reads candles of the coin and of its swap, proposes, and can do nothing else."""

    name = "basis-trend-v1"

    def __init__(self) -> None:
        self.technical = SlowTrendAnalyst()
        self.hours: dict[str, Series] = {}
        self.stamps: dict[str, int | None] = {}  # the live feed's stamp when a pair's hours were loaded

    def propose(self, pair: str, candles: DataFrame) -> Proposal:
        found = self.technical.propose(pair, candles)
        if found.action != "buy":
            return found  # waiting and leaving are the technical analyst's alone
        # Paper trading only: the live feed fetches the hour that just closed, and its stamp says when to load again.
        stamp = live_feed.caught_up("basis", pair, found.candle) if live_feed.live else None
        if pair not in self.hours or self.stamps.get(pair) != stamp:
            self.hours[pair], self.stamps[pair] = basis.load(pair), stamp
        return decide(found, self.hours[pair])


class BasisTrend(GatedStrategy):
    analysts = (BasisTrendAnalyst,)
