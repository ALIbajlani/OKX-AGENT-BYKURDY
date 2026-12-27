"""A page on this computer that explains what the agent did. It reads files and changes nothing."""

import json
import sqlite3
import sys
import threading
import urllib.request
import webbrowser
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pandas import DataFrame, Timestamp
from starlette.middleware.trustedhost import TrustedHostMiddleware

from okx_agent import intelligence, journal, memory, replay, risk, safety
from okx_agent.backtest import COST
from okx_agent.market_data import HOUR, OKX_DATA, LocalOkxCandles
from okx_agent.risk import Limits, load_limits


PAGE = Path(__file__).parent.parent / "dashboard"
HOST, PORT = "127.0.0.1", 8090
OKX_TIME = "https://www.okx.com/api/v5/public/time"
TARGETS, HOURS = (0.05, 0.10, 0.15), (24, 72, 168)
ROUND_TRIP = 2 * float(COST)

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
# Without this, a website could point its own name at 127.0.0.1 and read the page.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=[HOST, "localhost"])


@app.middleware("http")
async def protect(request, call_next):
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:;"
        " frame-ancestors 'none'"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store"
    return response


def _limits() -> tuple[Limits, list[str]]:
    """The limits in force. A local file that tries to loosen them is reported, not obeyed."""
    try:
        return load_limits(), []
    except ValueError as refused:
        return Limits(), [str(refused)]


def _ms(moment: str | Timestamp | datetime) -> int:
    return int(Timestamp(moment).timestamp() * 1000)


def _rows(query: str, *values) -> list[sqlite3.Row]:
    if not journal.JOURNAL.exists():
        return []
    db = sqlite3.connect(f"{journal.JOURNAL.resolve().as_uri()}?mode=ro", uri=True)
    try:
        db.row_factory = sqlite3.Row
        return db.execute(query, values).fetchall()
    finally:
        db.close()


@lru_cache(maxsize=8)
def _read_candles(pair: str, folder: Path, changed: float) -> DataFrame:
    return LocalOkxCandles(folder).candles(pair, "1h")


def _candles(pair: str) -> DataFrame | None:
    file = OKX_DATA / f"{pair.replace('/', '_')}-1h.feather"
    return _read_candles(pair, OKX_DATA, file.stat().st_mtime) if file.exists() else None


def _market(pairs: list[str]) -> dict | None:
    """The market at the newest candle every pair has, and how far behind the clock that is."""
    frames = [_candles(pair) for pair in pairs]
    if any(frame is None for frame in frames):
        return None
    newest = min(frame["date"].iloc[-1] for frame in frames) + HOUR
    behind = int((Timestamp.now("UTC") - newest) / HOUR)
    return intelligence.snapshot(newest, OKX_DATA, pairs) | {"behind_hours": behind}


def _decision(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "pair": row["pair"],
        "analyst": row["analyst"],
        # The decision is made when the candle closes, one hour after its opening time.
        "time": _ms(row["candle"]) + 3_600_000,
        "confidence": row["confidence"],
        "passed": row["reason"].split("; "),
        "evidence": json.loads(row["evidence"]),
        "approved": bool(row["approved"]),
        "refusals": row["risk_reasons"].split("; ") if row["risk_reasons"] else [],
        "exit": row["exit_reason"],
        "ratio": row["profit_ratio"],
        "profit": row["profit_usdt"],
        "closed": _ms(row["closed"]) if row["closed"] else None,
    }


def _next_look(experiments: list[dict]) -> dict | None:
    """What the next idea judged on the newest kept-aside period would be held to."""
    kept = experiments[-1]["test"] if experiments else {}
    if "first" not in kept:
        return None
    number = memory.looks(kept["first"], kept["last"], among=experiments) + 1
    return {"number": number, "chance": memory.chance(number)}


@app.get("/api/state")
def state(kind: str = "backtest") -> dict:
    experiments = [memory.as_dict(row) for row in _rows("SELECT * FROM experiments ORDER BY id")]
    newest = {
        name: _rows("SELECT run FROM decisions WHERE run LIKE ? ORDER BY id DESC LIMIT 1", like)
        for name, like in (("backtest", "backtest %"), ("dry_run", "dry_run"))
    }
    if kind not in newest:
        raise HTTPException(404, "unknown kind")
    limits, refused = _limits()
    incidents = _rows("SELECT time, source, what FROM incidents ORDER BY id DESC LIMIT 3")
    answer = {
        "available": {name: bool(found) for name, found in newest.items()},
        "kind": kind,
        "market": _market(limits.pairs),
        "limits": {
            "pairs": limits.pairs,
            "min_confidence": limits.min_confidence,
            "max_stake": limits.max_stake,
            "max_open_trades": limits.max_open_trades,
            "max_exposure": limits.max_exposure,
            "stop_loss": limits.stop_loss,
            "max_daily_loss": limits.max_daily_loss,
            "max_drawdown": limits.max_drawdown,
            "cooldown_hours": limits.cooldown.total_seconds() / 3600,
            "least_reach": limits.min_reach * limits.round_trip_cost,
            "min_stake": limits.min_stake,
            "max_linked_exposure": limits.max_linked_exposure,
        },
        "cost": ROUND_TRIP,
        "unsafe": safety.violations(safety.effective_config()) + refused,
        "halted": risk.stopped(),
        "incidents": {
            "count": _rows("SELECT count(*) FROM incidents")[0][0] if incidents else 0,
            "recent": [dict(row) for row in incidents],
        },
        "experiments": experiments,
        "look": _next_look(experiments),
        "replay": {"targets": TARGETS, "hours": HOURS},
        "decisions": [],
        "prices": {},
    }
    if not newest[kind]:
        return answer
    run = newest[kind][0]["run"]
    rows = _rows("SELECT * FROM decisions WHERE run=? ORDER BY candle, id", run)
    period = _rows("SELECT first, last FROM runs WHERE run=?", run)
    first = Timestamp(period[0]["first"] if period else rows[0]["candle"])
    last = Timestamp(period[0]["last"]) if period and period[0]["last"] else None
    answer |= {
        "run": run,
        "analyst": rows[-1]["analyst"],
        "start": _ms(first),
        "decisions": [_decision(row) for row in rows],
    }
    for pair in limits.pairs:
        candles = _candles(pair)
        if candles is None:
            continue
        inside = candles[candles["date"] >= first]
        if last is not None:
            inside = inside[inside["date"] <= last]
        if inside.empty:
            continue
        shown = inside.iloc[::4]
        if shown.index[-1] != inside.index[-1]:
            shown = inside.iloc[[*range(0, len(inside), 4), -1]]
        answer["prices"][pair] = {
            # Starts at the opening price, the first one the run could have bought at.
            "time": [_ms(inside["date"].iloc[0]), *(_ms(x) + 3_600_000 for x in shown["date"])],
            "close": [inside["open"].iloc[0], *shown["close"]],
            "hours": len(inside),
        }
    ends = [p["time"][-1] for p in answer["prices"].values()]
    ends += [x for d in answer["decisions"] for x in (d["time"], d["closed"]) if x]
    answer["end"] = max(ends)
    return answer


@app.get("/api/replay")
def replay_decision(id: int, target: float = 0.05, hours: int = 72) -> dict:
    if target not in TARGETS or hours not in HOURS:
        raise HTTPException(422, "choose one of the offered values")
    found = _rows("SELECT * FROM decisions WHERE id=?", id)
    if not found:
        raise HTTPException(404, "no such decision")
    decision = found[0]
    candles = _candles(decision["pair"])
    if candles is None:
        raise HTTPException(409, "no_candles")
    place = {date: i for i, date in enumerate(candles["date"])}
    at = place.get(Timestamp(decision["candle"]))
    if at is None:
        raise HTTPException(409, "no_candles")
    limits, _ = _limits()
    plan = replay.Plan(limits.stop_loss, target, hours, ROUND_TRIP)
    try:
        simulated = replay.simulate(candles.iloc[: at + 1], plan)
    except ValueError:
        raise HTTPException(409, "too_early") from None
    earlier = _rows(
        "SELECT candle FROM decisions WHERE run=? AND pair=? AND approved=1 AND candle<?",
        decision["run"], decision["pair"], decision["candle"],
    )  # fmt: skip
    entries = [place[t] for t in (Timestamp(r["candle"]) for r in earlier) if t in place]
    # Only outcomes already known when this decision was made may count as its history.
    return {
        "simulated": simulated,
        "history": replay.happened(candles.iloc[: at + 1], entries, plan),
        "actual": replay.happened(candles, [at], plan),
        "stake": limits.max_stake,
    }


@app.get("/api/okx")
def okx() -> dict:
    """One public, keyless question to OKX, asked only when the person presses the key."""
    try:
        with urllib.request.urlopen(OKX_TIME, timeout=10) as answer:
            return {"reachable": json.load(answer).get("code") == "0"}
    except (OSError, ValueError):
        return {"reachable": False}


app.mount("/", StaticFiles(directory=PAGE, html=True))


def main() -> int:
    if journal.JOURNAL.exists():
        journal.connect(journal.JOURNAL).close()  # adds columns that an older version lacks
    address = f"http://{HOST}:{PORT}"
    print(f"Open {address}   Press Ctrl+C to stop.")
    if "--no-browser" not in sys.argv:
        threading.Timer(1.5, webbrowser.open, [address]).start()
    uvicorn.run(app, host=HOST, port=PORT, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
