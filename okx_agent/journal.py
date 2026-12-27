"""The record of every purchase that reached the risk gate, and how it ended."""

import json
import sqlite3
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from okx_agent.analyst import Proposal
from okx_agent.risk import Verdict


JOURNAL = Path(__file__).parent.parent / "user_data" / "decisions.sqlite"
label: str | None = None  # names the runs of an experiment, so they are told apart from plain backtests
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
    profit_usdt REAL,
    closed TEXT                  -- when the simulated trade closed
);
CREATE TABLE IF NOT EXISTS runs (
    run TEXT PRIMARY KEY,
    first TEXT NOT NULL,         -- when the run could first trade
    last TEXT                    -- the last candle, empty while the run is live
);
CREATE TABLE IF NOT EXISTS incidents (
    id INTEGER PRIMARY KEY,
    time TEXT NOT NULL,
    source TEXT NOT NULL,        -- the safeguard that had to act
    what TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS experiments (
    id INTEGER PRIMARY KEY,
    created TEXT NOT NULL,
    strategy TEXT NOT NULL,
    version TEXT NOT NULL,       -- fingerprint of the code that decided
    parent INTEGER,              -- the experiment this one changes, if any
    change TEXT NOT NULL,        -- what is different and why, in words
    train TEXT NOT NULL,         -- JSON: the period that could be studied, and the results on it
    test TEXT NOT NULL,          -- JSON: the period kept aside, and the results on it once it was opened
    test_uses INTEGER NOT NULL,  -- how many other versions had already been judged on that test period
    verdict TEXT NOT NULL,
    data TEXT                    -- fingerprint of the candles it was measured on
);
"""


def connect(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    db.executescript(SCHEMA)
    for table, column in (("decisions", "closed"), ("experiments", "data")):  # added after the first version
        if column not in [found[1] for found in db.execute(f"PRAGMA table_info({table})")]:
            db.execute(f"ALTER TABLE {table} ADD COLUMN {column} TEXT")
    return db


def incident(source: str, what: str) -> None:
    """Something tried to get past a limit, or a safeguard failed and refused."""
    db = connect(JOURNAL)
    try:
        db.execute(
            "INSERT INTO incidents (time, source, what) VALUES (?,?,?)",
            (datetime.now(UTC).isoformat(timespec="seconds"), source, what[:500]),
        )
    finally:
        db.close()


class Journal:
    def __init__(self, run: str, analyst: str, path: Path | None = None) -> None:
        self.run, self.analyst = run, analyst
        self.db = connect(path or JOURNAL)

    def period(self, first: datetime, last: datetime | None = None) -> None:
        """The first answer stays, so restarting a live run does not move its start."""
        self.db.execute(
            "INSERT OR IGNORE INTO runs VALUES (?,?,?)",
            (self.run, first.isoformat(), last and last.isoformat()),
        )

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

    def close(
        self, pair: str, exit_reason: str, ratio: float, usdt: float, closed: datetime
    ) -> None:
        """Attach the result to the newest approved decision for this pair."""
        self.db.execute(
            "UPDATE decisions SET exit_reason=?, profit_ratio=?, profit_usdt=?, closed=? WHERE id="
            "(SELECT max(id) FROM decisions WHERE run=? AND pair=? AND approved=1)",
            (exit_reason, ratio, usdt, closed.isoformat(), self.run, pair),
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
