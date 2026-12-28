"""Asks how much of a good result is owed to having picked it from several.

Thirteen strategies measured on the same prices: the best of them looks good even if none is any good.
Three things are worked out from the weekly results the trials already hold, with nothing run again and
nothing read from the kept-aside period:

- walk-forward: a strategy's result in each later stretch of the studied period, beside what it had made
  before that stretch. Nothing here is fitted, so this shows whether a result holds through time.
- chosen, then tested: the weeks are cut into blocks, half of them are used to pick the best strategy and
  the other half to see where the pick then stands among the others, for every way of halving. The share of
  ways in which the pick ends in the lower half is the probability of backtest overfitting (Bailey, Borwein,
  Lopez de Prado and Zhu). Near one half means picking the best is no better than picking at random.
- the periods a fitted analyst may learn from and be asked about: each test stretch after its training
  stretch, with a gap between them as long as the analyst's window, so that no training hour shares a
  candle with a tested one.
"""

import argparse
import math
import sys
from itertools import combinations

from pandas import Timedelta, Timestamp

from okx_agent import compare, gated
from okx_agent.analyst import WINDOW


BLOCKS = 8  # the weeks are cut into this many blocks: 70 ways of halving them
PARTS = 4
EMBARGO = Timedelta(hours=WINDOW)


def folds(first: Timestamp, last: Timestamp, parts: int = PARTS, embargo: Timedelta = EMBARGO) -> list[dict]:
    """Training and test stretches that walk forward through a period, the training one always growing.

    Training ends `embargo` before its test begins. The first part is only ever trained on.
    """
    if parts < 2 or last <= first:
        raise ValueError("a walk forward needs at least two parts and a period with a length")
    step = (last - first) / parts
    found = []
    for part in range(1, parts):
        begins = (first + step * part).ceil("h")
        ends = last if part == parts - 1 else (first + step * (part + 1)).ceil("h") - Timedelta(hours=1)
        if begins - embargo <= first:
            raise ValueError("the period is too short for a gap of that length before the first test stretch")
        found.append({"train": (first, begins - embargo), "test": (begins, ends)})
    return found


def _cut(weeks: list[float], blocks: int) -> list[list[float]]:
    size = len(weeks) / blocks
    return [weeks[round(at * size) : round((at + 1) * size)] for at in range(blocks)]


def walk(weeks: list[float], parts: int = PARTS) -> list[dict]:
    """Each later part of the period: what it brought, and what the parts before it had brought together."""
    cut = _cut(weeks, parts)
    return [
        {"part": at + 1, "weeks": len(cut[at]), "before": round(sum(map(sum, cut[:at])), 4), "then": round(sum(cut[at]), 4)}
        for at in range(1, parts)
    ]


def chosen_then_tested(table: dict[str, list[float]], blocks: int = BLOCKS) -> dict:
    """`table`: for every strategy that could be picked, its result week by week over the same weeks."""
    names = sorted(table)
    if len(names) < 2:
        raise ValueError("picking needs at least two strategies to pick from")
    if len({len(weeks) for weeks in table.values()}) != 1 or len(table[names[0]]) < blocks:
        raise ValueError("the strategies were not measured over the same weeks, or over too few")
    cut = {name: [sum(block) for block in _cut(table[name], blocks)] for name in names}
    logits, picks, gains = [], {name: 0 for name in names}, []
    for inside in combinations(range(blocks), blocks // 2):
        outside = [block for block in range(blocks) if block not in inside]
        studied = {name: sum(cut[name][block] for block in inside) for name in names}
        later = {name: sum(cut[name][block] for block in outside) for name in names}
        pick = max(names, key=lambda name: (studied[name], name))
        picks[pick] += 1
        # Where the pick stands afterwards, from just above 0 (last) to just under 1 (first). Equal results share a place.
        below = sum(1 for name in names if later[name] < later[pick]) + 0.5 * sum(1 for name in names if later[name] == later[pick])
        place = below / len(names)
        place = min(max(place, 0.5 / len(names)), 1 - 0.5 / len(names))
        logits.append(math.log(place / (1 - place)))
        gains.append((studied[pick], later[pick]))
    ways = len(logits)
    return {
        "strategies": names,
        "ways": ways,
        # A pick that lands exactly in the middle counts half: counted whole, pure chance would read above one half.
        "overfitting": round(sum(1.0 if value < 0 else 0.5 if value == 0 else 0.0 for value in logits) / ways, 4),
        "picked": {name: round(count / ways, 4) for name, count in picks.items() if count},
        "pick_made_when_studied": round(sum(inside for inside, _ in gains) / ways, 4),
        "pick_made_afterwards": round(sum(later for _, later in gains) / ways, 4),
        "pick_lost_afterwards": round(sum(1 for _, later in gains if later < 0) / ways, 4),
    }


def of_trials(trials: dict | None = None) -> dict:
    """From what the trials hold. Only strategies that trade through the gate, traded at all, and share the prices of the baseline."""
    trials = compare.load() if trials is None else trials
    base = trials.get(compare.BASELINE)
    if not base:
        raise ValueError(f"{compare.BASELINE} has no trial yet: run the comparison first")
    left_out, table = {}, {}
    for name, found in sorted(trials.items()):
        why = (
            "it was measured on other prices" if found["data"] != base["data"] or len(found["weeks"]) != len(base["weeks"])
            else "it made no trade" if not found["train"]["trades"]
            else "it does not trade through the risk gate" if gated.ungated(name)
            else None
        )  # fmt: skip
        if why:
            left_out[name] = why
        else:
            table[name] = found["weeks"]
    stale = sorted(name for name in table if compare.current(name) != trials[name]["version"])
    return {
        "prices": base["data"],
        "weeks": len(base["weeks"]),
        "left_out": left_out,
        "measured_on_older_code": stale,
        "walk_forward": {name: walk(weeks) for name, weeks in table.items()},
        "picking": chosen_then_tested(table),
    }


def report(found: dict) -> str:
    picking = found["picking"]
    lines = [
        f"{len(picking['strategies'])} strategies over the same {found['weeks']} weeks of the studied period (prices {found['prices']}).",
        "Results are in USDT, after fees and the assumed slippage.",
    ]
    lines += [f"  left out: {name}, {why}" for name, why in found["left_out"].items()]
    if found["measured_on_older_code"]:
        lines.append(f"  measured before the code last changed: {', '.join(found['measured_on_older_code'])}. Measure them again before leaning on this.")
    lines.append("\nWalk forward: what each later quarter brought, beside what had been made before it")
    for name, parts in found["walk_forward"].items():
        lines.append(f"  {name:<16}" + "   ".join(f"before {part['before']:+8.2f} then {part['then']:+8.2f}" for part in parts))
    lines += [
        f"\nChosen, then tested ({picking['ways']} ways of halving the weeks):",
        f"  the strategy that looked best on one half ended in the lower half of the others on the other half in {picking['overfitting']:.0%} of the ways.",
        f"  it had made {picking['pick_made_when_studied']:+.2f} on the half it was picked on, and made {picking['pick_made_afterwards']:+.2f} on the other;"
        f" it lost there in {picking['pick_lost_afterwards']:.0%} of the ways.",
        "  picked most often: " + ", ".join(f"{name} {share:.0%}" for name, share in sorted(picking["picked"].items(), key=lambda one: -one[1])),
        "  Near 50% means that picking the best of these is no better than picking one at random.",
    ]
    return "\n".join(lines)


def main() -> int:
    argparse.ArgumentParser(description=__doc__.split("\n")[0]).parse_args()
    try:
        print(report(of_trials()))
    except ValueError as error:
        print(f"STOPPED: {error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
