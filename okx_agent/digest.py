"""A small summary of the journal that travels in Git in its place: user_data/journal_digest.json.

The journal grows with every run, GitHub takes no file above 100 MB, and two computers' copies cannot be
merged. So the journal stays on its computer, and this file says to the other one what happened: the
newest run of each strategy, every decision of paper trading, and the newest incidents. A backtest's
result from the kept-aside period is never written into it.

`python -m okx_agent.digest` writes it. `python -m okx_agent.digest out` also backs the journal up and
takes it out of Git's index. The file itself is never deleted, and nothing is committed or pushed.
"""

import argparse
import json
import os
import sqlite3
import subprocess
import sys
from collections import Counter
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from pandas import Timestamp

from okx_agent import evaluate, journal, memory


NAME = "journal_digest.json"
REASONS, INCIDENTS = 5, 50
PAPER = (  # what is told of each decision of paper trading. `evidence` stays at home: it is large
    "id", "candle", "pair", "analyst", "action", "confidence", "reason", "approved", "risk_reasons",
    "exit_reason", "profit_ratio", "profit_usdt", "closed", "trade_id", "state",
)  # fmt: skip


def where() -> Path:
    """Beside the journal, worked out at each call: the tests move the journal."""
    return journal.JOURNAL.with_name(NAME)


def __getattr__(name: str) -> Path:
    if name == "DIGEST":
        return where()
    raise AttributeError(name)


def _read(path: Path) -> sqlite3.Connection:
    """Read-only, so that looking never changes the journal, not even to add a newer column."""
    db = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, isolation_level=None)
    db.row_factory = sqlite3.Row
    return db


def _rows(db: sqlite3.Connection, table: str, tail: str) -> list[dict]:
    """A table that an older journal does not have yet is empty. Any other trouble is raised, never read as empty."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
        return []
    return [dict(row) for row in db.execute(f"SELECT * FROM {table} {tail}")]


def _moment(value) -> Timestamp:
    moment = Timestamp(value)
    return moment.tz_localize("UTC") if moment.tzinfo is None else moment


def _kept(row: dict, line: Timestamp | None) -> bool:
    """The result rests on kept-aside prices: decided at or after the line, or held until it was reached."""
    if line is None:
        return False
    try:
        return any(_moment(row[key]) >= line for key in ("candle", "closed") if row.get(key))
    except (ValueError, TypeError):
        return True  # a time that cannot be read proves nothing, so the result is not told


def _summary(run: str, about: dict, decisions: list[dict], line: Timestamp | None) -> dict:
    kind = run.split(" ")[0]
    closed = [row for row in decisions if row.get("profit_usdt") is not None]
    shown = [row["profit_usdt"] for row in closed if kind == journal.LIVE or not _kept(row, line)]
    refusals = Counter(
        reason for row in decisions if not row["approved"] for reason in (row["risk_reasons"] or "").split("; ") if reason
    )
    approved = sum(bool(row["approved"]) for row in decisions)
    return {
        "run": run,
        "kind": kind,
        "first": about.get("first"),
        "last": about.get("last"),
        "proposals": len(decisions),
        "approved": approved,
        "refused": len(decisions) - approved,
        "unfilled": sum(row.get("state") == "unfilled" for row in decisions),
        "closed": len(closed),
        "profit": round(sum(shown), 8) if shown else None,
        "hidden": len(closed) - len(shown),
        "refusals": dict(refusals.most_common(REASONS)),
    }


def _strategy(about: dict, decisions: list[dict]) -> str | None:
    """A run from before the strategy was written down is named by its analyst, as the page does."""
    return about.get("strategy") or (decisions[0]["analyst"] if decisions else None)


def _newest(runs: list[dict], made: dict[str, list[dict]]) -> dict[str, tuple[str, dict]]:
    """For each strategy the run that was started last. A run without a line of its own counts as older than any with one."""
    listed = {about["run"] for about in runs}
    orphans = [{"run": run} for run in made if run not in listed]
    found: dict[str, tuple[str, dict]] = {}
    for about in [*orphans, *runs]:  # oldest first, so a later one takes the place
        who = _strategy(about, made.get(about["run"], []))
        if who:
            found[who] = (about["run"], about)
    return found


def _paper(runs: list[dict], made: dict[str, list[dict]]) -> list[dict]:
    lines = {about["run"]: about for about in runs}
    found = []
    for run in sorted(made):
        if run.split(" ")[0] != journal.LIVE:
            continue
        decisions, about = made[run], lines.get(run, {})
        found.append(
            {
                "run": run,
                "strategy": _strategy(about, decisions),
                "first": about.get("first") or min(row["candle"] for row in decisions),
                "decisions": [{key: row.get(key) for key in PAPER} | {"approved": bool(row["approved"])} for row in decisions],
            }
        )
    return found


def build(path: Path | None = None, line: Timestamp | None = None) -> dict:
    """The digest of a journal, as it is now. `line` is the midnight from which a backtest's results are not told."""
    path = path or journal.JOURNAL
    if line is None:
        try:
            line = evaluate.kept_from()
            if line is None:  # no line is written on this computer: the one the stored candles give
                line = evaluate.periods(evaluate.local_candles(None))[1]
        except (ValueError, OSError, KeyError):
            line = Timestamp(0, tz="UTC")  # a line that cannot be read hides every backtest's result, it opens none
    line = None if line is None else _moment(line)
    runs, decisions, incidents, size = [], [], [], 0
    if path.exists():
        size = path.stat().st_size
        with closing(_read(path)) as db:
            db.execute("BEGIN")  # one state of the journal, also while paper trading writes to it
            runs = _rows(db, "runs", "ORDER BY rowid")
            decisions = _rows(db, "decisions", "ORDER BY id")
            incidents = _rows(db, "incidents", f"ORDER BY id DESC LIMIT {INCIDENTS}")
    made: dict[str, list[dict]] = {}
    for row in decisions:
        made.setdefault(row["run"], []).append(row)
    return {
        "made": datetime.now(UTC).isoformat(timespec="seconds"),
        "line": line and line.isoformat(),
        "journal_bytes": size,
        "strategies": {who: _summary(run, about, made.get(run, []), line) for who, (run, about) in sorted(_newest(runs, made).items())},
        "paper": _paper(runs, made),
        "incidents": [{key: row.get(key) for key in ("time", "source", "what")} for row in incidents],
    }


def write(path: Path | None = None) -> dict:
    """Writes the digest beside the journal, whole or not at all.

    A computer without a journal keeps the digest it was sent: an empty one would take the other computer's place.
    """
    path = path or journal.JOURNAL
    target = path.with_name(NAME)
    if not path.exists() and (sent := _load(target)):
        return sent
    found = build(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(f"{NAME}.part")
    part.write_text(json.dumps(found, indent=1, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    os.replace(part, target)
    return found


def _load(target: Path) -> dict | None:
    try:
        found = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return found if isinstance(found, dict) else None


def load() -> dict | None:
    """The digest on disk. None when there is none, or it cannot be read."""
    return _load(where())


def _count(db: sqlite3.Connection) -> int:
    return len(_rows(db, "decisions", ""))


def backup(path: Path | None = None) -> Path | None:
    """A full copy of the journal in its `backups` folder, checked before it gets its name. RuntimeError: not whole."""
    path = path or journal.JOURNAL
    if not path.exists():
        return None
    folder = path.parent / memory.BACKUPS
    folder.mkdir(parents=True, exist_ok=True)
    stamp = f"decisions {datetime.now(UTC):%Y-%m-%d %H%M%S}"
    copy, number = folder / f"{stamp}.sqlite", 1
    while copy.exists():  # two copies within one second: the first one stays
        number += 1
        copy = folder / f"{stamp} {number}.sqlite"
    part = copy.with_name(f"{copy.name}.part")
    part.unlink(missing_ok=True)
    try:
        with closing(_read(path)) as db, closing(sqlite3.connect(part)) as kept:
            db.execute("BEGIN")  # holds writers off, so that the count and the copy are of the same moment
            decisions = _count(db)
            db.backup(kept)
            kept.row_factory = sqlite3.Row
            sound = [row[0] for row in kept.execute("PRAGMA integrity_check")]
            copied = _count(kept)
        if sound != ["ok"] or copied != decisions:
            raise RuntimeError(f"the copy of the journal is not whole: {copied} of {decisions} decisions, check: {sound[0]}")
    except sqlite3.Error as error:
        part.unlink(missing_ok=True)
        raise RuntimeError(f"the journal could not be copied whole: {error}") from error
    except RuntimeError:
        part.unlink(missing_ok=True)
        raise
    os.replace(part, copy)
    return copy


def _untrack(root: Path, file: str, run) -> tuple[bool, str]:
    """Takes a file out of Git's index and leaves it on disk. Says whether it did, and what there is to say."""

    def git(*words: str):
        return run(
            ["git", "-C", str(root), *words], capture_output=True, text=True, encoding="utf-8", errors="replace",
            stdin=subprocess.DEVNULL, timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )  # fmt: skip

    try:
        if git("rev-parse", "--is-inside-work-tree").returncode:
            return False, "This folder is not a Git repository, so there is nothing to take out."
        if git("ls-files", "--error-unmatch", "--", file).returncode:
            return False, f"{file} is not tracked by Git, so there is nothing to take out."
        done = git("rm", "--cached", "--quiet", "--", file)
    except (OSError, subprocess.SubprocessError) as error:
        return False, f"Git could not be run, so the journal is still where it was in Git: {error}"
    if done.returncode:
        return False, f"Git did not take {file} out of its index: {done.stderr.strip()}"
    return True, (
        f"{file} is out of Git's index and still on this disk. Now commit this change together with .gitignore and"
        f" user_data/{NAME}. Before the other computer pulls that commit, copy its {file} aside: the pull removes it there."
    )


def out(root: Path | None = None, run=subprocess.run) -> dict:
    """Backs the journal up, writes the digest and, only after a whole backup, takes the journal out of Git's index."""
    root = root or journal.JOURNAL.parent.parent
    path = root / "user_data" / journal.JOURNAL.name
    copy = backup(path)  # raises before anything else is touched
    found = write(path)
    decisions, untracked = 0, False
    if copy is None:
        note = f"There is no journal at {path}, so nothing was backed up and Git was left as it is."
    else:
        with closing(_read(copy)) as db:
            decisions = _count(db)
        untracked, said = _untrack(root, f"user_data/{path.name}", run)
        note = f"Backed up {decisions} decisions to {copy}. The digest holds {len(found['strategies'])} strategies. {said}"
    return {
        "backup": copy and str(copy),
        "digest": str(path.with_name(NAME)),
        "decisions": decisions,
        "untracked": untracked,
        "note": note,
    }


def main() -> int:
    """Writes the digest of the journal. `out` also backs the journal up and takes it out of Git."""
    parser = argparse.ArgumentParser(description=main.__doc__)
    parser.add_argument("command", nargs="?", choices=["out"])
    wanted = parser.parse_args()
    try:
        if wanted.command == "out":
            print(out()["note"])
        else:
            write()
            target = where()
            size = f"{target.stat().st_size / 1e3:.1f} kB" if target.exists() else "not written"
            print(f"{target}: {size}")
    except (RuntimeError, OSError, sqlite3.Error) as error:
        print(f"Stopped, and the journal was not touched: {error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
