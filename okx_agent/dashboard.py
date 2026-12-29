"""A page on this computer that explains what the agent did and sets the strategies side by side.

It reads the project's files. Its keys do something only for this computer's own page: measuring a strategy
on the studied period, starting or stopping paper trading with pretend money, fetching new candles, setting
paper trading beside a backtest of the same hours, and counting what the adviser would cost.
It never opens the kept-aside period: what a backtest earned after the line is not sent to the page.
It never touches a limit, and holds no key of OKX.
"""

import json
import os
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.request  # noqa: F401  (the tests reach the network through this name)
import webbrowser
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pandas import DataFrame, Timestamp
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

from okx_agent import adviser, backtest, compare, digest, evaluate, insight, intelligence, journal, market_data, memory, paper
from okx_agent import refresh, replay, risk, safety, versus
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
LATEST, PULSE, REASONS = 10, 48, 6  # on the first page: decisions listed, hours of the strip, reasons of refusal counted
DIFFERENCES = 400  # hours of a comparison sent to the page: those that differ first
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


def _job(kind: str, names: list[str], extra: list[str]) -> list[str]:
    """What one piece of work runs. Every word of it is the server's own, or a name the server knows."""
    if kind == "update":
        return [sys.executable, "-m", "okx_agent.refresh"]
    if kind == "versus":
        return [sys.executable, "-m", "okx_agent.versus", "--strategy", names[0]]
    if kind == "estimate":
        return [sys.executable, "-m", "okx_agent.adviser", "--estimate", names[0]]
    return [sys.executable, "-m", "okx_agent.compare", *(part for name in names for part in ("--strategy", name)), *extra]


class Measuring:
    """One piece of work at a time, in a program of its own, so the page goes on answering meanwhile.

    `kind` says which: a measurement, an update of the candles, a comparison with paper trading, or an estimate.
    """

    def __init__(self) -> None:
        self.lock, self.state, self.process = threading.Lock(), None, None

    def busy(self) -> bool:
        return bool(self.state and self.state["ended"] is None)

    def start(self, names: list[str], kind: str = "measure", extra: list[str] | None = None, about: dict | None = None) -> dict:
        with self.lock:
            if self.busy():
                raise HTTPException(409, "a measurement is already running")
            command = _job(kind, names, extra or [])
            self.state = {
                "strategies": names, "current": names[0] if names else "", "stage": "starting", "done": [],
                "started": int(time.time() * 1000), "ended": None, "ok": None, "said": [], "kind": kind,
            } | (about or {})  # fmt: skip
            try:
                self.process = launch(
                    command, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    # No job inherits a yes to the adviser's cost from the window: a measurement gets its own with --agree-questions.
                    env={name: value for name, value in os.environ.items() if name != adviser.BUDGET},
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
        missing = state["kind"] == "measure" and len(state["done"]) < len(state["strategies"])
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


def _line() -> Timestamp | None:
    """The midnight from which a backtest's results are not shown. A line that cannot be read hides them all."""
    try:
        cut = backtest.line()
    except ValueError:
        return Timestamp(0, tz="UTC")
    if cut is None and ground()["periods"]:
        cut = Timestamp(ground()["periods"]["cut"], unit="ms", tz="UTC")
    # Neither a written line nor one from the candles: nobody can say where it is, so every result stays hidden.
    return Timestamp(0, tz="UTC") if cut is None else cut


def _after(row: sqlite3.Row, line: Timestamp | None) -> bool:
    """Whether a decision rests on kept-aside prices: made at or after the line, or held until it was reached."""
    if line is None:
        return False
    try:
        moments = [Timestamp(row[key]) for key in ("candle", "closed") if row[key]]
        return any((moment.tz_localize("UTC") if moment.tzinfo is None else moment) >= line for moment in moments)
    except (ValueError, TypeError):
        return True  # a time that cannot be read proves nothing, so the result is not shown


def _evidence(text) -> dict:
    """One row that cannot be read must not take the whole page down."""
    try:
        found = json.loads(text)
    except (ValueError, TypeError):
        return {}
    return found if isinstance(found, dict) else {}


def _decision(row: sqlite3.Row, line: Timestamp | None = None) -> dict:
    """One decision for the page. `line` is given for a backtest: what it earned after the line stays here."""
    found = _shown(row)
    if _after(row, line):
        found |= {"exit": None, "ratio": None, "profit": None, "closed": None, "hidden": True}
    return found


def _shown(row: sqlite3.Row) -> dict:
    has = row.keys()
    return {
        "id": row["id"],
        "pair": row["pair"],
        "analyst": row["analyst"],
        # The decision is made when the candle closes, one hour after its opening time.
        "time": _ms(row["candle"]) + 3_600_000,
        "confidence": row["confidence"],
        "passed": row["reason"].split("; "),
        "evidence": _evidence(row["evidence"]),
        "approved": bool(row["approved"]),
        "refusals": row["risk_reasons"].split("; ") if row["risk_reasons"] else [],
        "exit": row["exit_reason"],
        "ratio": row["profit_ratio"],
        "profit": row["profit_usdt"],
        "closed": _ms(row["closed"]) if row["closed"] else None,
        "trade": row["trade_id"] if "trade_id" in has else None,  # the number Freqtrade gave the trade
        "state": row["state"] if "state" in has else None,  # "unfilled": approved, and never bought
        "hidden": False,
    }


def _first_page() -> dict | None:
    """What the first page says of one run: paper trading where it ran, else the baseline's newest test.

    Its newest decisions, why purchases were refused, and what each of the last hours brought. A backtest's
    results after the line are left out here as everywhere.
    """
    strategy = paper.status()["strategy"]
    wanted = [f"{journal.LIVE} {strategy}"] if isinstance(strategy, str) and strategy else []
    wanted += [row["run"] for row in _rows("SELECT run FROM decisions WHERE run LIKE ? ORDER BY id DESC LIMIT 1", f"{journal.LIVE} %")]
    known = {row["run"] for row in _rows("SELECT run FROM runs")}
    run = next((name for name in wanted if name in known or _rows("SELECT 1 FROM decisions WHERE run=? LIMIT 1", name)), None)
    if run is None:
        tests = [found for found in _runs() if found["kind"] != journal.LIVE]
        run = next((found["run"] for found in tests if found["who"] and found["strategy"] == compare.BASELINE), tests[0]["run"] if tests else None)
    if run is None:
        return None
    live = run.split(" ")[0] == journal.LIVE
    line = None if live else _line()
    rows = _rows("SELECT * FROM decisions WHERE run=? ORDER BY candle, id", run)
    made = [_decision(row, line) for row in rows]
    told = [one for one in made if not one["hidden"]]
    closed = [one for one in told if one["approved"] and one["profit"] is not None]
    reasons: dict[str, int] = {}
    for one in made:
        for reason in one["refusals"]:
            reasons[reason] = reasons.get(reason, 0) + 1
    # The strip ends now for paper trading, and at the last decision for a test.
    end = int(time.time() * 1000) if live or not made else made[-1]["time"]
    end -= end % 3_600_000
    hours = [{"time": end - (PULSE - 1 - place) * 3_600_000, "bought": 0, "refused": 0, "unfilled": 0} for place in range(PULSE)]
    for one in made:
        place = PULSE - 1 - (end - (one["time"] - one["time"] % 3_600_000)) // 3_600_000
        if 0 <= place < PULSE:
            hours[place]["unfilled" if one["state"] == "unfilled" else "bought" if one["approved"] else "refused"] += 1
    return {
        "run": run, "live": live, "strategy": strategy if wanted and run == wanted[0] else rows[-1]["analyst"] if rows else None,
        "who": next((found["strategy"] or found["who"] for found in _runs() if found["run"] == run), None),
        "first": made[0]["time"] if made else None,
        "counts": {
            "proposals": len(made), "bought": sum(one["approved"] for one in made), "refused": sum(not one["approved"] for one in made),
            "unfilled": sum(one["state"] == "unfilled" for one in made), "closed": len(closed),
            "open": sum(one["approved"] and one["profit"] is None and one["state"] != "unfilled" for one in told),
            "hidden": len(made) - len(told), "profit": round(sum(one["profit"] for one in closed), 2),
        },
        "latest": made[-LATEST:][::-1],
        "refusals": sorted(reasons.items(), key=lambda found: (-found[1], found[0]))[:REASONS],
        "hours": hours,
    }  # fmt: skip


def _advice() -> dict:
    """What the page needs to ask for the owner's yes: whether the adviser can be asked, and what a question costs."""
    now, waiting, prices = datetime.now(UTC), {}, {}
    for name, found in adviser._saved().items():
        try:
            age = (now - datetime.fromisoformat(found["made"])).total_seconds()
            waiting[name] = {key: found[key] for key in ("questions", "kept", "new", "cost", "model", "made", "token", "per_question")}
            waiting[name] |= {"age": int(age), "paid": min(found["new"], adviser.MOST)}
        except (KeyError, TypeError, ValueError):
            continue
    for name in compare.names():
        if "adviser" in gated_needs(name):
            model = getattr(sys.modules.get(name), "MODEL", None)
            try:
                prices[name] = {"model": model, "one": adviser.per_question(model) if model else None}
            except sqlite3.Error:
                prices[name] = {"model": model, "one": None}
    return {
        "installed": adviser.reachable(), "credential": adviser._credential(), "most": adviser.MOST,
        "valid": adviser.VALID, "estimates": waiting, "prices": prices,
    }  # fmt: skip


def gated_needs(name: str) -> set[str]:
    from okx_agent import gated  # here and not above: it loads the strategies

    try:
        return gated.needs(name)
    except Exception:
        return set()


def _versus(name: str, rows: bool = False) -> dict | None:
    """The saved comparison of one strategy's paper trading with a backtest of the same hours. No profit is in it."""
    try:
        found = versus.load(name)
    except Exception:
        return None
    if not found:
        return None
    if not rows:
        return {key: value for key, value in found.items() if key != "rows"}
    differing = [row for row in found.get("rows", []) if row.get("differs")]
    same = [row for row in found.get("rows", []) if not row.get("differs")]
    return found | {"rows": [*differing, *same][:DIFFERENCES], "all_rows": len(found.get("rows", []))}


def _digest() -> dict | None:
    """The small copy of a journal that lives on the other computer, shown only where no journal is."""
    if journal.JOURNAL.exists():
        return None
    try:
        return digest.load()
    except Exception:
        return None


def _write_digest() -> None:
    try:
        if journal.JOURNAL.exists():
            digest.write()
    except Exception:  # the digest is a convenience for the other computer: it never stops this one
        pass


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
    return {"job": measuring.status(), "paper": paper.status() | {"attention": paper.attention()}, "frequi": frequi_runs()}


class Wanted(BaseModel):
    strategy: str = ""
    action: str = ""
    token: str = ""  # the owner's yes to an estimate of the adviser's cost, for one measurement
    questions: int = 0  # new questions to the adviser the owner agreed to pay for in one run of paper trading


@app.post("/api/test")
def test(wanted: Wanted) -> dict:
    """Measures one strategy, or all of them with "*", on the studied period. The kept-aside period stays closed."""
    known = compare.names()
    names = known if wanted.strategy == "*" else [wanted.strategy]
    if not names or any(name not in known for name in names):
        raise HTTPException(404, "no such strategy")
    if measuring.busy():
        raise HTTPException(409, "a measurement is already running")
    extra, about, lies = [], {}, ground()["periods"]
    if lies:
        # Said with the work, so the page can show where the measurement ends: one hour before the line.
        about["period"] = {"first": lies["first"], "last": lies["cut"], "line": lies["cut"]}
    if wanted.token:
        found = adviser.agreed(names[0], wanted.token) if len(names) == 1 else None
        if not found:
            raise HTTPException(409, "this estimate is no longer valid: count the cost again")
        about["questions"] = min(found["new"], adviser.MOST)
        extra = ["--agree-questions", str(about["questions"])]
    return measuring.start(names, "measure", extra, about)


def _one(wanted: Wanted) -> str:
    if wanted.strategy not in compare.names():
        raise HTTPException(404, "no such strategy")
    return wanted.strategy


@app.post("/api/update")
def update() -> dict:
    """Fetches the new months and days of the six coins, imports them and checks them. Public files, no key."""
    return measuring.start([], "update")


@app.post("/api/versus")
def versus_run(wanted: Wanted) -> dict:
    """Sets a strategy's paper trading beside a backtest of the same hours: decision, price and cost, never profit."""
    return measuring.start([_one(wanted)], "versus")


@app.get("/api/versus")
def versus_read(strategy: str) -> dict:
    found = _versus(strategy, rows=True) if strategy in compare.names() else None
    if found is None:
        raise HTTPException(404, "no comparison was made for this strategy")
    return found


@app.post("/api/estimate")
def estimate(wanted: Wanted) -> dict:
    """Counts what measuring a strategy would ask the adviser, and what that would cost. Nothing is sent to it."""
    name = _one(wanted)
    if "adviser" not in gated_needs(name):
        raise HTTPException(422, "this strategy does not ask the adviser")
    return measuring.start([name], "estimate")


@app.post("/api/paper")
def paper_trading(wanted: Wanted) -> dict:
    """Starts or stops paper trading on this computer. A refusal comes back with its reason."""
    if wanted.action == "stop":
        try:
            found = paper.stop() | {"refused": None}
        except paper.Refused as refused:  # its process is still running: the page says so, and still shows it as running
            return paper.status() | {"refused": str(refused)}
        threading.Thread(target=_write_digest, daemon=True).start()
        return found
    if wanted.action == "seen":  # the owner has read that a run ended by itself. Nothing is started
        return paper.seen() | {"refused": None}
    if wanted.action != "start":
        raise HTTPException(422, "start or stop")
    if wanted.strategy not in compare.names():
        raise HTTPException(404, "no such strategy")
    try:
        return paper.start(wanted.strategy, questions=wanted.questions) | {"refused": None}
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
        "paper": paper.status() | {"attention": paper.attention()},
        "job": measuring.status(),
        "line": None,
        "first_page": _first_page(),
        "update": refresh.load(),
        "versus": {name: found for name in compare.names() if (found := _versus(name))},
        "adviser": _advice(),
        "digest": _digest(),
        "journal": journal.JOURNAL.exists(),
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
    # Paper trading happened once, in real time: its results are shown. A backtest's results after the line are not.
    line = None if run.split(" ")[0] == journal.LIVE else _line()
    answer["line"] = None if line is None else _ms(line)
    period = _rows("SELECT first, last FROM runs WHERE run=?", run)
    if not rows:  # a run that has proposed nothing yet, as paper trading in its first hours
        return answer | {"run": run}
    first = Timestamp(period[0]["first"] if period else rows[0]["candle"])
    last = Timestamp(period[0]["last"]) if period and period[0]["last"] else None
    answer |= {
        "run": run,
        "analyst": rows[-1]["analyst"],
        "start": _ms(first),
        "decisions": [_decision(row, line) for row in rows],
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


@app.get("/api/insight")
def insight_read(run: str | None = None) -> dict:
    """The six readings of the Insight section, for the run the page shows. It reads and decides nothing."""
    if run is not None and run not in [found["run"] for found in _runs()]:
        raise HTTPException(404, "unknown run")
    limits, _ = _limits()
    # Paper trading happened once, in real time: its results are shown. A backtest's results after the line are not.
    line = None if run is None or run.split(" ")[0] == journal.LIVE else _line()
    return insight.of(run, line, limits, ground()["coins"]) | {"paper": paper.status(), "halted": risk.stopped()}


@app.get("/api/replay")
def replay_decision(id: int, target: float = 0.05, hours: int = 72) -> dict:
    if target not in TARGETS or hours not in HOURS:
        raise HTTPException(422, "choose one of the offered values")
    found = _rows("SELECT * FROM decisions WHERE id=?", id)
    if not found:
        raise HTTPException(404, "no such decision")
    decision = found[0]
    # What happened after a backtest's decision is shown only as far as the line: nothing beyond it reaches the page.
    line = None if decision["run"].split(" ")[0] == journal.LIVE else _line()
    if _after(decision, line):
        raise HTTPException(409, "kept_aside")
    candles = _candles(decision["pair"])
    if candles is None:
        raise HTTPException(409, "no_candles")
    if line is not None:
        candles = candles[candles["date"] < line].reset_index(drop=True)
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
    threading.Thread(target=_write_digest, daemon=True).start()  # the small copy that travels to the other computer
    address = f"http://{HOST}:{PORT}"
    print(f"Open {address}   Press Ctrl+C to stop.")
    if "--no-browser" not in sys.argv:
        threading.Timer(1.5, webbrowser.open, [address]).start()
    uvicorn.run(app, host=HOST, port=PORT, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
