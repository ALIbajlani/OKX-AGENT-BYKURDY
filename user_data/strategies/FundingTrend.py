"""A source that is not the candles: the trend rules of AgentSlowTrend, bought only while the bet on a rise is not crowded.

Funding is what holders of a perpetual swap pay each other every eight hours. When it is high,
those betting on a rise are many and are paying to stay in, and a new high has less left to run on.
The technical side is the baseline's own analyst, unchanged, so that any difference between the two
comes from funding alone. Funding can only take a purchase away: it never proposes one, and it never
stops a sale. Where funding is not known, nothing is bought.

Experimental. Its rules were fixed before any funding history could be studied.
"""

from dataclasses import replace
from datetime import timedelta

import numpy as np
from AgentSlowTrend import SlowTrendAnalyst
from numpy.lib.stride_tricks import sliding_window_view
from pandas import DataFrame, Series, Timestamp

from okx_agent import funding, live_feed
from okx_agent.analyst import Proposal
from okx_agent.gated import GatedStrategy


DAY = 3  # settlements: one day at the usual eight hours
MONTH = timedelta(days=30)  # what today's funding is compared with
FEWEST = 60  # settlements of that month that must be there (90 when none is missing)
FRESH = timedelta(hours=8)  # the newest settlement may be this much older than the candle
CROWDED = 0.8  # funding above this share of the month's days: the bet on a rise is crowded


def decide(technical: Proposal, rates: Series) -> Proposal:
    """What becomes of a purchase the technical analyst proposes, once funding has been heard."""
    # Only settlements that had happened when the candle opened, an hour before the decision.
    candle = Timestamp(technical.candle)
    past = rates[(rates.index <= candle) & (rates.index > candle - MONTH)]
    numbers = {"funding_settlements": len(past)}
    if len(past) < FEWEST or candle - past.index[-1] > FRESH:
        said, confidence = ["funding: not known for this hour"], 0.0
    else:
        days = sliding_window_view(past.to_numpy(dtype=float), DAY).mean(axis=1)
        today, ceiling = days[-1], np.quantile(days, CROWDED)
        # In percent of the position for one settlement: 0.01 is the usual resting level on OKX.
        numbers |= {"funding_pct": 100 * today, "funding_ceiling_pct": 100 * ceiling}
        if today > ceiling:
            said, confidence = ["funding is known", "funding: the bet on a rise is crowded"], 0.5
        else:
            said, confidence = ["funding is known", "the bet on a rise is not crowded"], 1.0
            if today < 0:
                said.append("funding: those betting on a fall are paying")
    evidence = technical.evidence | {name: round(float(value), 6) for name, value in numbers.items()}
    # The confidence is the weaker of the two views, so the risk gate refuses whatever funding objects to.
    return replace(
        technical, confidence=min(technical.confidence, confidence),
        reason="; ".join([technical.reason, *said]), evidence=evidence,
    )  # fmt: skip


class FundingTrendAnalyst:
    """Fixed rules, not a language model. It reads candles and funding rates, proposes, and can do nothing else."""

    name = "funding-trend-v1"

    def __init__(self) -> None:
        self.technical = SlowTrendAnalyst()
        self.rates: dict[str, Series] = {}
        self.stamps: dict[str, int | None] = {}  # the live feed's stamp when a pair's rates were loaded

    def propose(self, pair: str, candles: DataFrame) -> Proposal:
        found = self.technical.propose(pair, candles)
        if found.action != "buy":
            return found  # waiting and leaving are the technical analyst's alone
        # Paper trading only: the live feed fetches what this candle needs, and its stamp says when to load again.
        stamp = live_feed.caught_up("funding", pair, found.candle) if live_feed.live else None
        if pair not in self.rates or self.stamps.get(pair) != stamp:
            self.rates[pair], self.stamps[pair] = funding.load(pair), stamp
        return decide(found, self.rates[pair])


class FundingTrend(GatedStrategy):
    analysts = (FundingTrendAnalyst,)
