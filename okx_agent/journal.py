"""The record of every purchase that reached the risk gate, and how it ended."""

import json
import sqlite3
import sys
from collections import Counter
from pathlib import Path

from okx_agent.analyst import Proposal
from okx_agent.risk import Verdict


JOURNAL = Path(__file__).parent.parent / "user_data" / "decisions.sqlite"
SCHEMA = """
CREATE TABLE IF NOT EXISTS decisions (
    id INTEGER PRIMARY KEY,
    run TEXT NOT NULL,           -- 'backtest <time>' or 'dry_run'
    analyst TEXT NOT NULL,
    candle TEXT NOT NULL,        -- the last candle that was analysed
    pair TEXT NOT NULL,
    action TEXT NOT NULL,
    confidence REAL NOT NULL,
    reason TEXT NOT NULL,        -- why the analyst proposed it
    evidence TEXT NOT NULL,      -- the numbers it looked at
    approved INTEGER NOT NULL,
    risk_reasons TEXT NOT NULL,  -- why the risk layer refused, if it did
    exit_reason TEXT,            -- the simulated result, filled in when the trade closes
    profit_ratio REAL,
    profit_usdt REAL
)
"""


class Journal:
    def __init__(self, run: str, analyst: str, path: Path | None = None) -> None:
        self.run, self.analyst = run, analyst
        self.db = sqlite3.connect(path or JOURNAL, isolation_level=None, check_same_thread=False)
        self.db.execute(SCHEMA)

    def record(self, p: Proposal, verdict: Verdict) -> None:
        """Repeated identical answers are skipped: live trading asks every few seconds."""
        answer = (int(verdict.approved), "; ".join(verdict.reasons))
        last = self.db.execute(
            "SELECT approved, risk_reasons FROM decisions WHERE run=? AND pair=? AND candle=?"
            " ORDER BY id DESC LIMIT 1",
            (self.run, p.pair, p.candle.isoformat()),
        ).fetchone()
        if last == answer:
            return
        self.db.execute(
            "INSERT INTO decisions (run, analyst, candle, pair, action, confidence, reason,"
            " evidence, approved, risk_reasons) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                self.run, self.analyst, p.candle.isoformat(), p.pair, p.action, p.confidence,
                p.reason, json.dumps(p.evidence), *answer,
            ),
        )  # fmt: skip

    def close(self, pair: str, exit_reason: str, ratio: float, usdt: float) -> None:
        """Attach the result to the newest approved decision for this pair."""
        self.db.execute(
            "UPDATE decisions SET exit_reason=?, profit_ratio=?, profit_usdt=? WHERE id="
            "(SELECT max(id) FROM decisions WHERE run=? AND pair=? AND approved=1)",
            (exit_reason, ratio, usdt, self.run, pair),
        )


def main() -> int:
    """Print a summary of the newest run and its latest decisions."""
    if not JOURNAL.exists():
        print("No decisions recorded yet.")
        return 1
    db = sqlite3.connect(JOURNAL)
    db.row_factory = sqlite3.Row
    run = db.execute("SELECT run FROM decisions ORDER BY id DESC LIMIT 1").fetchone()
    if not run:
        print("No decisions recorded yet.")
        return 1
    rows = db.execute("SELECT * FROM decisions WHERE run=? ORDER BY id", (run["run"],)).fetchall()
    done = [r for r in rows if r["profit_usdt"] is not None]
    print(f"{run['run']}: {len(rows)} proposals, {sum(r['approved'] for r in rows)} approved")
    print(f"Closed trades: {len(done)}, total {sum(r['profit_usdt'] for r in done):+.2f} USDT")
    refusals = Counter(x for r in rows if not r["approved"] for x in r["risk_reasons"].split("; "))
    for reason, count in refusals.most_common():
        print(f"  refused {count} times: {reason}")
    for r in rows[-5:]:
        result = "refused: " + r["risk_reasons"] if not r["approved"] else "still open"
        if r["profit_usdt"] is not None:
            result = f"{r['profit_usdt']:+.2f} USDT ({r['exit_reason']})"
        print(f"{r['candle'][:16]} {r['pair']} {r['confidence']:.0%} | {r['reason']} | {result}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
