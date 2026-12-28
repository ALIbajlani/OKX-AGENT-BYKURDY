"""What was tried, on which prices, and how it went. Kept in a small file of its own: user_data/experiments.sqlite."""

import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from okx_agent import journal


ALLOWED = 0.05  # how often all the looks at one kept-aside period, taken together, may mistake luck for skill
BACKUPS = "backups"  # beside the experiments: a copy of them from before every look at a kept-aside period


def chance(look: int) -> float:
    """The room left for luck at one look at a kept-aside period.

    The first look gets half of what is allowed, the second a sixth, the third a twelfth. However
    many ideas are judged on the same prices, the shares never add up to more than what is allowed.
    """
    return ALLOWED / (look * (look + 1))


def _open() -> sqlite3.Connection:
    db = journal.registry()
    db.row_factory = sqlite3.Row
    return db


def backup(why: str) -> Path | None:
    """A copy of the experiments as they are now, before something is written that cannot be taken back."""
    if not journal.EXPERIMENTS.exists():
        return None
    folder = journal.EXPERIMENTS.parent / BACKUPS
    folder.mkdir(parents=True, exist_ok=True)
    copy = folder / f"experiments {datetime.now(UTC):%Y-%m-%d %H%M%S} {why}.sqlite"
    with closing(_open()) as db, closing(sqlite3.connect(copy)) as kept:
        db.backup(kept)
    return copy


def record(
    strategy: str, version: str, data: str, change: str, train: dict, kept: dict, verdict: str,
    parent: int | None = None,
) -> dict:  # fmt: skip
    """Remembers an idea that was studied. `kept` only names the period kept aside: it is still closed."""
    db = _open()
    try:
        made = db.execute(
            "INSERT INTO experiments (created, strategy, version, data, parent, change, train, test,"
            " test_uses, verdict) VALUES (?,?,?,?,?,?,?,?,0,?)",
            (
                datetime.now(UTC).isoformat(timespec="seconds"), strategy, version, data, parent, change,
                json.dumps(train), json.dumps({"first": kept["first"], "last": kept["last"]}), verdict,
            ),
        )  # fmt: skip
        return experiments(db)[made.lastrowid]
    finally:
        db.close()


def opening(number: int) -> dict:
    """Writes down that the kept-aside period is being opened for an experiment, before any of it is read.

    A look that is cut short after this (the window closed, the power went) is still a look: the
    experiment cannot be opened again, and it counts for every idea judged after it.
    """
    backup(f"before judging {number}")
    db = _open()
    try:
        done = db.execute(
            "UPDATE experiments SET test=json_set(test, '$.opened', ?) WHERE id=?"
            " AND json_extract(test, '$.trades') IS NULL AND json_extract(test, '$.opened') IS NULL",
            (datetime.now(UTC).isoformat(timespec="seconds"), number),
        )
        if not done.rowcount:
            raise ValueError(f"experiment {number} has already been judged, and its result stands")
        return experiments(db)[number]
    finally:
        db.close()


def judge(number: int, test: dict, verdict: str) -> dict:
    """Writes down what the kept-aside period said about an experiment. It can be written once."""
    if not opened(experiments().get(number) or {"test": {"opened": ""}}):
        backup(f"before judging {number}")
    db = _open()
    try:
        uses = looks(test["first"], test["last"], experiments(db)[number]["version"], experiments(db).values())
        done = db.execute(
            "UPDATE experiments SET test=?, test_uses=?, verdict=? WHERE id=? AND json_extract(test, '$.trades') IS NULL",
            (json.dumps(test), uses, verdict, number),
        )
        if not done.rowcount:
            raise ValueError(f"experiment {number} has already been judged, and its result stands")
        return experiments(db)[number]
    finally:
        db.close()


def judged(found: dict) -> bool:
    return "trades" in found["test"]


def opened(found: dict) -> bool:
    """The kept-aside period was opened for it, whether or not the result was written down."""
    return "trades" in found["test"] or "opened" in found["test"]


def looks(first: str, last: str, version: str = "", among=None) -> int:
    """How many other versions were already judged on a kept-aside period, or on a part of it.

    Measuring the same code again is not another look; a changed idea is. A look that was begun and
    never finished counts as well: what it showed was seen.
    """
    return len(
        {
            found["version"]
            for found in (experiments().values() if among is None else among)
            if opened(found) and found["version"] != version
            and found["test"]["first"] <= last and found["test"]["last"] >= first
        }
    )  # fmt: skip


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
