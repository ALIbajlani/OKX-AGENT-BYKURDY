"""The agent as a committee: specialists give opinions, a bull and a bear argue, a critic reflects, one proposal comes out.

Every member is a fixed rule, not a language model. The same candles always give the same proposal,
so the whole committee can be studied on past prices; a language model could not be, because it has
read those prices. Whatever the committee proposes still has to pass the risk gate, which it can
neither see nor change. Experimental: nothing here says it gains.

Level 0  the meta-agent names the team that fits the state of the market
Level 1  three specialists (technical, regime, flow), none of which sees another's opinion
Level 2  the bull makes the case for buying, the bear the case against, the director weighs them
Level 3  the critic reflects on how the committee's own earlier entries ended, and the confidence is revised
Level 4  okx_agent/risk.py decides. Nothing in this file can reach it.

The whole chain is written into the proposal the journal keeps: fixed phrases in `reason`, every
number in `evidence`.
"""

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import numpy as np
import talib
from numpy.lib.stride_tricks import sliding_window_view
from pandas import DataFrame

from okx_agent import regime
from okx_agent.analyst import WINDOW, Proposal
from okx_agent.gated import GatedStrategy


DAY, TWO_DAYS, WEEK = 24, 48, 168  # hours
BAR = 0.8  # the confidence at which the committee itself counts an entry as made. The risk gate has its own bar.
COST = 0.004  # what an entry has to earn back, buying and selling together
STRETCHED = 3.0  # usual day's ranges above the 200-hour average: an entry this late is objected to
OBJECTION = 0.1  # what one objection takes off the confidence
RECENT = timedelta(hours=72)  # short memory: entries that failed this recently
REMEMBERED, ENOUGH = 10, 5  # long memory: the entries reflected on, and the fewest that say anything
KEPT = 2000  # answers kept for each coin, so that an hour asked about twice is not learned from twice


@dataclass(frozen=True)
class Team:
    name: str
    weights: dict[str, float]  # what each specialist's opinion counts for. Empty: the committee stands aside.


TREND = Team("trend", {"technical": 0.4, "regime": 0.3, "flow": 0.3})
# In a wild market a new high alone says less, so trading has to confirm it.
CAUTIOUS = Team("cautious trend", {"technical": 0.35, "regime": 0.25, "flow": 0.4})
STANDBY = Team("standby", {})


def team(condition: str) -> Team:
    """Level 0, the meta-agent: who sits for this state of the market. Only a rising market is bought."""
    return {"up, calm": TREND, "up, wild": CAUTIOUS}.get(condition, STANDBY)


@dataclass(frozen=True)
class Opinion:
    score: float  # 0 to 1: the share of this specialist's checks that passed
    points: tuple[str, ...]  # what speaks for buying


def _checked(checks: dict[str, bool]) -> Opinion:
    return Opinion(sum(map(bool, checks.values())) / len(checks), tuple(name for name, ok in checks.items() if ok))


def technical(f: dict) -> Opinion:
    """Level 1. Where the price is against its own past."""
    return _checked(
        {
            "new week high": f["close"] > f["high168"],
            "50-hour average above the 200-hour": f["ema50"] > f["ema200"],
            "higher than a day ago": f["close"] > f["close24"],
        }
    )


def regime_view(f: dict) -> Opinion:
    """Level 1. Whether the market as a whole is rising."""
    return Opinion({"up": 1.0, "flat": 0.5}.get(f["trend"], 0.0), ("market rising",) if f["trend"] == "up" else ())


def flow(f: dict) -> Opinion:
    """Level 1. Whether trading agrees with the price. Read from candles, not from the list of trades."""
    return _checked(
        {
            "buyers closed the hours high": f["cmf24"] > 0,
            "volume above its 24-hour mean": f["volume"] > f["volume24"],
            "a day's trading at least the usual": f["turnover24"] >= f["turnover_usual"],
        }
    )


SPECIALISTS = {"technical": technical, "regime": regime_view, "flow": flow}


def bear(f: dict) -> tuple[str, ...]:
    """Level 2. Looks only for reasons not to buy."""
    found = {
        "stretched far above its long average": f["close"] - f["ema200"] > STRETCHED * f["reach"] * f["close"],
        "the hour closed in the lower half of its range": f["close"] - f["low"] < (f["high"] - f["low"]) / 2,
    }
    return tuple(name for name, raised in found.items() if raised)


@dataclass
class Memory:
    """What the committee remembers of its own entries on one coin. It knows nothing of real trades."""

    entered: float | None = None  # the price of an entry it still counts as open
    ended: deque = field(default_factory=lambda: deque(maxlen=REMEMBERED))  # (when, result after costs)

    def failed(self, now: datetime) -> int:
        """Short memory: entries that ended at a loss in the last three days."""
        return sum(1 for when, result in self.ended if result < 0 and now - when <= RECENT)

    def lesson(self) -> float | None:
        """Long memory: what its last entries came to on average. Nothing until there are enough of them."""
        return float(np.mean([result for _, result in self.ended])) if len(self.ended) >= ENOUGH else None

    def learn(self, said: Proposal) -> None:
        close = said.evidence["close"]
        if said.action == "sell" and self.entered is not None:
            self.ended.append((said.candle, close / self.entered - 1 - COST))
            self.entered = None
        elif said.action == "buy" and said.confidence >= BAR and self.entered is None:
            self.entered = close


def critic(memory: Memory, now: datetime) -> tuple[str, ...]:
    """Level 3. Reflects on the committee's own record, and objects where it has been wrong lately."""
    objections = ["an entry failed in the last three days"] * min(memory.failed(now), 2)
    lesson = memory.lesson()
    if lesson is not None and lesson < 0:
        objections.append("its recent entries on this coin lost on average")
    return tuple(objections)


def decide(pair: str, candle: datetime, f: dict, memory: Memory) -> Proposal:
    """One hour of the committee, from the numbers of that hour and what it remembers. It changes nothing."""
    numbers = {name: value for name, value in f.items() if name not in ("condition", "trend")}
    sitting = team(f["condition"])
    opinions = {name: SPECIALISTS[name](f) for name in sitting.weights}
    against, doubts = bear(f), critic(memory, candle)
    # Level 2, the director: the bull's case is every opinion at its weight, the bear's is its objections.
    bull = sum(weight * opinions[name].score for name, weight in sitting.weights.items())
    revised = round(min(1.0, max(0.0, float(bull) - OBJECTION * (len(against) + len(doubts)))), 4)
    lesson = memory.lesson()
    numbers |= {name: opinion.score for name, opinion in opinions.items()}
    numbers |= {
        "bull": bull,
        "bear": OBJECTION * len(against),
        "critic": OBJECTION * len(doubts),
        "failed72": memory.failed(candle),
        "remembered": len(memory.ended),
        "remembered_mean": 0.0 if lesson is None else lesson,
    }
    evidence = {name: round(float(value), 6) for name, value in numbers.items()}
    # Leaving is never argued about: one clear reason is enough.
    if f["trend"] == "down":
        return Proposal(pair, candle, "sell", 1.0, "the market turned down", evidence)
    if f["close"] < f["low48"]:
        return Proposal(pair, candle, "sell", 1.0, "close below the lowest close of the last 48 hours", evidence)
    thoughts = [f"team {sitting.name}", *(point for opinion in opinions.values() for point in opinion.points)]
    thoughts += [f"bear: {point}" for point in against] + [f"critic: {point}" for point in doubts]
    # A new week high is what puts buying on the table. With it the committee proposes, at the confidence
    # the debate left: the risk gate turns a weak one down, and the journal keeps the whole argument.
    wanted = bool(opinions) and "new week high" in opinions["technical"].points
    return Proposal(pair, candle, "buy" if wanted else "hold", revised, "; ".join(thoughts), evidence)


def facts(candles: DataFrame) -> dict:
    """Every number the committee argues about, from the last WINDOW candles. Plain arithmetic, no opinions."""
    close, high, low, volume = (candles[name].to_numpy(dtype=float) for name in ("close", "high", "low", "volume"))
    spread = high[-DAY:] - low[-DAY:]
    # +1 for an hour that closed at its top, -1 at its bottom, each counted by its volume.
    place = np.divide(2 * close[-DAY:] - high[-DAY:] - low[-DAY:], spread, out=np.zeros(DAY), where=spread > 0)
    traded = volume[-DAY:].sum()
    days = sliding_window_view(close * volume, DAY).sum(axis=1)  # USDT traded in every 24 hours
    condition = regime.label(candles).iloc[-1]
    return {
        "condition": condition,
        "trend": condition.split(",")[0],
        "close": close[-1],
        "high": high[-1],
        "low": low[-1],
        "close24": close[-1 - DAY],
        "high168": close[-1 - WEEK : -1].max(),
        "low48": close[-1 - TWO_DAYS : -1].min(),
        "ema50": talib.EMA(close, 50)[-1],
        "ema200": talib.EMA(close, 200)[-1],
        "reach": float(regime.reach(candles.iloc[-(regime.WEEK + regime.DAY) :]).iloc[-1]),
        "cmf24": float((place * volume[-DAY:]).sum() / traded) if traded > 0 else 0.0,
        "volume": volume[-1],
        "volume24": volume[-1 - DAY : -1].mean(),
        "turnover24": days[-1],
        "turnover_usual": float(np.median(days)),
    }


class CommitteeAnalyst:
    """Reads candles and proposes, and can do nothing else. Its memory is of its own proposals only."""

    name = "committee-v1"

    def __init__(self) -> None:
        self.memory: dict[str, Memory] = {}  # one for each coin: what one coin did later must not reach another
        self.said: dict[str, dict[datetime, Proposal]] = {}

    def propose(self, pair: str, candles: DataFrame) -> Proposal:
        candle = candles["date"].iloc[-1].to_pydatetime()
        if len(candles) < WINDOW:
            return Proposal(pair, candle, "hold", 0.0, f"needs {WINDOW} candles")
        said = self.said.setdefault(pair, {})
        if candle in said:
            return said[candle]  # asked again about the same hour: the same answer, and nothing learned twice
        found = facts(candles.iloc[-WINDOW:])
        if said and candle < next(reversed(said)):
            # An hour older than what it has already seen is answered without memory, and teaches nothing.
            return decide(pair, candle, found, Memory())
        memory = self.memory.setdefault(pair, Memory())
        proposal = said[candle] = decide(pair, candle, found, memory)
        memory.learn(proposal)
        if len(said) > KEPT:
            del said[next(iter(said))]
        return proposal


class AgentCommittee(GatedStrategy):
    analysts = (CommitteeAnalyst,)
