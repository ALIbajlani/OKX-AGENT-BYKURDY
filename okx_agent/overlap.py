"""How much the analysts say the same thing: whether two of them are two opinions, or one opinion heard twice.

Read from the journal, from the newest study run of each strategy, and from nothing after the line of the
kept-aside period. A proposal counts once for its coin and hour, whether the gate was asked about it or
another analyst's proposal went before it. Two analysts are set side by side by the hours in which they
proposed a purchase: how many each proposed, how many both did, and the share of both among either
(1 means the same hours, 0 means never the same hour). The same is counted for the purchases the gate
approved.

Nothing here decides anything. A high share says only that adding the second analyst to the first adds
little that is new; it says nothing about which of them is right.
"""

import argparse
import sqlite3
import sys
from contextlib import closing
from itertools import combinations
from pathlib import Path

from pandas import Timestamp

from okx_agent import backtest, journal


SAME = 0.5  # from this share on, two analysts are called one opinion heard twice


def _has(db, table: str) -> bool:
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() is not None


def of(strategies: list[str] | None = None, path: Path | None = None) -> dict:
    """Each analyst's proposals and purchases in the newest study run of each strategy, and every pair of analysts compared."""
    path = path or journal.JOURNAL
    with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as db:
        runs = {}  # strategy -> its newest run that is not paper trading and holds decisions
        for run, strategy in db.execute(
            "SELECT r.run, r.strategy FROM runs r WHERE r.strategy IS NOT NULL AND EXISTS (SELECT 1 FROM decisions d WHERE d.run=r.run)"
            " ORDER BY r.rowid"
        ):
            if not run.startswith(journal.LIVE):
                runs[strategy] = run
        missing = sorted(set(strategies or []) - set(runs))
        if missing:
            raise ValueError(f"the journal holds no study run of {', '.join(missing)}")
        wanted = {name: runs[name] for name in (strategies or sorted(runs))}
        cut, said = backtest.line(), {}
        for strategy, run in wanted.items():
            rows = [(analyst, pair, candle, bool(approved)) for analyst, pair, candle, approved in db.execute(
                "SELECT analyst, pair, candle, approved FROM decisions WHERE run=? AND action='buy'", (run,)
            )]  # fmt: skip
            if _has(db, "candidates"):
                rows += [(*row, False) for row in db.execute("SELECT analyst, pair, candle FROM candidates WHERE run=?", (run,))]
            late = sum(1 for _, _, candle, _ in rows if cut is not None and Timestamp(candle) >= cut)
            if late:
                raise ValueError(f"{run} holds {late} proposals of the kept-aside period (from {cut:%F}): nothing is measured on those")
            for analyst, pair, candle, approved in rows:
                one = said.setdefault((strategy, analyst), {"proposed": set(), "bought": set()})
                one["proposed"].add((pair, candle))
                if approved:
                    one["bought"].add((pair, candle))

    def beside(mine: set, theirs: set) -> dict:
        both, either = len(mine & theirs), len(mine | theirs)
        return {"both": both, "either": either, "share": both / either if either else None}

    names = sorted(said)
    return {
        "runs": wanted,
        "analysts": [{"strategy": s, "analyst": a, "proposed": len(said[s, a]["proposed"]), "bought": len(said[s, a]["bought"])} for s, a in names],
        "pairs": [
            {"one": list(one), "other": list(other), "proposed": beside(said[one]["proposed"], said[other]["proposed"]),
             "bought": beside(said[one]["bought"], said[other]["bought"])}
            for one, other in combinations(names, 2)
        ],
    }  # fmt: skip


def report(found: dict) -> str:
    lines = ["What each analyst proposed and what was bought, in the newest study run of its strategy:"]
    lines += [f"  {one['strategy']} / {one['analyst']}: {one['proposed']} purchases proposed, {one['bought']} bought" for one in found["analysts"]]
    lines.append("\nSide by side (share = hours both proposed, among the hours either did):")
    for pair in sorted(found["pairs"], key=lambda pair: -(pair["proposed"]["share"] or 0)):
        proposed, bought = pair["proposed"], pair["bought"]
        if proposed["share"] is None:
            continue
        same = "  ONE OPINION HEARD TWICE" if proposed["share"] >= SAME else ""
        bought_share = "none bought" if bought["share"] is None else f"bought {bought['both']} of {bought['either']} the same ({bought['share']:.0%})"
        lines.append(
            f"  {'/'.join(pair['one'])}  and  {'/'.join(pair['other'])}: proposed {proposed['both']} of {proposed['either']} the same"
            f" ({proposed['share']:.0%}); {bought_share}{same}"
        )
    lines.append("\nA high share says the second adds little that is new. It does not say which of them is right.")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--strategies", nargs="*", help="only these; without it, every strategy the journal holds a study run of")
    wanted = parser.parse_args()
    try:
        print(report(of(wanted.strategies or None)))
    except (ValueError, sqlite3.Error) as error:
        print(f"NOT MEASURED: {error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
