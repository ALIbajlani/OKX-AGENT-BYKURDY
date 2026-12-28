"""A page on this computer that explains what the agent did and sets the strategies side by side.

It reads the project's files. Three keys on it do something, and only for this computer's own page:
measuring a strategy on the studied period, and starting or stopping paper trading with pretend money.
It never opens the kept-aside period, never touches a limit, and holds no key of OKX.
"""

import json
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.request  # noqa: F401  (the tests reach the network through this name)
import webbrowser
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pandas import DataFrame, Timestamp
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

from okx_agent import compare, evaluate, intelligence, journal, market_data, memory, paper, replay, risk, safety
from okx_agent.backtest import COST
from okx_agent.market_data import HOUR, OKX_DATA, LocalOkxCandles
from okx_agent.risk import Limits, load_limits


PAGE = Path(__file__).parent.parent / "dashboard"
ROOT = PAGE.parent
HOST, PORT = "127.0.0.1", 8090
FREQUI_PORT = 8080  # where scripts/ui.ps1 opens FreqUI
OWN = {f"http://{HOST}:{PORT}", f"http://localhost:{PORT}"}
TARGETS, HOURS = (0.05, 0.10, 0.15), (24, 72, 168)
ROUND_TRIP = 2 * float(COST)
SHOWN = 12  # runs offered in the list of decisions
launch = subprocess.Popen  # what starts a measurement. A test puts its own in place

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
# Without this, a website could point its own name at 127.0.0.1 and read the page.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=[HOST, "localhost"])


def foreign(request) -> str | None:
    """Why a request that does something is not this page's own. A page of another website cannot pass.

    A browser names the page a request comes from, and lets another website send JSON only after a
    question this server never answers. A program on this computer sends neither name and is let through:
    it can start the scripts itself.
    """
    origin, site = request.headers.get("origin"), request.headers.get("sec-fetch-site")
    if origin is not None and origin not in OWN:
        return "this request comes from another website"
    if site not in (None, "same-origin"):
        return "this request comes from another website"
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        return "only JSON is accepted"
    return None


@app.middleware("http")
async def protect(request, call_next):
    refused = foreign(request) if request.method not in ("GET", "HEAD") else None
    response = JSONResponse({"detail": refused}, 403) if refused else await call_next(request)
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
    except sqlite3.OperationalError:  # a journal from before a table or a column was added
        return []
    finally:
        db.close()


def _files() -> tuple:
    """Changes when anything a measurement rests on changes: a candle file, a rate, the line, the limits."""
    watched = [*sorted(OKX_DATA.rglob("*.feather")), evaluate.KEPT, risk.LOCAL] if OKX_DATA.exists() else []
    return tuple((str(path), path.stat().st_mtime_ns) for path in watched if path.exists())


_ground: dict = {}


def ground() -> dict:
    """What the candles cover, where the two periods lie and the mark of the prices. Worked out once per change."""
    seen = (OKX_DATA, _files())
    if _ground.get("seen") == seen:
        return _ground["found"]
    limits, _ = _limits()
    found: dict = {"coins": {}, "periods": None, "prices": None, "why": None}
    market, frames = LocalOkxCandles(OKX_DATA), {}
    for pair in limits.pairs:
        try:
            frame = frames[pair] = market.candles(pair, "1h")
        except FileNotFoundError:
            found["coins"][pair] = None
            continue
        holes = market_data.gaps(frame)
        found["coins"][pair] = {
            "first": _ms(frame["date"].iloc[0]), "last": _ms(frame["date"].iloc[-1]) + 3_600_000,
            "hours": len(frame), "gaps": len(holes),
        }  # fmt: skip
    if len(frames) == len(limits.pairs):
        try:
            first, cut, last = evaluate.periods(frames)
            found["periods"] = {"first": _ms(first), "cut": _ms(cut), "last": _ms(last) + 3_600_000}
            found["prices"] = compare.prices_now(OKX_DATA)
        except ValueError as error:
            found["why"] = str(error)
    else:
        found["why"] = "candles are missing for " + ", ".join(pair for pair, has in found["coins"].items() if not has)
    _ground.update(seen=seen, found=found)
    return found


class Measuring:
    """One measurement at a time, in a program of its own, so the page goes on answering meanwhile."""

    def __init__(self) -> None:
        self.lock, self.state, self.process = threading.Lock(), None, None

    def start(self, names: list[str]) -> dict:
        with self.lock:
            if self.state and self.state["ended"] is None:
                raise HTTPException(409, "a measurement is already running")
            command = [sys.executable, "-m", "okx_agent.compare", *(part for name in names for part in ("--strategy", name))]
            self.state = {
                "strategies": names, "current": names[0], "stage": "starting", "done": [],
                "started": int(time.time() * 1000), "ended": None, "ok": None, "said": [],
            }  # fmt: skip
            try:
                self.process = launch(
                    command, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )  # fmt: skip
            except OSError as error:
                self.state |= {"ended": int(time.time() * 1000), "ok": False, "said": [str(error)]}
                return dict(self.state)
            threading.Thread(target=self._follow, args=(self.process, self.state), daemon=True).start()
            return dict(self.state)

    def _follow(self, process, state: dict) -> None:
        """Reads what the measurement says. Only the run it was started for is ever written to."""
        try:
            for line in process.stdout:
                kind, _, rest = line.strip().partition(" ")
                if kind == "STAGE":
                    state["current"], _, state["stage"] = rest.partition(" ")
                elif kind in ("DONE", "FAILED"):
                    name, _, text = rest.partition(": ")
                    state["done"].append({"strategy": name, "ok": kind == "DONE", "text": text[:400]})
                elif kind in ("STOPPED:", "Traceback") or "Error" in kind:
                    state["said"] = [*state["said"], line.strip()[:400]][-6:]
            code = process.wait()
        except Exception as error:  # the pipe broke: say so instead of waiting for ever
            code, state["said"] = 1, [*state["said"], repr(error)[:400]][-6:]
        failed = [found for found in state["done"] if not found["ok"]]
        missing = len(state["done"]) < len(state["strategies"])
        state |= {"ended": int(time.time() * 1000), "ok": code == 0 and not failed and not missing}

    def status(self) -> dict | None:
        return dict(self.state) if self.state else None


measuring = Measuring()


def _runs() -> list[dict]:
    """The runs whose decisions can be shown: paper trading, then the newest of each strategy and kind."""
    rows = _rows("SELECT run, strategy, first, last FROM runs ORDER BY rowid DESC LIMIT 600")
    seen, found = set(), []
    for row in rows:
        kind = row["run"].split(" ")[0]
        who = row["strategy"]
        if who is None:
            named = _rows("SELECT analyst FROM decisions WHERE run=? LIMIT 1", row["run"])
            who = named[0]["analyst"] if named else None
        key = row["run"] if kind == journal.LIVE else (kind, who)
        if key in seen or len(found) >= SHOWN:
            continue
        seen.add(key)
        found.append({"run": row["run"], "kind": kind, "strategy": row["strategy"], "who": who, "first": _ms(row["first"])})
    return sorted(found, key=lambda run: run["kind"] != journal.LIVE)


_pushed: dict = {}


def _pushed_at() -> int | None:
    """When the newest commit of this project was made, where the project is a Git repository of its own."""
    if not (ROOT / ".git").exists():
        return None
    if time.time() - _pushed.get("asked", 0) > 60:
        _pushed["asked"] = time.time()
        try:
            said = subprocess.run(
                ["git", "-C", str(ROOT), "log", "-1", "--format=%ct"], capture_output=True, text=True, timeout=10,
                stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )  # fmt: skip
            _pushed["time"] = int(said.stdout.strip()) * 1000 if said.returncode == 0 and said.stdout.strip().isdigit() else None
        except (OSError, subprocess.SubprocessError):
            _pushed["time"] = None
    return _pushed.get("time")


def _changed(path: Path) -> int | None:
    return int(path.stat().st_mtime * 1000) if path.exists() else None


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


def frequi_runs() -> bool:
    """Whether something answers where FreqUI opens. The page may not ask by itself: it may only speak to this server."""
    try:
        with socket.create_connection((HOST, FREQUI_PORT), timeout=0.3):
            return True
    except OSError:
        return False


@app.get("/api/live")
def live() -> dict:
    """What changes while somebody watches: the measurement under way, paper trading, and whether FreqUI is open."""
    return {"job": measuring.status(), "paper": paper.status(), "frequi": frequi_runs()}


class Wanted(BaseModel):
    strategy: str = ""
    action: str = ""


@app.post("/api/test")
def test(wanted: Wanted) -> dict:
    """Measures one strategy, or all of them with "*", on the studied period. The kept-aside period stays closed."""
    known = compare.names()
    names = known if wanted.strategy == "*" else [wanted.strategy]
    if not names or any(name not in known for name in names):
        raise HTTPException(404, "no such strategy")
    return measuring.start(names)


@app.post("/api/paper")
def paper_trading(wanted: Wanted) -> dict:
    """Starts or stops paper trading on this computer. A refusal comes back with its reason."""
    if wanted.action == "stop":
        return paper.stop() | {"refused": None}
    if wanted.action != "start":
        raise HTTPException(422, "start or stop")
    if wanted.strategy not in compare.names():
        raise HTTPException(404, "no such strategy")
    try:
        return paper.start(wanted.strategy) | {"refused": None}
    except paper.Refused as refused:
        return paper.status() | {"refused": str(refused)}


@app.get("/api/state")
def state(kind: str = "backtest", run: str | None = None) -> dict:
    experiments = list(memory.experiments().values())
    newest = {
        name: _rows("SELECT run FROM decisions WHERE run LIKE ? ORDER BY id DESC LIMIT 1", like)
        for name, like in (("backtest", "backtest %"), ("dry_run", f"{journal.LIVE}%"))
    }
    if kind not in newest:
        raise HTTPException(404, "unknown kind")
    runs = _runs()
    if run is not None and run not in [found["run"] for found in runs]:
        raise HTTPException(404, "unknown run")
    lies = ground()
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
        "strategies": compare.table(lies["prices"]),
        "ground": lies,
        "runs": runs,
        "paper": paper.status(),
        "job": measuring.status(),
        "kept": {"experiments": len(experiments), "backups": len(list((journal.EXPERIMENTS.parent / memory.BACKUPS).glob("*.sqlite")))},
        "updated": {
            "decisions": _changed(journal.JOURNAL), "experiments": _changed(journal.EXPERIMENTS),
            "trials": _changed(compare.TRIALS), "pushed": _pushed_at(),
        },
    }  # fmt: skip
    if run is None and not newest[kind]:
        return answer
    run = run or newest[kind][0]["run"]
    rows = _rows("SELECT * FROM decisions WHERE run=? ORDER BY candle, id", run)
    period = _rows("SELECT first, last FROM runs WHERE run=?", run)
    if not rows:  # a run that has proposed nothing yet, as paper trading in its first hours
        return answer | {"run": run}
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


@app.post("/api/okx")
def okx() -> dict:
    """One public, keyless question to OKX, asked only when the person presses the key."""
    return {"reachable": paper.reachable()}


app.mount("/", StaticFiles(directory=PAGE, html=True))


def main() -> int:
    if journal.JOURNAL.exists():
        journal.connect(journal.JOURNAL).close()  # adds columns that an older version lacks
    journal.registry().close()  # takes the experiments over from the older, shared file, once
    address = f"http://{HOST}:{PORT}"
    print(f"Open {address}   Press Ctrl+C to stop.")
    if "--no-browser" not in sys.argv:
        threading.Timer(1.5, webbrowser.open, [address]).start()
    uvicorn.run(app, host=HOST, port=PORT, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
