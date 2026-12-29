"""What the page's "Insight" section shows: six readings of the records, and nothing that decides.

A. the decision: the newest hour's candidates, who was bought, who was refused and why, who stepped aside.
B. the analysts: what each one's closed trades came to, by the state of the market, and what its confidence was worth.
C. the risk: what was held and what room was left when the gate was last asked, and which limits refused.
D. the adviser: which answers decisions hung on, and what its objections were worth.
E. the data: gaps, and how old the newest hour of each source is.
F. the system: whether paper trading runs, the kill switch, the files, the last decision, what the safeguards wrote.

Everything is read from the journal and the stored files, read-only. A backtest's results after the line of
the kept-aside period are not shown and not counted: they are only said to be hidden.
"""

import json
import sqlite3
import time
from collections import Counter
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

from pandas import Timestamp

from okx_agent import advised, adviser, basis, calibration, flow, funding, journal
from okx_agent.risk import Limits


HISTORY = 12  # answers of the adviser shown, the newest first
AGAIN = 300  # seconds before a file that keeps changing is checked whole once more
HOUR = timedelta(hours=1)


def _ms(moment) -> int | None:
    if moment is None or moment != moment:
        return None
    moment = Timestamp(moment)
    return int((moment.tz_localize("UTC") if moment.tzinfo is None else moment).timestamp() * 1000)


def _facts(row: dict) -> dict:
    found = row.get("facts")
    if isinstance(found, dict):  # read once already, by `of`
        return found
    try:
        found = json.loads(found or "{}")
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


def _hidden(row: dict, line: Timestamp | None) -> bool:
    """Whether a decision rests on kept-aside prices: made at or after the line, or held until it was reached."""
    if line is None:
        return False
    try:
        moments = [Timestamp(row[key]) for key in ("candle", "closed") if row.get(key)]
        return any((moment.tz_localize("UTC") if moment.tzinfo is None else moment) >= line for moment in moments)
    except (ValueError, TypeError):
        return True


def _read(path: Path, query: str, *values) -> list[dict]:
    if not path.exists():
        return []
    try:
        with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute(query, values)]
    except sqlite3.OperationalError as error:
        # A file from before a table or a column was added holds nothing of that kind.
        # Any other failure is not "nothing": it is raised, and the page says the records were not read.
        if str(error).startswith("no such"):
            return []
        raise


def decision(rows: list[dict], stepped: list[dict]) -> dict:
    """The newest hour anything was proposed for: every candidate of it, in the order of what became of it."""
    if not rows and not stepped:
        return {"time": None, "candidates": [], "proposed": 0, "approved": 0, "refused": 0, "stepped_aside": 0}
    newest = max(row["candle"] for row in [*rows, *stepped])
    candidates = []
    for row in rows:
        if row["candle"] == newest:
            facts = _facts(row)
            candidates.append({
                "pair": row["pair"], "analyst": row["analyst"], "confidence": row["confidence"], "approved": bool(row["approved"]),
                "refusals": row["risk_reasons"].split("; ") if row["risk_reasons"] else [], "stake": facts.get("stake"),
                "reach": facts.get("reach"), "condition": facts.get("condition"), "stepped": None, "before": None,
            })  # fmt: skip
    for row in stepped:
        if row["candle"] == newest:
            candidates.append({
                "pair": row["pair"], "analyst": row["analyst"], "confidence": row["confidence"], "approved": False, "refusals": [],
                "stake": None, "reach": None, "condition": None, "stepped": row["why"], "before": row["chosen"],
            })  # fmt: skip
    # Bought first, then by how sure the analyst was: the order the page reads them in.
    candidates.sort(key=lambda one: (not one["approved"], one["stepped"] is not None, -(one["confidence"] or 0), one["pair"]))
    return {
        "time": _ms(newest) + 3_600_000, "candidates": candidates, "proposed": len(rows) + len(stepped),
        "approved": sum(bool(row["approved"]) for row in rows), "refused": sum(not row["approved"] for row in rows),
        "stepped_aside": len(stepped),
    }  # fmt: skip


def analysts(rows: list[dict], line: Timestamp | None) -> list[dict]:
    """What each analyst's closed trades came to. Trades that rest on kept-aside prices are counted as hidden only."""
    found = []
    for name in sorted({row["analyst"] for row in rows}):
        mine = [row for row in rows if row["analyst"] == name and row["approved"] and row["profit_usdt"] is not None]
        shown = sorted((row for row in mine if not _hidden(row, line)), key=lambda row: row["closed"] or row["candle"])
        profits = [row["profit_usdt"] for row in shown]
        gains, losses = sum(p for p in profits if p > 0), -sum(p for p in profits if p < 0)
        total = best = drop = 0.0
        for profit in profits:
            total += profit
            best = max(best, total)
            drop = max(drop, best - total)
        by_state: dict[str, dict] = {}
        for row in shown:
            state = by_state.setdefault(_facts(row).get("condition") or "not recorded", {"trades": 0, "won": 0, "profit": 0.0})
            state["trades"] += 1
            state["won"] += row["profit_usdt"] > 0
            state["profit"] += row["profit_usdt"]
        read = calibration.measure([
            {"confidence": row["confidence"], "won": int(row["profit_usdt"] > 0), "candle": row["candle"],
             "closed": row["closed"] or row["candle"], "pair": row["pair"], "condition": _facts(row).get("condition", "not recorded")}
            for row in shown
        ])  # fmt: skip
        found.append({
            "analyst": name, "trades": len(profits), "won": sum(p > 0 for p in profits), "hidden": len(mine) - len(shown),
            "profit": total, "expectancy": total / len(profits) if profits else None,
            "profit_factor": gains / losses if losses else None, "gains": gains, "losses": losses, "drawdown": drop,
            "by_state": [{"state": state} | numbers for state, numbers in sorted(by_state.items())],
            "confidence": {key: read.get(key) for key in (
                "stated", "won", "kinds", "can_be_calibrated", "enough", "calibration_error", "scored", "brier",
                "brier_of_share_so_far", "brier_walk_forward",
            )},
        })  # fmt: skip
    return found


def risk(rows: list[dict], limits: Limits, line: Timestamp | None) -> dict:
    """What the gate was asked with the last time, and what each limit refused over the whole run."""
    refusals = Counter(reason for row in rows if row["risk_reasons"] for reason in row["risk_reasons"].split("; "))
    asked = next((row for row in reversed(rows) if _facts(row).get("now")), None)
    found: dict = {
        "refusals": [{"reason": reason, "times": times} for reason, times in refusals.most_common()],
        "at": None, "open": [], "max_exposure": limits.max_exposure, "max_open_trades": limits.max_open_trades,
        "max_linked_exposure": limits.max_linked_exposure, "max_daily_loss": limits.max_daily_loss, "max_drawdown": limits.max_drawdown,
    }  # fmt: skip
    # Still open: bought, not closed, and not a purchase that never filled. Past the line nothing is shown.
    found["open"] = [
        {"pair": row["pair"], "since": _ms(row["candle"]) + 3_600_000, "stake": _facts(row).get("stake")}
        for row in rows if row["approved"] and row["closed"] is None and row.get("state") != "unfilled" and not _hidden(row, line)
    ]  # fmt: skip
    if asked is not None:
        facts = _facts(asked)
        # A figure the run did not write stays unknown: it is never shown as nothing held and all room free.
        exposure, held = facts.get("exposure"), facts.get("open_pairs")
        exposure = float(exposure) if isinstance(exposure, (int, float)) else None
        held = list(held) if isinstance(held, list) else None
        found |= {
            "at": _ms(facts["now"]), "pair": asked["pair"], "exposure": exposure,
            "room": None if exposure is None else max(0.0, limits.max_exposure - exposure), "held": held,
            "seats_free": None if held is None else max(0, limits.max_open_trades - len(held)), "linked_exposure": facts.get("linked_exposure"),
            "day_loss": facts.get("day_loss"), "drawdown": facts.get("drawdown"), "halted": bool(facts.get("halted")),
        }  # fmt: skip
    return found


def advice(rows: list[dict], strategy: str | None, run: str | None = None, whole: bool = True) -> dict:
    """The answers of the adviser this run's decisions hung on, the newest first, and what its objections were worth.

    `whole`: nothing of the run rests on kept-aside prices. Where something does, its worth is not measured.
    """
    linked = [(row, _facts(row).get("advice")) for row in rows]
    linked = [(row, given) for row, given in linked if isinstance(given, dict)]
    history = []
    for row, given in reversed(linked[-HISTORY:]):
        said = next((part for part in reversed(row["reason"].split("; ")) if part.startswith(("adviser objects: ", "adviser says: "))), "")
        history.append({
            "time": _ms(row["candle"]) + 3_600_000, "pair": row["pair"], "heard": given.get("heard"), "objects": given.get("objects"),
            "answered": given.get("answered"), "model": given.get("model"), "approved": bool(row["approved"]),
            "words": said.split(": ", 1)[-1],
        })  # fmt: skip
    try:
        kept = _read(adviser.ANSWERS, "SELECT count(*) AS n FROM answers")
    except sqlite3.Error:
        kept = None  # the file could not be read: how many it keeps is not known
    found = {
        "asked": len(linked), "heard": sum(given.get("heard") is True for _, given in linked),
        "objected": sum(given.get("objects") is True for _, given in linked), "history": history,
        "kept": None if kept is None else kept[0]["n"] if kept else 0,
        "worth": None, "why": None,
    }  # fmt: skip
    if not linked:
        found["why"] = "no decision of this run names an answer of the adviser"
    elif not strategy:
        found["why"] = "this run does not name its strategy, so it cannot be set beside the baseline"
    elif not whole:
        found["why"] = "this run reaches the kept-aside period, and nothing is measured on that"
    else:
        try:
            worth = advised.of(strategy)
            if worth["runs"]["with"] == run:
                found["worth"] = worth
            else:
                found["why"] = "the measure is of another run of this strategy, not of this one"
        except (ValueError, sqlite3.Error) as error:
            found["why"] = str(error)
    return found


def _newest_flow(pair: str):
    hours = flow.load(pair, flow.FLOW)  # named here, so the folder is the one in force now
    return hours["date"].max() + HOUR if len(hours) else None


def quality(coins: dict, now: datetime) -> dict:
    """For every coin: its candles' gaps and newest hour, and the newest hour of funding, basis and order flow."""

    def age(newest) -> dict:
        at = _ms(newest)
        return {"last": at, "behind_hours": None if at is None else max(0.0, (now.timestamp() * 1000 - at) / 3_600_000)}

    found = {}
    for pair, has in coins.items():
        feeds = {}
        for name, newest in (
            ("funding", lambda pair=pair: funding.stored(pair).index.max()),
            ("basis", lambda pair=pair: basis.stored(pair).index.max() + HOUR),
            ("flow", lambda pair=pair: _newest_flow(pair)),
        ):
            try:
                feeds[name] = age(newest())
            except Exception as error:  # a source that is not there, or cannot be read, is a source without a newest hour
                feeds[name] = {"last": None, "behind_hours": None, "why": type(error).__name__}
        found[pair] = {
            "candles": None if not has else {"hours": has["hours"], "gaps": has["gaps"], **age(Timestamp(has["last"], unit="ms", tz="UTC"))},
            **feeds,
        }  # fmt: skip
    return found


_checked: dict = {}


def _sound(path: Path) -> dict:
    """Whether SQLite finds a file whole. Asked again only when the file has changed."""
    if not path.exists():
        return {"file": path.name, "exists": False, "ok": None, "bytes": 0, "said": None}
    seen = (path.stat().st_mtime_ns, path.stat().st_size)
    kept = _checked.get(path)
    # A journal that is being written changes every hour of a backtest: it is not read whole on every look.
    if kept is None or (kept["seen"] != seen and time.monotonic() - kept["at"] >= AGAIN):
        try:
            with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as db:
                said = db.execute("PRAGMA quick_check").fetchone()[0]
        except sqlite3.OperationalError as error:
            # Busy or locked: nothing was learned about the file, so nothing is kept and no fault is claimed.
            return {"file": path.name, "exists": True, "ok": None, "bytes": seen[1], "said": str(error)}
        except sqlite3.DatabaseError as error:
            said = str(error)
        _checked[path] = {"seen": seen, "said": said, "at": time.monotonic()}
    said = _checked[path]["said"]
    return {"file": path.name, "exists": True, "ok": said == "ok", "bytes": seen[1], "said": said}


def health(now: datetime) -> dict:
    """The files, the newest decision of any run and of paper trading, and what the safeguards wrote."""
    files = [_sound(path) for path in (journal.JOURNAL, journal.EXPERIMENTS, adviser.ANSWERS)]
    try:
        newest = _read(journal.JOURNAL, "SELECT run, pair, candle, decided, approved FROM decisions ORDER BY id DESC LIMIT 1")
        paper = _read(
            journal.JOURNAL, "SELECT run, pair, candle, decided, approved FROM decisions WHERE run LIKE ? ORDER BY id DESC LIMIT 1", f"{journal.LIVE}%"
        )
        incidents = _read(journal.JOURNAL, "SELECT source, time FROM incidents")
    except sqlite3.Error as error:
        # Not read is not the same as empty: no decision and no count is claimed.
        return {"files": files, "unread": str(error), "last_decision": None, "last_paper": None, "incidents": None}
    day = (now - timedelta(days=1)).isoformat()

    def last(found: list[dict]) -> dict | None:
        if not found:
            return None
        one = found[0]
        return {"run": one["run"], "pair": one["pair"], "approved": bool(one["approved"]), "time": _ms(one["decided"] or one["candle"])}

    return {
        "files": files, "unread": None,
        # Hours where the analyst waits are not written, so this is the last proposal, not the last hour the bot was alive.
        "last_decision": last(newest), "last_paper": last(paper),
        "incidents": {
            "all": len(incidents), "day": sum(one["time"] >= day for one in incidents),
            "by_source": [{"source": source, "times": times} for source, times in Counter(one["source"] for one in incidents).most_common(6)],
        },
    }  # fmt: skip


def of(run: str | None, line: Timestamp | None, limits: Limits, coins: dict, now: datetime | None = None) -> dict:
    """The six readings for one run. Without a run: only what does not belong to one (the data and the system)."""
    now = now or datetime.now(UTC)
    rows, stepped, named, unread = [], [], [], None
    try:
        if run:
            rows = _read(
                journal.JOURNAL,
                "SELECT analyst, candle, pair, confidence, reason, approved, risk_reasons, profit_usdt, closed, state, facts"
                " FROM decisions WHERE run=? AND action='buy' ORDER BY candle, id",
                run,
            )
            stepped = _read(journal.JOURNAL, "SELECT analyst, candle, pair, confidence, chosen, why FROM candidates WHERE run=? ORDER BY candle, id", run)
            named = _read(journal.JOURNAL, "SELECT strategy FROM runs WHERE run=?", run)
    except sqlite3.Error as error:
        rows, stepped, named, unread = [], [], [], str(error)
    for row in rows:
        row["facts"] = _facts(row)
    strategy = named[0]["strategy"] if named else None
    # What was proposed at or after the line is not shown at all: not its candidates, not what was held then, not its answers.
    before = [row for row in rows if not _hidden({"candle": row["candle"]}, line)]
    aside = [row for row in stepped if not _hidden({"candle": row["candle"]}, line)]
    whole = not any(_hidden(row, line) for row in rows)
    return {
        "run": run, "strategy": strategy, "unread": unread,
        "decision": decision(before, aside), "analysts": analysts(rows, line), "risk": risk(before, limits, line),
        "adviser": advice(before, strategy, run, whole), "quality": quality(coins, now), "health": health(now),
    }  # fmt: skip
