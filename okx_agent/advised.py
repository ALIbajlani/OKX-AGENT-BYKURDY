"""What the adviser's objections were worth: set beside what the same rules did without an adviser.

Read from the journal, from the newest study run of the strategy with the adviser and of the one without it,
and from nothing after the line of the kept-aside period. Every decision the adviser was asked about carries
the name of the answer it hung on (the gate writes it beside the decision), so each answer can be followed
to what came of it.

An objection takes a purchase away, so what that purchase would have done is not in the adviser's own run.
It is looked up in the run without an adviser: the same coin, bought on the same hour. Where that run bought
it and the trade has closed, the objection is counted as useful (the trade lost) or as a false warning (it
gained); a trade that ended exactly even is counted as neither. Where that run did not buy it, or its
trade has not closed, nothing is known and nothing is assumed. The two runs do not hold the same seats at
the same hours, and a trade's size is the one it had without the adviser, so this is a comparison of
purchases; the totals of the two runs are given beside it for what the adviser changed as a whole. Two runs
are compared only when they cover the same period under the same limits.

Nothing here decides anything. A convincing sentence is not counted: only what came of the purchase is.
"""

import argparse
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from pandas import Timestamp

from okx_agent import backtest, journal


WITH, WITHOUT = "AdviserTrend", "AgentSlowTrend"
FEWEST = 30  # objections whose outcome is known, before a rate is more than a handful of stories


def _newest(db, strategy: str) -> dict:
    """The newest run of the strategy that is not paper trading and holds decisions: its name, its period, its limits."""
    found = None
    for run, first, last, marks in db.execute(
        "SELECT r.run, r.first, r.last, r.marks FROM runs r WHERE r.strategy=? AND EXISTS (SELECT 1 FROM decisions d WHERE d.run=r.run)"
        " ORDER BY r.rowid", (strategy,)
    ):  # fmt: skip
        if not run.startswith(journal.LIVE):
            found = {"run": run, "first": first, "last": last, "marks": marks}
    if found is None:
        raise ValueError(f"the journal holds no study run of {strategy}")
    try:
        starts = (json.loads(found.pop("marks") or "{}") or {}).get("starts") or [{}]
        found["limits"] = starts[-1].get("limits")
    except (ValueError, AttributeError, IndexError):
        found["limits"] = None
    return found


def _comparable(one: dict, other: dict) -> None:
    """Two runs are set side by side only when they cover the same hours under the same limits."""
    if (one["first"], one["last"]) != (other["first"], other["last"]):
        raise ValueError(
            f"the two runs cover different periods ({one['run']}: {one['first']} to {one['last']}; {other['run']}: {other['first']} to"
            f" {other['last']}). Study both strategies again on the same period first"
        )
    if one["limits"] != other["limits"]:
        raise ValueError(f"the two runs were decided under different limits ({one['run']} and {other['run']}). Study both again first")


def _rows(db, run: str) -> list[dict]:
    rows = [dict(row) for row in db.execute("SELECT * FROM decisions WHERE run=? AND action='buy' ORDER BY candle, id", (run,))]
    cut = backtest.line()
    late = sum(1 for row in rows if cut is not None and Timestamp(row["candle"]) >= cut)
    if late:
        raise ValueError(f"{run} holds {late} decisions of the kept-aside period (from {cut:%F}): nothing is measured on those")
    for row in rows:
        # Bought before the line and held past it: what came of it rests on kept-aside prices, so it counts as not known.
        if cut is not None and row["closed"] and Timestamp(row["closed"]) >= cut:
            row["profit_usdt"] = None
        try:
            facts = json.loads(row["facts"]) if row.get("facts") else {}
        except ValueError:
            facts = {}
        advice = facts.get("advice") if isinstance(facts, dict) else None
        row["advice"] = advice if isinstance(advice, dict) else None
    return rows


def _total(rows: list[dict]) -> dict:
    closed = [row["profit_usdt"] for row in rows if row["approved"] and row["profit_usdt"] is not None]
    return {"trades": len(closed), "won": sum(profit > 0 for profit in closed), "profit": float(sum(closed))}


def measure(advised: list[dict], plain: list[dict]) -> dict:
    """The adviser's answers of one run, each followed to what came of the purchase, with or without it."""
    without = {(row["pair"], row["candle"]): row for row in plain if row["approved"] and row["profit_usdt"] is not None}
    linked = [row for row in advised if row["advice"]]
    unreadable = [row for row in linked if row["advice"].get("heard") is None]  # the gate could not read the link
    heard = [row for row in linked if row["advice"].get("heard") is True]
    objected = [row for row in heard if row["advice"].get("objects")]
    agreed = [row for row in heard if row["advice"].get("objects") is False]
    known = [without[row["pair"], row["candle"]]["profit_usdt"] for row in objected if (row["pair"], row["candle"]) in without]
    useful, false = [profit for profit in known if profit < 0], [profit for profit in known if profit > 0]
    bought = [row["profit_usdt"] for row in agreed if row["approved"] and row["profit_usdt"] is not None]
    return {
        "asked": len(linked), "heard": len(heard), "not_heard": len(linked) - len(heard) - len(unreadable),
        "unreadable": len(unreadable),
        "answers": len({row["advice"].get("answer") for row in heard}),  # the same picture is asked once and its answer kept
        "prompts": sorted({row["advice"].get("prompt") for row in linked if row["advice"].get("prompt")}),
        "agreed": len(agreed), "objected": len(objected),
        "objections_known": len(known), "objections_unknown": len(objected) - len(known),
        "useful": len(useful), "false": len(false), "even": len(known) - len(useful) - len(false),
        "avoided_losses": float(-sum(useful)), "missed_gains": float(sum(false)),
        "useful_rate": len(useful) / len(known) if known else None,
        "false_rate": len(false) / len(known) if known else None,
        "agreed_bought": len(bought), "agreed_won": sum(profit > 0 for profit in bought), "agreed_profit": float(sum(bought)),
        "enough": len(known) >= FEWEST,
        "with": _total(advised), "without": _total(plain),
    }


def of(strategy: str = WITH, baseline: str = WITHOUT, path: Path | None = None) -> dict:
    path = path or journal.JOURNAL
    with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        one, other = _newest(db, strategy), _newest(db, baseline)
        _comparable(one, other)
        found = measure(_rows(db, one["run"]), _rows(db, other["run"]))
    return found | {"strategy": strategy, "baseline": baseline, "runs": {"with": one["run"], "without": other["run"]}, "period": [one["first"], one["last"]]}


def report(found: dict) -> str:
    lines = [f"What the adviser of {found['strategy']} was worth, beside {found['baseline']} without one"]
    lines.append(f"  runs: {found['runs']['with']}  and  {found['runs']['without']}, both {found['period'][0]} to {found['period'][1]}")
    if not found["asked"]:
        return "\n".join([*lines, "  NOTHING TO MEASURE: no decision of this run names an answer of the adviser (it was written before answers were linked, or the adviser was never asked)."])
    lines.append(
        f"  asked about {found['asked']} purchases, heard on {found['heard']} ({found['answers']} different answers kept), not heard on {found['not_heard']}"
        + (f", and for {found['unreadable']} the link to its answer could not be read" if found["unreadable"] else "")
    )
    lines.append(f"  it did not object to {found['agreed']} and objected to {found['objected']}")
    if found["agreed_bought"]:
        lines.append(f"  where it did not object: {found['agreed_bought']} trades closed, {found['agreed_won']} won, {found['agreed_profit']:+.2f} USDT")
    if found["objected"]:
        lines.append(
            f"  of its objections, {found['objections_known']} were purchases the rules made and closed without it, and {found['objections_unknown']} were not: of those nothing is known"
        )
    if found["objections_known"]:
        lines.append(
            f"  useful warnings (the trade lost): {found['useful']} ({found['useful_rate']:.0%}), {found['avoided_losses']:.2f} USDT of losses avoided"
        )
        lines.append(
            f"  false warnings (the trade gained): {found['false']} ({found['false_rate']:.0%}), {found['missed_gains']:.2f} USDT of gains missed"
        )
        if found["even"]:
            lines.append(f"  neither (the trade ended exactly even): {found['even']}")
        lines.append(f"  objections alone: {found['avoided_losses'] - found['missed_gains']:+.2f} USDT, at the size each trade had without the adviser")
        if not found["enough"]:
            lines.append(f"  TOO FEW: under {FEWEST} objections with a known outcome. These are stories, not a rate.")
    one, other = found["with"], found["without"]
    lines.append(
        f"  the whole run with the adviser: {one['trades']} trades, {one['won']} won, {one['profit']:+.2f} USDT;"
        f" without it: {other['trades']} trades, {other['won']} won, {other['profit']:+.2f} USDT; difference {one['profit'] - other['profit']:+.2f} USDT"
    )
    if len(found["prompts"]) > 1:
        lines.append(f"  NOTE: {len(found['prompts'])} versions of the question are mixed in this run. A changed question is another adviser.")
    lines.append("  This is the studied period only. A difference this size has to be set against chance before it means anything.")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--strategy", default=WITH, help="the strategy with an adviser")
    parser.add_argument("--baseline", default=WITHOUT, help="the same rules without one")
    wanted = parser.parse_args()
    try:
        print(report(of(wanted.strategy, wanted.baseline)))
    except (ValueError, sqlite3.Error) as error:
        print(f"NOT MEASURED: {error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
