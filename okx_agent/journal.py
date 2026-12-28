"""The record of every purchase that reached the risk gate, and how it ended."""

import argparse
import json
import sqlite3
import sys
from collections import Counter
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from okx_agent.analyst import Proposal
from okx_agent.risk import Verdict


JOURNAL = Path(__file__).parent.parent / "user_data" / "decisions.sqlite"
# The experiments have a small file of their own. Their verdicts can never be measured again, so they do
# not share a file with the decisions of every backtest, which grows with each run and may be cleared.
EXPERIMENTS = JOURNAL.with_name("experiments.sqlite")
label: str | None = None  # names the runs of an experiment, so they are told apart from plain backtests
LIVE = "dry_run"  # a paper-trading run is called "dry_run <Strategy>", one for each strategy
CLEARED = ("backtest", "trial", "versus")  # the kinds of run that `prune` may take away. Experiments and paper trading stay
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
    closed TEXT,                 -- when the simulated trade closed
    trade_id INTEGER,            -- Freqtrade's number of the trade this purchase became, once its order was filled
    state TEXT                   -- 'unfilled': approved, and no order of it was ever filled. Empty otherwise
);
CREATE TABLE IF NOT EXISTS runs (
    run TEXT PRIMARY KEY,
    first TEXT NOT NULL,         -- when the run could first trade
    last TEXT,                   -- the last candle, empty while the run is live
    strategy TEXT                -- the strategy that ran, empty for a run from before this was written down
);
-- Every new decision first looks for the one before it in its run, and the page reads one run at a time.
CREATE INDEX IF NOT EXISTS decisions_of_a_run ON decisions (run, pair, candle);
CREATE TABLE IF NOT EXISTS incidents (
    id INTEGER PRIMARY KEY,
    time TEXT NOT NULL,
    source TEXT NOT NULL,        -- the safeguard that had to act
    what TEXT NOT NULL
);
"""
REGISTRY = """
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
CREATE TABLE IF NOT EXISTS moved (   -- one line once the experiments of the older, shared file were taken over
    time TEXT NOT NULL,
    source TEXT NOT NULL,
    experiments INTEGER NOT NULL
);
"""
COLUMNS = ("id", "created", "strategy", "version", "parent", "change", "train", "test", "test_uses", "verdict", "data")


PATIENCE = 30.0  # seconds a writer waits for another one before it gives up
# Paper trading asks its gate every few seconds, and while it waits here nothing else of its loop runs, the
# check of the stop loss included. So it waits this long only, and a journal that stays busy refuses the purchase.
LIVE_PATIENCE = 5.0


def connect(path: Path, patience: float = PATIENCE) -> sqlite3.Connection:
    # Paper trading, the dashboard and a backtest write here together: a writer waits for the other, it does not give up.
    db = sqlite3.connect(path, isolation_level=None, check_same_thread=False, timeout=patience)
    db.executescript(SCHEMA)
    added = (("decisions", "closed", "TEXT"), ("runs", "strategy", "TEXT"), ("decisions", "trade_id", "INTEGER"), ("decisions", "state", "TEXT"))
    for table, column, kind in added:  # added after the first version
        if column not in [found[1] for found in db.execute(f"PRAGMA table_info({table})")]:
            db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
    return db


def registry(path: Path | None = None, old: Path | None = None) -> sqlite3.Connection:
    """The experiments, in their own file. The first time, those of the older shared file are taken over.

    The older file keeps its table: nothing is deleted from it, it is only no longer read. Experiments
    written into the new file before that (on a computer that got the new file first) are numbered
    after the older ones, so every number that was ever written down goes on meaning the same experiment.
    """
    db = sqlite3.connect(path or EXPERIMENTS, isolation_level=None, check_same_thread=False)
    db.executescript(REGISTRY)
    old = old or JOURNAL
    if old.exists() and not db.execute("SELECT 1 FROM moved").fetchone():
        try:
            _take_over(db, old)
        except BaseException:
            db.close()
            raise
    return db


def _take_over(db: sqlite3.Connection, old: Path) -> None:
    with closing(sqlite3.connect(f"{old.resolve().as_uri()}?mode=ro", uri=True)) as source:
        has = [found[1] for found in source.execute("PRAGMA table_info(experiments)")]
        if not has:
            return  # a journal that never held experiments: nothing to take, and nothing to remember
        kept = [column for column in COLUMNS if column in has]
        rows = source.execute(f"SELECT {', '.join(kept)} FROM experiments ORDER BY id").fetchall()
    db.execute("BEGIN IMMEDIATE")
    try:
        if db.execute("SELECT 1 FROM moved").fetchone():  # another program took them over meanwhile
            db.execute("ROLLBACK")
            return
        own = [found[0] for found in db.execute("SELECT id FROM experiments ORDER BY id DESC")]
        shift = max((row[0] for row in rows), default=0) if own else 0
        if shift:
            for number in own:  # highest first, so no number is ever taken twice
                db.execute("UPDATE experiments SET id=? WHERE id=?", (number + shift, number))
            db.execute(
                f"UPDATE experiments SET parent=parent+? WHERE id>? AND parent IN ({','.join('?' * len(own))})",
                (shift, shift, *own),
            )
        db.executemany(
            f"INSERT INTO experiments ({', '.join(kept)}) VALUES ({','.join('?' * len(kept))})", rows
        )
        db.execute(
            "INSERT INTO moved VALUES (?,?,?)",
            (datetime.now(UTC).isoformat(timespec="seconds"), old.name, len(rows)),
        )
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise


def incident(source: str, what: str, patience: float = PATIENCE) -> None:
    """Something tried to get past a limit, or a safeguard failed and refused."""
    db = connect(JOURNAL, patience)
    try:
        db.execute(
            "INSERT INTO incidents (time, source, what) VALUES (?,?,?)",
            (datetime.now(UTC).isoformat(timespec="seconds"), source, what[:500]),
        )
    finally:
        db.close()


class Journal:
    def __init__(
        self, run: str, analyst: str, path: Path | None = None, strategy: str | None = None, patience: float = PATIENCE
    ) -> None:  # fmt: skip
        self.run, self.analyst, self.strategy = run, analyst, strategy
        self.db = connect(path or JOURNAL, patience)

    def period(self, first: datetime, last: datetime | None = None) -> None:
        """The first answer stays, so restarting a live run does not move its start."""
        self.db.execute(
            "INSERT OR IGNORE INTO runs (run, first, last, strategy) VALUES (?,?,?,?)",
            (self.run, first.isoformat(), last and last.isoformat(), self.strategy),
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

    def opened(self, pair: str, candle: datetime, trade_id: int) -> bool:
        """Ties the approved decision of this candle to the trade its order became. False: no such decision waits."""
        done = self.db.execute(
            "UPDATE decisions SET trade_id=?, state=NULL WHERE id="
            "(SELECT max(id) FROM decisions WHERE run=? AND pair=? AND candle=? AND approved=1 AND trade_id IS NULL)",
            (trade_id, self.run, pair, candle.isoformat()),
        )
        return bool(done.rowcount)

    def unfilled(self, pair: str | None = None, candle: datetime | None = None, before: datetime | None = None) -> int:
        """Marks approved purchases that never became a trade: the one of a candle, or all up to a candle.

        Such a decision stays in the journal as approved, because the gate did approve it. It never
        receives a result, so no later trade of the same pair can be written onto it.
        """
        where, values = "", []
        for column, sign, value in (("pair", "=", pair), ("candle", "=", candle), ("candle", "<=", before)):
            if value is not None:
                where += f" AND {column}{sign}?"
                values.append(value if isinstance(value, str) else value.isoformat())
        done = self.db.execute(
            "UPDATE decisions SET state='unfilled' WHERE run=? AND approved=1 AND trade_id IS NULL AND state IS NULL"
            f" AND profit_usdt IS NULL{where}",
            (self.run, *values),
        )
        return done.rowcount

    def close(
        self, pair: str, exit_reason: str, ratio: float, usdt: float, closed: datetime, trade_id: int | None = None
    ) -> bool:
        """Attach the result to the decision that became this trade, by the trade's number.

        A trade whose number no decision carries (it was opened before numbers were kept) falls back to
        the newest approved decision of the pair that still waits for a trade and for a result. One that
        was marked as never filled is not among them. False: nothing was found, and nothing was written.
        """
        result = (exit_reason, ratio, usdt, closed.isoformat())
        if trade_id is not None:
            done = self.db.execute(
                "UPDATE decisions SET exit_reason=?, profit_ratio=?, profit_usdt=?, closed=? WHERE id="
                "(SELECT max(id) FROM decisions WHERE run=? AND pair=? AND trade_id=? AND profit_usdt IS NULL)",
                (*result, self.run, pair, trade_id),
            )
            if done.rowcount:
                return True
            carried = self.db.execute(
                "SELECT 1 FROM decisions WHERE run=? AND pair=? AND trade_id=? LIMIT 1", (self.run, pair, trade_id)
            ).fetchone()
            if carried:
                return False  # this trade's result is written already: a second close must not land on another decision
        done = self.db.execute(
            "UPDATE decisions SET exit_reason=?, profit_ratio=?, profit_usdt=?, closed=?, trade_id=coalesce(?, trade_id)"
            " WHERE id=(SELECT max(id) FROM decisions WHERE run=? AND pair=? AND approved=1 AND trade_id IS NULL"
            " AND state IS NULL AND profit_usdt IS NULL)",
            (*result, trade_id, self.run, pair),
        )
        return bool(done.rowcount)


def prune(keep: int = 1, really: bool = False, path: Path | None = None) -> dict:
    """Takes the decisions of older plain backtests and dashboard trials out of the journal.

    The runs of experiments and of paper trading always stay, and so do the newest `keep` runs of each
    strategy. Without `really` nothing is deleted: the answer only says what would go.
    """
    path = path or JOURNAL
    found = {"runs": 0, "decisions": 0, "kept_runs": 0, "before": 0, "after": 0, "done": False}
    if not path.exists():
        return found
    found["before"] = found["after"] = path.stat().st_size
    with closing(connect(path)) as db:
        runs = db.execute(
            "SELECT d.run, coalesce(r.strategy, min(d.analyst)), max(d.id), count(*) FROM decisions d"
            " LEFT JOIN runs r ON r.run = d.run GROUP BY d.run ORDER BY max(d.id) DESC"
        ).fetchall()
        seen: Counter = Counter()
        going = []
        for run, who, _, decisions in runs:
            kind = run.split(" ")[0]
            if kind not in CLEARED:
                continue
            seen[kind, who] += 1
            if seen[kind, who] > max(keep, 0):
                going.append((run, decisions))
        found |= {"runs": len(going), "decisions": sum(count for _, count in going), "kept_runs": len(runs) - len(going)}
        if not really or not going:
            return found
        db.execute("BEGIN IMMEDIATE")
        try:
            for run, _ in going:
                db.execute("DELETE FROM decisions WHERE run=?", (run,))
                db.execute("DELETE FROM runs WHERE run=?", (run,))
            db.execute("COMMIT")
        except BaseException:
            db.execute("ROLLBACK")
            raise
        db.execute("VACUUM")  # gives the space back, or the file stays as large as it was
    return found | {"after": path.stat().st_size, "done": True}


def main() -> int:
    """Without words: a summary of the newest run. `prune` clears the decisions of older backtests."""
    parser = argparse.ArgumentParser(description=main.__doc__)
    parser.add_argument("command", nargs="?", choices=["prune"])
    parser.add_argument("--keep", type=int, default=1, help="how many of the newest runs of each strategy stay")
    parser.add_argument("--yes", action="store_true", help="really delete. Without it, only say what would go")
    wanted = parser.parse_args()
    if wanted.command == "prune":
        found = prune(wanted.keep, wanted.yes)
        size = f"{found['before'] / 1e6:.1f} MB"
        if found["done"]:
            print(
                f"Deleted {found['decisions']} decisions of {found['runs']} older backtests and trials."
                f" {found['kept_runs']} runs stay. The journal went from {size} to {found['after'] / 1e6:.1f} MB."
            )
        elif found["runs"]:
            print(
                f"{found['decisions']} decisions of {found['runs']} older backtests and trials would be deleted,"
                f" and {found['kept_runs']} runs would stay: every experiment, all paper trading, and the newest"
                f" {wanted.keep} of each strategy. The journal has {size}.\nNothing was deleted. To do it:"
                "  scripts\\prune.ps1 --yes"
            )
        else:
            print(f"Nothing to clear: the journal ({size}) holds no older backtest or trial.")
        return 0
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
