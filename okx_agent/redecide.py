"""Puts a recorded decision to the sixteen rules again, from what was written beside it, and tells its story.

Since version 2 of the journal every decision carries the facts the risk layer was asked with, and its run
carries the limits. Nothing else is needed to work the answer out again: no candles, no trades, no clock.
An answer that comes out differently means the record or the rules changed, and that is said. Read only.
"""

import argparse
import json
import sqlite3
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path

from okx_agent import journal
from okx_agent.analyst import Proposal
from okx_agent.risk import Verdict, decide, read_back


ASKED = ("day_loss", "drawdown", "recent_loss", "exposure", "complete", "halted", "reach", "condition", "linked_exposure")


def _open(path: Path | None) -> sqlite3.Connection:
    path = path or journal.JOURNAL
    db = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    return db


def _has(db: sqlite3.Connection, table: str, column: str | None = None) -> bool:
    columns = [found[1] for found in db.execute(f"PRAGMA table_info({table})")]
    return bool(columns) and (column is None or column in columns)


def again(row: sqlite3.Row, marks: dict) -> dict:
    """One decision, decided again. `same` is None when the record of before version 2 holds no facts."""
    recorded = {"approved": bool(row["approved"]), "reasons": [r for r in row["risk_reasons"].split("; ") if r]}
    found = {"decision": row["decision_id"], "pair": row["pair"], "candle": row["candle"], "recorded": recorded, "same": None}
    limits = in_force(marks, row["decided"]).get("limits")
    if not row["facts"] or limits is None:
        return found | {"why": "written before the journal kept the facts" if not row["facts"] else "its run does not say which limits decided"}
    try:
        facts = json.loads(row["facts"])
        proposal = Proposal(
            row["pair"], datetime.fromisoformat(row["candle"]), row["action"], row["confidence"], row["reason"], json.loads(row["evidence"])
        )
        verdict = decide(
            proposal, facts["stake"], datetime.fromisoformat(facts["now"]), facts["open_pairs"],
            **{name: facts[name] for name in ASKED}, limits=read_back(limits),
        )  # fmt: skip
        if verdict.approved and facts.get("seats_were_taken"):
            # Written for a purchase the engine never asked about: every seat was taken when its hour began.
            verdict = Verdict(False, ("too many open trades",))
    except (ValueError, KeyError, TypeError) as error:
        # A record this program cannot read is not a record that agrees: it is said, and counted as different.
        return found | {"same": False, "again": {"approved": None, "reasons": [f"the record could not be read: {error!r}"]}}
    now = {"approved": verdict.approved, "reasons": list(verdict.reasons)}
    return found | {"again": now, "same": now == recorded, "facts": facts}


def in_force(marks: dict, decided: str | None) -> dict:
    """The code and the limits that decided at a moment: those of the last start up to it, else of the first."""
    starts = marks.get("starts") or []
    earlier = [start for start in starts if decided and datetime.fromisoformat(start["at"]) <= datetime.fromisoformat(decided)]
    return (earlier or starts or [{}])[-1 if earlier else 0]


def _told(marks: dict) -> dict:
    """The marks without the limits themselves, for a summary: the journal's version, each start and its code."""
    return {"journal": marks.get("journal"), "starts": [{"at": start["at"], "code": start.get("code")} for start in marks.get("starts") or []]} if marks else {}


def _marks(db: sqlite3.Connection, run: str) -> dict:
    if not _has(db, "runs", "marks"):
        return {}
    found = db.execute("SELECT marks FROM runs WHERE run=?", (run,)).fetchone()
    return json.loads(found[0]) if found and found[0] else {}


def run(name: str | None = None, path: Path | None = None) -> dict:
    """Every decision of one run decided again. Without a name: the run of the newest decision."""
    with closing(_open(path)) as db:
        if not _has(db, "decisions", "facts"):
            return {"run": name, "decisions": 0, "same": 0, "differ": [], "without_facts": 0, "marks": {}}
        if name is None:
            newest = db.execute("SELECT run FROM decisions ORDER BY id DESC LIMIT 1").fetchone()
            name = newest and newest[0]
        marks = _marks(db, name)
        found = [again(row, marks) for row in db.execute("SELECT * FROM decisions WHERE run=? ORDER BY id", (name,))]
    return {
        "run": name,
        "decisions": len(found),
        "same": sum(1 for one in found if one["same"]),
        "differ": [one for one in found if one["same"] is False],
        "without_facts": sum(1 for one in found if one["same"] is None),
        "marks": _told(marks),
    }


def story(decision: str, path: Path | None = None) -> dict | None:
    """Everything the records hold about one decision: what was proposed, what the gate knew, what became of it."""
    with closing(_open(path)) as db:
        if not _has(db, "decisions", "decision_id"):
            return None
        row = db.execute("SELECT * FROM decisions WHERE decision_id=?", (decision,)).fetchone()
        if row is None:
            return None
        left = [dict(one) for one in db.execute("SELECT * FROM exits WHERE decision_id=? ORDER BY id", (decision,))] if _has(db, "exits") else []
        others = (
            [dict(one) for one in db.execute("SELECT analyst, confidence, reason, why FROM candidates WHERE run=? AND pair=? AND candle=?", (row["run"], row["pair"], row["candle"]))]
            if _has(db, "candidates") else []
        )  # fmt: skip
        marks = _marks(db, row["run"])
        evidence = json.loads(row["evidence"])
        return {
            "decision": decision, "run": row["run"], "marks": _told(marks),
            "proposal": {"analyst": row["analyst"], "pair": row["pair"], "candle": row["candle"], "action": row["action"], "confidence": row["confidence"], "reason": row["reason"], "evidence": evidence},
            # A second opinion writes what it said among the numbers of the proposal, under names of its own.
            "advice": {name: value for name, value in evidence.items() if name.startswith("adviser")},
            "gate": again(row, marks),
            "decided": row["decided"],
            "trade": {"number": row["trade_id"], "state": row["state"]},
            "result": None if row["profit_usdt"] is None else {"reason": row["exit_reason"], "ratio": row["profit_ratio"], "usdt": row["profit_usdt"], "closed": row["closed"]},
            "exits": left,
            "outranked": others,
        }  # fmt: skip


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", help="the run to decide again. Without it: the run of the newest decision")
    parser.add_argument("--decision", help="tell the story of this one decision instead")
    wanted = parser.parse_args()
    if not journal.JOURNAL.exists():
        print("No decisions recorded yet.")
        return 1
    if wanted.decision:
        found = story(wanted.decision)
        if found is None:
            print(f"STOPPED: no decision is named {wanted.decision}")
            return 1
        print(json.dumps(found, indent=2, default=str))
        return 0 if found["gate"]["same"] is not False else 1
    found = run(wanted.run)
    if not found["decisions"]:
        print(
            f"No decisions of {found['run'] or 'any run'} to decide again. Decisions written before version"
            f" {journal.VERSION} of the journal hold no facts: measure a strategy again first."
        )
        return 1
    print(
        f"{found['run']}: {found['decisions']} decisions. Decided again from the record: {found['same']} came out the same,"
        f" {len(found['differ'])} differently, {found['without_facts']} hold no facts (written before version 2)."
    )
    for one in found["differ"][:10]:
        print(f"  DIFFERENT {one['decision']} {one['pair']} {one['candle']}: recorded {one['recorded']}, now {one['again']}")
    return 1 if found["differ"] else 0


if __name__ == "__main__":
    sys.exit(main())
