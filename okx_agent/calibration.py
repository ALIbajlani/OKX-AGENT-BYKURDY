"""Asks whether the confidence an analyst states says anything about how its trades ended.

Read from the journal of one run, and from nothing after the line of the kept-aside period. A trade counts
as won when it closed with a gain after fees. The scores:

- Brier: the mean squared distance between the stated confidence and what happened (0 is perfect).
- the same for "always say the share won so far", worked out trade by trade from the trades closed before,
  so nothing later is used. A stated confidence that does no better than that says nothing.
- expected calibration error: how far, on average, a stated confidence is from the share that won.
- a confidence read walk-forward from the earlier trades of the same band of stated confidence and the same
  market: what a calibration could have known at each moment, and whether it would have helped.

Nothing here decides anything, and nothing is fitted on the kept-aside period.
"""

import argparse
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from pandas import Timestamp

from okx_agent import backtest, journal


BANDS = 20  # equal steps of stated confidence. Only purchases the gate let through are read, so few of them are ever filled
WARM_UP = 30  # trades before the first one that is scored: the share won "so far" needs a past
FEWEST = 100  # fewer closed trades than this measure nothing about confidence
KINDS = 3  # fewer different stated confidences than this cannot be calibrated at all


def _band(confidence: float) -> int:
    return min(int(confidence * BANDS), BANDS - 1)


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _group(rows: list[dict], key: str) -> dict:
    found: dict[str, list[dict]] = {}
    for row in rows:
        found.setdefault(str(row[key]), []).append(row)
    return {
        name: {
            "trades": len(group),
            "stated": round(_mean([row["confidence"] for row in group]), 4),
            "won": round(_mean([row["won"] for row in group]), 4),
            "brier": round(_mean([(row["confidence"] - row["won"]) ** 2 for row in group]), 4),
        }
        for name, group in sorted(found.items())
    }


def measure(rows: list[dict]) -> dict:
    """`rows`: closed trades in the order of their candles, each with confidence, won (0 or 1), candle, closed, pair, condition."""
    rows = sorted(rows, key=lambda row: row["candle"])
    found = {"trades": len(rows), "enough": len(rows) >= FEWEST, "kinds": len({round(row["confidence"], 3) for row in rows})}
    found["can_be_calibrated"] = found["kinds"] >= KINDS
    if not rows:
        return found
    scored, reference, forward = [], [], []
    for at, row in enumerate(rows):
        if at < WARM_UP:
            continue
        # Only what had closed before this decision was made could have been known then.
        known = [past for past in rows[:at] if past["closed"] <= row["candle"]]
        if len(known) < WARM_UP:
            continue
        base = _mean([past["won"] for past in known])
        alike = [past for past in known if _band(past["confidence"]) == _band(row["confidence"]) and past["condition"] == row["condition"]]
        # One invented win and one invented loss keep a band with few trades away from 0 and 1.
        read = (sum(past["won"] for past in alike) + 1) / (len(alike) + 2) if len(alike) >= WARM_UP else base
        scored.append((row["confidence"] - row["won"]) ** 2)
        reference.append((base - row["won"]) ** 2)
        forward.append((read - row["won"]) ** 2)
    bands = []
    for band in range(BANDS):
        group = [row for row in rows if _band(row["confidence"]) == band]
        if group:
            bands.append({
                "from": band / BANDS, "to": (band + 1) / BANDS, "trades": len(group),
                "stated": round(_mean([row["confidence"] for row in group]), 4), "won": round(_mean([row["won"] for row in group]), 4),
            })  # fmt: skip
    return found | {
        "won": round(_mean([row["won"] for row in rows]), 4),
        "stated": round(_mean([row["confidence"] for row in rows]), 4),
        "brier_all": round(_mean([(row["confidence"] - row["won"]) ** 2 for row in rows]), 4),
        "calibration_error": round(sum(band["trades"] * abs(band["stated"] - band["won"]) for band in bands) / len(rows), 4),
        "reliability": bands,
        # The three scores below are of the same trades: those after the warm-up.
        "scored": len(scored),
        "brier": round(_mean(scored), 4) if scored else None,
        "brier_of_share_so_far": round(_mean(reference), 4) if reference else None,
        "brier_walk_forward": round(_mean(forward), 4) if forward else None,
        "by_condition": _group(rows, "condition"),
        "by_pair": _group(rows, "pair"),
    }


def of_run(run: str | None = None, strategy: str | None = None, path: Path | None = None) -> dict:
    """The closed trades of one run, by analyst. Without a run: the newest one of the strategy that holds closed trades."""
    path = path or journal.JOURNAL
    with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        if run is None:
            newest = db.execute(
                "SELECT d.run FROM decisions d LEFT JOIN runs r ON r.run=d.run WHERE d.profit_usdt IS NOT NULL"
                " AND (? IS NULL OR r.strategy=?) ORDER BY d.id DESC LIMIT 1",
                (strategy, strategy),
            ).fetchone()
            if newest is None:
                raise ValueError(f"the journal holds no closed trade of {strategy or 'any strategy'}")
            run = newest[0]
        rows = db.execute(
            "SELECT * FROM decisions WHERE run=? AND approved=1 AND profit_usdt IS NOT NULL ORDER BY candle, id", (run,)
        ).fetchall()
    # Paper trading is not the kept-aside period: its trades are new, seen once as they happen, and may be read.
    cut = None if run.startswith(journal.LIVE) else backtest.line()
    late = [row["closed"] for row in rows if cut is not None and row["closed"] and Timestamp(row["closed"]) >= cut]
    if late:
        raise ValueError(f"{run} holds {len(late)} trades of the kept-aside period (from {cut:%F}): confidence is not measured on those")
    by_analyst: dict[str, list[dict]] = {}
    for row in rows:
        facts = json.loads(row["facts"]) if "facts" in row.keys() and row["facts"] else {}
        by_analyst.setdefault(row["analyst"], []).append({
            "confidence": row["confidence"], "won": int(row["profit_usdt"] > 0), "candle": row["candle"],
            "closed": row["closed"] or row["candle"], "pair": row["pair"], "condition": facts.get("condition", "not recorded"),
        })  # fmt: skip
    return {"run": run, "analysts": {name: measure(group) for name, group in sorted(by_analyst.items())}}


def report(found: dict) -> str:
    lines = [f"Confidence against results, {found['run']}"]
    for name, one in found["analysts"].items():
        lines.append(f"\n{name}: {one['trades']} closed trades")
        if not one["trades"]:
            continue
        lines.append(f"  stated {one['stated']:.0%} on average, {one['won']:.0%} won. Calibration error {one['calibration_error']:.3f}")
        if not one["can_be_calibrated"]:
            lines.append(f"  NOT CALIBRATABLE: only {one['kinds']} different stated confidence(s) among its trades, too few to tell one trade from another by it.")
        if not one["enough"]:
            lines.append(f"  TOO FEW: under {FEWEST} closed trades. The numbers are shown, and decide nothing.")
        if one["scored"]:
            lines.append(
                f"  on the {one['scored']} trades after the warm-up, Brier score (lower is better):"
                f" as stated {one['brier']:.4f}, 'the share won so far' {one['brier_of_share_so_far']:.4f},"
                f" read walk-forward from earlier trades {one['brier_walk_forward']:.4f}"
            )
        for title, key in (("by market", "by_condition"), ("by pair", "by_pair")):
            lines.append(f"  {title}: " + "; ".join(f"{group} {part['won']:.0%} of {part['trades']}" for group, part in one[key].items()))
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--strategy", help="the newest run of this strategy that holds closed trades")
    parser.add_argument("--run", help="this run exactly")
    wanted = parser.parse_args()
    try:
        print(report(of_run(wanted.run, wanted.strategy)))
    except (ValueError, OSError, sqlite3.Error) as error:
        print(f"STOPPED: {error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
