"""Asks what could have happened after one decision, using only candles from before it.

The method comes from the "Time Machine" in github.com/Jakeschincariol/day-trader-skill
(MIT, see THIRD_PARTY.md), rebuilt for hourly OKX candles that never close for the night.
It informs people. The analyst and the risk gate do not use it.
"""

from dataclasses import dataclass

import numpy as np
from pandas import DataFrame


RUNS = 10_000
SEED = 19
NEARBY = 2  # a candle may be replaced by one up to 2 hours earlier or later in the day
MIN_CANDLES = 20 * 24


@dataclass(frozen=True)
class Plan:
    stop: float  # 0.05 = leave 5% below the entry
    target: float
    hours: int  # give up after this many candles
    cost: float  # share of the stake lost to fees and slippage, both ways together


def first_touch(low: np.ndarray, high: np.ndarray, plan: Plan) -> np.ndarray:
    """Per row: -1 stop first, 1 target first, 0 neither. Prices are relative to the entry.

    A candle that touches both counts as the stop, because the order inside it is unknown.
    """
    never = low.shape[1]
    stopped, reached = low <= 1 - plan.stop, high >= 1 + plan.target
    stop_at = np.where(stopped.any(axis=1), stopped.argmax(axis=1), never)
    target_at = np.where(reached.any(axis=1), reached.argmax(axis=1), never)
    return np.where(stop_at == never, target_at < never, np.where(target_at < stop_at, 1, -1))


def _gain(touch: np.ndarray, last: np.ndarray, plan: Plan) -> np.ndarray:
    return np.select([touch == 1, touch == -1], [plan.target, -plan.stop], last - 1) - plan.cost


def _share(touch: np.ndarray) -> dict[str, float]:
    return {
        "target": float((touch == 1).mean()),
        "stop": float((touch == -1).mean()),
        "neither": float((touch == 0).mean()),
    }


def _verdict(share: dict[str, float], plan: Plan) -> str:
    """Compares wins among finished replays with the share needed to break even before costs."""
    finished = share["target"] + share["stop"]
    if finished < 0.1:
        return "rarely_finishes"
    lead = share["target"] / finished - plan.stop / (plan.stop + plan.target)
    if abs(lead) < 0.05:
        return "coin_flip"
    side = "target" if lead > 0 else "stop"
    return f"{'strongly' if abs(lead) >= 0.15 else 'leans'}_{side}"


def simulate(past: DataFrame, plan: Plan, runs: int = RUNS, seed: int = SEED) -> dict:
    """`past` ends with the candle whose close is the entry."""
    if len(past) < MIN_CANDLES:
        raise ValueError(f"needs {MIN_CANDLES} candles before the decision")
    before = past["close"].to_numpy(float)[:-1, None]
    ratios = past[["high", "low", "close"]].to_numpy(float)[1:] / before
    hour = past["date"].dt.hour.to_numpy()
    by_hour = [np.flatnonzero(hour[1:] == h) for h in range(24)]
    counts = np.array([len(x) for x in by_hour])
    table = np.zeros((24, counts.max()), dtype=int)
    for h, rows in enumerate(by_hour):
        table[h, : len(rows)] = rows

    rng = np.random.default_rng(seed)
    steps = hour[-1] + 1 + np.arange(plan.hours)
    slot = (steps + rng.integers(-NEARBY, NEARBY + 1, (runs, plan.hours))) % 24
    drawn = ratios[table[slot, (rng.random(slot.shape) * counts[slot]).astype(int)]]
    close = drawn[:, :, 2].cumprod(axis=1)
    opened = np.hstack([np.ones((runs, 1)), close[:, :-1]])
    touch = first_touch(opened * drawn[:, :, 1], opened * drawn[:, :, 0], plan)
    share = _share(touch)
    bands = np.percentile(close, [5, 25, 50, 75, 95], axis=0)
    return {
        **share,
        "gain": float(_gain(touch, close[:, -1], plan).mean()),
        "verdict": _verdict(share, plan),
        "bands": bands.round(5).tolist(),
        "runs": runs,
        "seed": seed,
        "candles": len(past) - 1,
    }


def happened(candles: DataFrame, entries: list[int], plan: Plan) -> dict | None:
    """What the real candles did after each entry row. Entries without a full future are left out."""
    full = [i for i in entries if i + plan.hours < len(candles)]
    if not full:
        return None
    rows = np.array(full)[:, None] + 1 + np.arange(plan.hours)
    entry = candles["close"].to_numpy(float)[full][:, None]
    low, high, close = (candles[x].to_numpy(float)[rows] / entry for x in ("low", "high", "close"))
    touch = first_touch(low, high, plan)
    return {
        "count": len(full),
        "target": int((touch == 1).sum()),
        "stop": int((touch == -1).sum()),
        "neither": int((touch == 0).sum()),
        "gain": float(_gain(touch, close[:, -1], plan).mean()),
        "path": close[-1].round(5).tolist(),
    }
