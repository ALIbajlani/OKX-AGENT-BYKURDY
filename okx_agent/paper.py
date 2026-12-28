"""Starts and stops paper trading for the dashboard, with the same checks as scripts/start.ps1.

Pretend money only: `--dry-run` is always passed, after the safety check and the gate check. Every
strategy trades into a database, a log and a run in the journal of its own. One strategy trades at a
time, whoever started it: a run begun in a window with scripts/start.ps1 counts too, because each run keeps
the limits for itself alone and two of them would hold twice what the limits allow. Every refusal and every
run that ended by itself is written down as an incident, with its reason.
"""

import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.request
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

import psutil

from okx_agent import adviser, gated, journal, live_feed, safety


ROOT = safety.DEFAULT_CONFIG.parent.parent
LOGS = safety.DEFAULT_CONFIG.parent / "logs"
STATE = LOGS / "paper.json"  # which run this computer started. Never in Git: it is a state of this computer
OKX_TIME = "https://www.okx.com/api/v5/public/time"
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]*")
TAIL = 6  # lines of the log shown with the state
FEEDS = ("funding", "basis")  # what a strategy may read beside the candles, and has to be fetched live


class Refused(Exception):
    """Paper trading was not started. The message says why, in words for the person who pressed the key."""


def database(strategy: str) -> Path:
    return safety.DEFAULT_CONFIG.parent / f"paper-{strategy}.sqlite"


def log(strategy: str) -> Path:
    return LOGS / f"freqtrade-{strategy}.log"


def said(strategy: str) -> Path:
    """Everything the newest run printed, also what it said before it could open its log."""
    return LOGS / f"freqtrade-{strategy}.last.txt"


def command(strategy: str) -> list[str]:
    """What is run. `--dry-run` is the second lock: it overrides whatever the configuration says."""
    return [
        sys.executable, "-m", "freqtrade", "trade", "--dry-run",
        "--config", str(safety.DEFAULT_CONFIG), "--userdir", str(safety.DEFAULT_CONFIG.parent),
        "--db-url", f"sqlite:///{database(strategy).as_posix()}", "--logfile", str(log(strategy)),
        "--strategy", strategy,
    ]  # fmt: skip


def reachable() -> bool:
    """One public, keyless question to OKX."""
    try:
        with urllib.request.urlopen(OKX_TIME, timeout=6) as answer:
            return json.load(answer).get("code") == "0"
    except (OSError, ValueError):
        return False


def _same(path: str) -> str:
    """One spelling for one file, whatever the case of its letters and whichever link led to it."""
    return os.path.normcase(os.path.realpath(path))


def others() -> list[int]:
    """Process numbers of every paper-trading run of this project that is alive, whoever started it.

    `status` knows only the run this module started. A run begun in a window with scripts/start.ps1 is found
    here: the Python of this project's own environment that runs `-m freqtrade trade`, or its `freqtrade`
    program asked to `trade`. On Windows that Python is a small launcher which stays alive beside the program
    it starts, and it is the one that is found, as scripts/stop.ps1 finds it.
    """
    own, found = _same(sys.executable), []
    for process in psutil.process_iter(["pid", "exe", "cmdline"]):
        try:
            exe, words = process.info["exe"], process.info["cmdline"] or []
            named = [_same(path) for path in (exe, words[0] if words else None) if path]
            by_python = own in named and any(words[at : at + 3] == ["-m", "freqtrade", "trade"] for at in range(len(words)))
            by_program = any(
                os.path.dirname(path) == os.path.dirname(own) and os.path.basename(path).split(".")[0] == "freqtrade"
                for path in named
            ) and words[1:2] == ["trade"]
            if by_python or by_program:
                found.append(process.info["pid"])
        except (psutil.Error, OSError, TypeError, ValueError):
            continue  # it ended in this very moment, or it is not ours to read
    return sorted(found)


def _read() -> dict:
    try:
        found = json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def _write(state: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    # Written beside and moved into place: a file cut off in the middle would read as "nothing ever ran".
    beside = STATE.with_name(STATE.name + ".new")
    beside.write_text(json.dumps(state, indent=1), encoding="utf-8")
    beside.replace(STATE)


_one = threading.RLock()  # one look at a time: eight requests that see a run end write it down once
LOCK = "paper.lock"  # in LOGS while a run is being started, so that two presses start one program


@contextmanager
def _alone():
    """Only one start at a time on this computer, also from two programs."""
    LOGS.mkdir(parents=True, exist_ok=True)
    lock = LOGS / LOCK
    try:
        if time.time() - lock.stat().st_mtime > 120:  # left behind by a start that was killed
            lock.unlink()
    except OSError:
        pass
    try:
        handle = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise Refused("paper trading is being started right now. Wait a moment") from None
    try:
        yield
    finally:
        os.close(handle)
        lock.unlink(missing_ok=True)


def _alive(state: dict) -> psutil.Process | None:
    """The process this computer started, while it is still that same process."""
    try:
        process = psutil.Process(int(state["pid"]))
        # A number that Windows gave to another program meanwhile is not our run.
        same = abs(process.create_time() - float(state["created"])) < 2
        return process if same and process.is_running() and process.status() != psutil.STATUS_ZOMBIE else None
    except (KeyError, ValueError, TypeError, OverflowError, psutil.Error):
        return None


def _tail(strategy: str) -> list[str]:
    try:
        with said(strategy).open("rb") as file:
            file.seek(0, 2)
            file.seek(max(0, file.tell() - 6000))
            lines = file.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return []
    return [line[:300] for line in lines if line.strip()][-TAIL:]


def _why(lines: list[str]) -> str:
    """The last line of the log that names a failure, or the last line at all."""
    failed = [line for line in lines if re.search(r"ERROR|CRITICAL|Exception|Error", line)]
    return (failed or lines or ["the log is empty"])[-1]


def status() -> dict:
    """Whether paper trading runs on this computer, since when, and how the last run ended."""
    with _one:
        return _status()


def _status() -> dict:
    state = _read()
    if not state:
        return {"running": False, "strategy": None, "since": None, "ended": None, "why": None, "log": []}
    strategy = state.get("strategy")
    lines = _tail(strategy) if isinstance(strategy, str) and NAME.fullmatch(strategy) else []
    if state.get("ended") is None and _alive(state) is None:
        # It ended without being asked to: the computer was switched off, the window was closed, or it failed.
        # Nothing starts it again: it stays stopped, and the page says so until the owner has seen it.
        if _restarted(state):
            how, why = "restart", "the computer was switched off or restarted while it ran. It stays stopped until it is started again"
            _note(f"{strategy} stopped because the computer was switched off or restarted. It was not started again")
        else:
            how, why = "itself", f"it ended by itself: {_why(lines)}"
            _note(f"{strategy} ended by itself. Last word of its log: {_why(lines)}")
        state |= {"ended": datetime.now(UTC).isoformat(timespec="seconds"), "why": why, "how": how, "seen": False}
        _write(state)
    return {
        "running": state.get("ended") is None,
        "strategy": strategy,
        "since": state.get("since"),
        "ended": state.get("ended"),
        "why": state.get("why"),
        "log": lines,
    }


def _restarted(state: dict) -> bool:
    """Whether this computer started after the run did: then the run ended with the computer."""
    try:
        return psutil.boot_time() > float(state["created"]) + 2
    except (KeyError, ValueError, TypeError, psutil.Error):
        return False


def attention() -> dict | None:
    """A run that ended without being asked to, until the owner says they have seen it. None otherwise."""
    found = status()
    state = _read()
    if found["running"] or state.get("how") not in ("restart", "itself") or state.get("seen"):
        return None
    return {"how": state["how"], "strategy": found["strategy"], "since": found["since"], "ended": found["ended"], "why": found["why"]}


def seen() -> dict:
    """The owner has read that the run ended. Nothing is started."""
    state = _read()
    if state.get("how") and not state.get("seen") and state.get("ended") is not None:
        _write(state | {"seen": True})
    return status()


def _note(what: str) -> None:
    try:
        journal.incident("paper trading", what)
    except Exception:  # the journal is busy or cannot be written: the state file still says what happened
        pass


def unfed(strategy: str, ready=None) -> list[str]:
    """Why a strategy that reads funding or swap prices beside the candles cannot have them live now. Empty when it can."""
    ready = ready or live_feed.ready
    for need in sorted(gated.needs(strategy) & set(FEEDS)):
        found = ready(need, safety.effective_config()["exchange"]["pair_whitelist"])
        if found:
            return [f"{strategy} reads {live_feed.WORDS[need]} beside the candles, and they cannot be had now: " + "; ".join(found)]
    return []


def unpaid(strategy: str, questions: int) -> list[str]:
    """Why a strategy that asks the adviser may not start: every new question costs money, and none is sent without a yes."""
    if "adviser" not in gated.needs(strategy):
        return []
    if adviser.by_plan():
        if adviser.program() is None:
            return [
                f"{strategy} asks the adviser before it buys, through the Claude plan, and Claude Code is not installed."
                " Without it the adviser is never asked and nothing would be bought"
            ]
    elif not adviser.installed():
        return [
            f"{strategy} asks the adviser before it buys, and the anthropic package is not installed (requirements-adviser.txt)."
            " Without it the adviser is never asked and nothing would be bought"
        ]
    if adviser.questions(questions) <= 0:
        return [
            f"{strategy} asks the adviser before it buys, and every new question costs money."
            " Say how many new questions this run may pay for, then start it"
        ]
    return []


def refusals(strategy: str, check_okx=None, ready=None, questions: int = 0) -> list[str]:
    """Every reason not to start, in the order of scripts/start.ps1. Empty when it may start."""
    # Looked up at each call, never fixed when the function is defined: a default that held the function itself
    # went on asking OKX after a test had put a stand-in in its place.
    check_okx = check_okx or reachable
    if not NAME.fullmatch(strategy or "") or not (gated.STRATEGIES / f"{strategy}.py").is_file():
        return [f"there is no strategy called {strategy!r}"]
    try:
        found = safety.violations(safety.effective_config())
    except Exception as error:
        found = [f"the configuration could not be read: {safety.readable(error)}"]  # never a piece of the file itself
    if found:
        return found
    found = gated.ungated(strategy)
    if found:
        return found
    found = unpaid(strategy, questions)  # before OKX is asked: it needs no network to know
    if found:
        return found
    if not check_okx():
        return ["OKX is not reachable from this network, so no live prices would arrive"]
    return unfed(strategy, ready)


def start(strategy: str, check_okx=None, launch=None, ready=None, questions: int = 0, running=None) -> dict:
    """Starts one strategy. `questions` is how many new questions to the adviser the owner agreed to pay for in this run."""
    with _alone():
        return _start(strategy, check_okx or reachable, launch or subprocess.Popen, ready, questions, running or others)


def _start(strategy: str, check_okx, launch, ready, questions: int, others) -> dict:
    running = status()
    if running["running"]:
        raise Refused(f"{running['strategy']} is already paper trading on this computer. Stop it first")
    elsewhere = others()
    if elsewhere:
        # Started in a window, or by a run whose state file was lost. Its limits are its own, so a second run
        # beside it would hold twice the trades and twice the money the limits allow.
        raise Refused(
            f"paper trading already runs on this computer (process {', '.join(map(str, elsewhere))}), started outside"
            " this page. Stop it first: Ctrl+C in its window, or scripts\\stop.ps1"
        )
    found = refusals(strategy, check_okx, ready, questions)
    if found:
        _note(f"{strategy} was not started: {'; '.join(found)}")
        raise Refused("; ".join(found))
    LOGS.mkdir(parents=True, exist_ok=True)
    # The owner's yes travels in the environment of this one run. A strategy that asks nobody gets none,
    # whatever the window this page was opened from holds.
    agreed = min(adviser.questions(questions), adviser.MOST) if "adviser" in gated.needs(strategy) else 0
    around = {name: value for name, value in os.environ.items() if name != adviser.BUDGET} | {adviser.BUDGET: str(agreed)}
    hidden = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    # The questions above took seconds, long enough for a window to have started a run of its own.
    elsewhere = others()
    if elsewhere:
        raise Refused(f"paper trading was started outside this page meanwhile (process {', '.join(map(str, elsewhere))}). Stop it first")
    try:
        with said(strategy).open("wb") as output:
            process = launch(
                command(strategy), cwd=ROOT, stdin=subprocess.DEVNULL, stdout=output,
                stderr=subprocess.STDOUT, creationflags=hidden, env=around,
            )  # fmt: skip
        created = psutil.Process(process.pid).create_time()
    except (OSError, psutil.Error) as error:
        _note(f"{strategy} could not be started: {error}")
        raise Refused(f"the program could not be started: {error}") from None
    try:
        _write(
            {
                "strategy": strategy, "pid": process.pid, "created": created,
                "since": datetime.now(UTC).isoformat(timespec="seconds"), "ended": None, "why": None,
                "questions": agreed,
            }
        )  # fmt: skip
    except OSError as error:
        # A run that is written down nowhere would trade on while this page says "not running" and offers to
        # start another. So it is ended again, and the start is refused.
        _end(process)
        _note(f"{strategy} was started and ended again at once: its state could not be written ({error})")
        raise Refused(f"the run could not be written down, so it was ended again: {error}") from None
    return status()


def _end(process) -> None:
    """Ends a program this module started, with everything it started itself. Never raises."""
    try:
        found = psutil.Process(process.pid)
        family = [*found.children(recursive=True), found]
    except psutil.Error:
        family = []
    try:
        process.terminate()
    except Exception:
        pass
    for member in family:
        try:
            member.terminate()
        except psutil.Error:
            pass
    _, left = psutil.wait_procs(family, timeout=10)
    for member in left:
        try:
            member.kill()
        except psutil.Error:
            pass
    psutil.wait_procs(left, timeout=3)  # a killed process needs a moment to be gone


def stop() -> dict:
    """Ends the run this computer started, with everything it started itself. Open pretend trades stay in its database."""
    status()  # a run that ended with the computer is written down as that first, and stays to be seen
    state = _read()
    process = _alive(state) if state.get("ended") is None else None
    if process is not None:
        try:
            family = [*process.children(recursive=True), process]
        except psutil.Error:  # it ended in this very moment
            family = [process]
        for member in family:
            try:
                member.terminate()
            except psutil.Error:
                pass
        _, left = psutil.wait_procs(family, timeout=10)
        for member in left:
            try:
                member.kill()
            except psutil.Error:
                pass
        psutil.wait_procs(left, timeout=3)  # a killed process needs a moment to be gone
    if state and state.get("ended") is None:
        if _alive(state) is not None:
            # It did not end. Writing "stopped" now would let the page start a second run beside it.
            _note(f"{state.get('strategy')} could not be stopped: its process is still running")
            raise Refused("the run could not be stopped: its process is still running. Use scripts\\stop.ps1")
        _write(state | {"ended": datetime.now(UTC).isoformat(timespec="seconds"), "why": "stopped by hand"})
    return status()


def main() -> int:
    """`start <Strategy>`, `stop`, `feeds <Strategy>` and `free` (what scripts/start.ps1 asks before it starts), or nothing for the state."""
    wanted = sys.argv[1:] or ["status"]
    if wanted == ["free"]:
        found = others()
        if found:
            print(
                f"STOPPED: paper trading already runs on this computer (process {', '.join(map(str, found))})."
                " One strategy trades at a time: stop it first (Ctrl+C in its window, or scripts\\stop.ps1)"
            )
            _note("a second paper-trading run was not started: one already runs on this computer")
        return 2 if found else 0
    if wanted[0] == "feeds" and len(wanted) == 2:
        found = unfed(wanted[1]) if NAME.fullmatch(wanted[1]) and (gated.STRATEGIES / f"{wanted[1]}.py").is_file() else ["no such strategy"]
        for reason in found:
            print(f"STOPPED: {reason}")
            _note(f"{wanted[1]} was not started: {reason}")
        return 2 if found else 0
    try:
        found = start(wanted[1]) if wanted[0] == "start" and len(wanted) == 2 else stop() if wanted[0] == "stop" else status()
    except Refused as refused:
        print(f"REFUSED: {refused}")
        return 1
    if found["running"]:
        print(f"RUNNING: {found['strategy']} has been paper trading since {found['since']}.")
    else:
        print("Not running." + (f" Last run: {found['strategy']}, {found['why']}." if found["why"] else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
