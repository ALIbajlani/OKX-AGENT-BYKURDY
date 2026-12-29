"""A language model as an adviser: the trend rules of AgentSlowTrend, bought only when the adviser does not object.

This is the first analyst here that hears a model. The model is given no power: the technical side is the
baseline's own analyst, unchanged, and the adviser can only take a purchase away. It never proposes one, it
never stops a sale, and where it cannot be heard nothing is bought. What it is shown is a handful of shares
and ratios that Python computed from the candles. It is told neither the coin nor the date nor any price,
so that it cannot answer from what it may remember of the past.

Experimental. The question below is the rule: it was written before any answer had been seen, and changing
a word of it is a new experiment (this file is part of the version the evaluation records).
"""

import hashlib
from dataclasses import replace

import numpy as np
import talib
from AgentSlowTrend import SlowTrendAnalyst
from pandas import DataFrame

from okx_agent import adviser, journal, regime
from okx_agent.analyst import WINDOW, Proposal
from okx_agent.gated import GatedStrategy


MODEL = "claude-opus-5-6"
DAY, WEEK, FORTNIGHT = 24, 168, 336  # hours

SYSTEM = """You advise an automated trend-following rule that trades coins on a spot market with pretend money. \
The rule has already decided to buy. Your only power is to object to this one purchase: you cannot buy, sell, \
size a trade or change anything else.

The rule buys when the price is above its 200-hour average, that average is higher than it was a day before, \
and the hour closed above the highest close of the previous week. It sells when the price closes below its \
lowest close of two days, or at a stop 5% below the entry. Buying and selling again costs about 0.4% together.

You are shown only shares and ratios that describe the market at this hour. You are not told which coin it is, \
nor the date, nor any price, and you should not guess them.

Object only when these numbers give a specific reason, one you can name, to expect this purchase to do worse \
than the rule's usual purchase. A breakout that looks like any other breakout is not a reason. When you are \
unsure, do not object.

Answer with three fields: objects (true or false), reason (one plain sentence in English that names the \
numbers which decided it), reason_ar (the same sentence in Arabic)."""

# What each number is called in the question, in the order it is asked.
SHOWN = {
    "change_1d_pct": "price change over the last day, %",
    "change_7d_pct": "price change over the last 7 days, %",
    "change_14d_pct": "price change over the last 14 days, %",
    "above_average_pct": "price above its 200-hour average, %",
    "average_change_1d_pct": "change of that average over the last day, %",
    "above_week_high_pct": "close above the highest close of the previous week, %",
    "below_14d_high_pct": "price against the highest price of 14 days, %",
    "above_14d_low_pct": "price against the lowest price of 14 days, %",
    "usual_day_range_pct": "usual distance between a day's low and high, % of the price",
    "last_day_range_pct": "distance between the last day's low and high, % of the price",
    "rsi14": "RSI of 14 hours",
    "volume_vs_day": "this hour's volume against the mean hour of the day before, times",
    "day_volume_vs_usual": "the last day's volume against the mean day of 14 days, times",
    "hours_up_of_24": "hours of the last 24 that closed higher than the hour before",
}
# An invented hour, for trying the connection. It is no real market.
EXAMPLE = dict(zip(SHOWN, (3.1, 9.4, 12.0, 6.2, 0.4, 0.8, -0.3, 17.5, 3.4, 5.9, 71.0, 2.6, 1.8, 15.0), strict=True))


def picture(candles: DataFrame) -> dict[str, float]:
    """What the adviser is shown: shares and ratios only, from these candles and nothing later.

    The same market at a thousand times the price, or in another year, gives the same picture.
    """
    recent = candles.iloc[-WINDOW:]
    close, high, low, volume = (recent[name].to_numpy(dtype=float) for name in ("close", "high", "low", "volume"))
    average = talib.EMA(close, 200)

    def above(now: float, then: float) -> float:
        return 100 * (now / then - 1)

    found = {
        "change_1d_pct": above(close[-1], close[-1 - DAY]),
        "change_7d_pct": above(close[-1], close[-1 - WEEK]),
        "change_14d_pct": above(close[-1], close[-1 - FORTNIGHT]),
        "above_average_pct": above(close[-1], average[-1]),
        "average_change_1d_pct": above(average[-1], average[-1 - DAY]),
        "above_week_high_pct": above(close[-1], close[-1 - WEEK : -1].max()),
        "below_14d_high_pct": above(close[-1], high[-FORTNIGHT:].max()),
        "above_14d_low_pct": above(close[-1], low[-FORTNIGHT:].min()),
        "usual_day_range_pct": 100 * regime.reach(recent).iloc[-1],
        "last_day_range_pct": 100 * (high[-DAY:].max() - low[-DAY:].min()) / close[-1],
        "rsi14": talib.RSI(close, 14)[-1],
        "volume_vs_day": volume[-1] / volume[-1 - DAY : -1].mean(),
        "day_volume_vs_usual": volume[-DAY:].sum() / (volume[-FORTNIGHT:].sum() / 14),
        "hours_up_of_24": float((np.diff(close[-1 - DAY :]) > 0).sum()),
    }
    # Two decimals: finer than that is noise, and it would let a price be worked back out of the ratios.
    return {name: round(float(found[name]), 2) for name in SHOWN}


def question(seen: dict[str, float], state: str) -> str:
    lines = [f"- {words}: {seen[name]:g}" for name, words in SHOWN.items()]
    return "\n".join(
        ["The rule proposes to buy now. The market, as the rule's hour closed:", f"- state of the market: {state}", *lines,
         "Do you object to this purchase?"]
    )  # fmt: skip


# The version of what the adviser is told and asked: the model and how hard it thinks, the instructions, and the
# question as it is worded around an invented hour. A changed word anywhere is another version.
PROMPT = hashlib.sha256("\n".join((MODEL, adviser.EFFORT, SYSTEM, question(EXAMPLE, "state"))).encode()).hexdigest()[:16]


def decide(technical: Proposal, advice: adviser.Advice | None, seen: dict[str, float]) -> Proposal:
    """What becomes of a purchase the technical analyst proposes, once the adviser has been asked."""
    if advice is None:
        said, confidence, numbers = ["adviser: not heard"], 0.0, {}
    else:
        # Both languages travel in one part of the reason: the journal has no other place for words.
        words = f"{advice.reason} [ar] {advice.reason_ar}"
        numbers = {"adviser_objects": float(advice.objects)}
        if advice.objects:
            said, confidence = ["adviser was heard", f"adviser objects: {words}"], 0.5
        else:
            said, confidence = ["adviser was heard", "adviser does not object", f"adviser says: {words}"], 1.0
    # The confidence is the weaker of the two views, so the risk gate refuses whatever the adviser objects to.
    return replace(
        technical, confidence=min(technical.confidence, confidence),
        reason="; ".join([technical.reason, *said]), evidence=technical.evidence | seen | numbers,
    )  # fmt: skip


class AdviserTrendAnalyst:
    """The baseline's fixed rules, and a language model that may object to what they propose. It can do nothing else."""

    name = "adviser-trend-v1"

    def __init__(self) -> None:
        self.technical = SlowTrendAnalyst()
        self.waiting = {}  # what the adviser would be asked about each proposed purchase
        self.given = {}  # what it answered, and which answer that was: (pair, candle) -> the link the gate writes down

    def propose(self, pair: str, candles: DataFrame) -> Proposal:
        found = self.technical.propose(pair, candles)
        if found.action != "buy":
            return found  # waiting and leaving are the technical analyst's alone, and cost no question
        seen = picture(candles)
        state = regime.label(candles.iloc[-WINDOW:]).iloc[-1]
        self.waiting[pair, found.candle] = (found, seen, question(seen, state))
        return replace(found, reason=f"{found.reason}; adviser: not asked", evidence=found.evidence | seen)

    def second_opinion(self, proposal: Proposal) -> Proposal:
        """The gate asks for this once nothing else stands against the purchase: most proposals find no free seat."""
        found, seen, asked = self.waiting[proposal.pair, proposal.candle]
        advice = adviser.ask(MODEL, SYSTEM, asked)
        if advice is not None and advice.key != adviser.named(MODEL, SYSTEM, asked)[0]:
            # An answer to another question is no answer to this one, whatever it says. Nothing is bought on it.
            journal.incident("adviser", f"{proposal.pair}: the answer handed back for {proposal.candle} belongs to another question, so it was not used")
            advice = None
        self.given[proposal.pair, proposal.candle] = {
            "heard": advice is not None,
            "objects": None if advice is None else advice.objects,
            "answer": None if advice is None else advice.key,  # its name in the kept answers (advice.sqlite)
            "answered": None if advice is None else advice.answered,
            "model": None if advice is None else advice.model,
            "prompt": PROMPT,
            "shown": hashlib.sha256(asked.encode()).hexdigest()[:16],  # what it was shown of this coin and hour
        }
        return decide(found, advice, seen)

    def advice_given(self, pair: str, candle) -> dict | None:
        """Which answer a purchase of this coin and hour hung on. The adviser is told neither: the link is kept here."""
        return self.given.get((pair, candle))


class AdviserTrend(GatedStrategy):
    analysts = (AdviserTrendAnalyst,)
