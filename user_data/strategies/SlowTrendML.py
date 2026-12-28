"""Phase 2, analyst 3: the baseline's purchases, with a small statistical model that may object to them.

The model forecasts and does nothing else. It proposes no purchase of its own, changes no size, and cannot
reach the risk layer: where the baseline wants to buy, the model says how likely a gain is, and that becomes
the confidence of the proposal. The gate, as always, refuses a confidence under 80%. Leaving is exactly the
baseline's, and the model is not asked about it.

What it learns from, every time it is asked: the same 400 hours the analyst is handed, of the same coin, and
nothing else. No file, no memory of earlier hours, no other coin. From those hours it takes every hour whose
outcome is already known inside the window (the price a day later is there to be read) as an example, fits
a logistic regression on them, and applies it to the hour being decided. So each forecast is made by a model
that has seen only the past of that hour: this is walk-forward by construction, and no example's outcome
reaches beyond the hour before the decision. The examples are all the hours of the window, while the model is
asked only in the hours the baseline wants to buy, which are few and unlike most of them.

What an example is: eight numbers of the hour (the price's change over 1, 6, 24 and 72 hours, how much it
swung in the last day, where it stands between the lowest and highest close of three days, the volume beside
its day's average, and RSI 14), and whether the close a day later was higher by more than the cost of buying
and selling.

The confidence: 0.6 + 0.4 x the model's probability. A probability of one half lands on the gate's 80%, so
the purchase stands while the model thinks a gain at least as likely as not. With too few examples, or
examples that all ended the same way, the model has nothing to say: the probability is one half and the
baseline's purchase stands.

Every number was fixed before the strategy was studied (a day ahead, the eight inputs, the regression as
scikit-learn ships it). None was tried against another. The examples overlap in time, so the model is surer
than it has reason to be. Experimental: nothing here says it gains.
"""

import numpy as np
import talib
from AgentSlowTrend import SlowTrendAnalyst
from pandas import DataFrame
from sklearn.linear_model import LogisticRegression

from okx_agent.analyst import WINDOW, Proposal, plain
from okx_agent.gated import GatedStrategy


AHEAD = 24  # hours: the outcome an example is marked by
PAST = 72  # hours an example's own numbers look back
COST = 0.004  # buying and selling, as a share: a gain smaller than this is no gain
FEWEST = 100  # examples, and at least ten of each kind, before the model is listened to
RARE = 10


def numbers(close: np.ndarray, volume: np.ndarray) -> np.ndarray:
    """The eight numbers of every hour, one row an hour. Rows of the first 72 hours hold gaps and are not used."""
    log = np.log(close)

    def change(hours):
        moved = np.full(len(close), np.nan)
        moved[hours:] = log[hours:] - log[:-hours]
        return moved

    def rolled(values, hours, how):
        out = np.full(len(values), np.nan)
        for end in range(hours, len(values) + 1):
            out[end - 1] = how(values[end - hours : end])
        return out

    hourly = change(1)
    low, high = rolled(close, PAST, np.min), rolled(close, PAST, np.max)
    usual = rolled(volume, AHEAD, np.mean)
    with np.errstate(divide="ignore", invalid="ignore"):
        place = np.where(high > low, (close - low) / (high - low), 0.5)
        traded = np.where((usual > 0) & (volume > 0), np.log(volume / usual), 0.0)
    return np.column_stack([
        hourly, change(6), change(AHEAD), change(PAST), rolled(np.nan_to_num(hourly), AHEAD, np.std),
        place, traded, talib.RSI(close, 14) / 100,
    ])  # fmt: skip


def forecast(close: np.ndarray, volume: np.ndarray) -> tuple[float | None, int, float]:
    """How likely a gain a day after the last hour is, from how many examples, and the share of them that gained.

    No likelihood where the model has nothing to say.
    """
    if not (np.isfinite(close).all() and (close > 0).all() and np.isfinite(volume).all()):
        return None, 0, 0.5  # a price or a volume is missing: nothing is learnt from a window with a hole
    rows = numbers(close, volume)
    known = np.arange(PAST, len(close) - AHEAD)  # hours whose outcome lies inside the window
    gained = close[known + AHEAD] > close[known] * (1 + COST)
    usable = np.isfinite(rows[known]).all(axis=1)
    known, gained = known[usable], gained[usable]
    share = float(gained.mean()) if len(gained) else 0.5
    if len(known) < FEWEST or min(gained.sum(), (~gained).sum()) < RARE or not np.isfinite(rows[-1]).all():
        return None, len(known), share
    middle, spread = rows[known].mean(axis=0), rows[known].std(axis=0)
    spread[spread == 0] = 1.0
    # Fitted to the end, so that two computers land on the same number and not on two near it.
    model = LogisticRegression(tol=1e-8, max_iter=2000).fit((rows[known] - middle) / spread, gained)
    return float(model.predict_proba(((rows[-1] - middle) / spread)[None, :])[0, 1]), len(known), share


class SlowTrendMLAnalyst:
    """The baseline's rules, and a forecast that may lower the confidence of a purchase. It can do nothing else."""

    name = "slow-trend-ml-v1"

    def __init__(self) -> None:
        self.rules = SlowTrendAnalyst()

    def propose(self, pair: str, candles: DataFrame) -> Proposal:
        said = self.rules.propose(pair, candles)
        if said.action != "buy":
            return said
        recent = candles.iloc[-WINDOW:]
        likely, examples, share = forecast(recent["close"].to_numpy(dtype=float), recent["volume"].to_numpy(dtype=float))
        silent, likely = likely is None, 0.5 if likely is None else likely
        evidence = said.evidence | plain({"gain_likely": likely, "examples": examples, "examples_that_gained": share})
        if silent:
            view = f"the model has nothing to say ({examples} examples)"
        else:
            view = f"the model puts a gain a day later at {likely:.0%}, from {examples} examples of which {share:.0%} gained"
        return Proposal(pair, said.candle, "buy", 0.6 + 0.4 * likely, f"{said.reason}; {view}", evidence)


class SlowTrendML(GatedStrategy):
    analysts = (SlowTrendMLAnalyst,)
