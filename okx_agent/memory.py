"""What was tried, on which prices, and how it went. Kept in the same file as the decisions."""

import json
import sqlite3
from datetime import UTC, datetime

from okx_agent import journal


def _open() -> sqlite3.Connection:
    db = journal.connect(journal.JOURNAL)
    db.row_factory = sqlite3.Row
    return db


def record(
    strategy: str, version: str, data: str, change: str, train: dict, test: dict, verdict: str,
    parent: int | None = None,
) -> dict:  # fmt: skip
    db = _open()
    try:
        # Measuring the same code again is not another look at the test period; a changed idea is.
        uses = db.execute(
            "SELECT count(DISTINCT version) FROM experiments WHERE json_extract(test, '$.first')=?"
            " AND json_extract(test, '$.last')=? AND version<>?",
            (test["first"], test["last"], version),
        ).fetchone()[0]
        made = db.execute(
            "INSERT INTO experiments (created, strategy, version, data, parent, change, train, test,"
            " test_uses, verdict) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                datetime.now(UTC).isoformat(timespec="seconds"), strategy, version, data, parent, change,
                json.dumps(train), json.dumps(test), uses, verdict,
            ),
        )  # fmt: skip
        return experiments(db)[made.lastrowid]
    finally:
        db.close()


def experiments(db: sqlite3.Connection | None = None) -> dict[int, dict]:
    """Every experiment by its number, oldest first."""
    own = db is None
    db = db or _open()
    try:
        rows = db.execute("SELECT * FROM experiments ORDER BY id").fetchall()
    finally:
        if own:
            db.close()
    return {row["id"]: as_dict(row) for row in rows}


def as_dict(row: sqlite3.Row) -> dict:
    return dict(row) | {"train": json.loads(row["train"]), "test": json.loads(row["test"])}
