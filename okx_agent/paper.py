"""Starts and stops paper trading for the dashboard, with the same checks as scripts/start.ps1.

Pretend money only: `--dry-run` is always passed, after the safety check and the gate check. Every
strategy trades into a database, a log and a run in the journal of its own. One strategy trades at a
time. Every refusal and every run that ended by itself is written down as an incident, with its reason.
"""

import json
import re
import subprocess
import sys
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

import psutil

from okx_agent import gated, journal, safety


ROOT = safety.DEFAULT_CONFIG.parent.parent
LOGS = safety.DEFAULT_CONFIG.parent / "logs"
STATE = LOGS / "paper.json"  # which run this computer started. Never in Git: it is a state of this computer
OKX_TIME = "https://www.okx.com/api/v5/public/time"
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]*")
TAIL = 6  # lines of the log shown with the state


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


def _read() -> dict:
    try:
        found = json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def _write(state: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, indent=1), encoding="utf-8")


def _alive(state: dict) -> psutil.Process | None:
    """The process this computer started, while it is still that same process."""
    try:
        process = psutil.Process(int(state["pid"]))
        # A number that Windows gave to another program meanwhile is not our run.
        same = abs(process.create_time() - float(state["created"])) < 2
        return process if same and process.is_running() and process.status() != psutil.STATUS_ZOMBIE else None
    except (KeyError, ValueError, TypeError, psutil.Error):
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
    state = _read()
    if not state:
        return {"running": False, "strategy": None, "since": None, "ended": None, "why": None, "log": []}
    strategy = state.get("strategy")
    lines = _tail(strategy) if isinstance(strategy, str) and NAME.fullmatch(strategy) else []
    if state.get("ended") is None and _alive(state) is None:
        # It ended without being asked to: the window was closed, the computer slept, or it failed.
        state |= {"ended": datetime.now(UTC).isoformat(timespec="seconds"), "why": f"it ended by itself: {_why(lines)}"}
        _write(state)
        _note(f"{strategy} ended by itself. Last word of its log: {_why(lines)}")
    return {
        "running": state.get("ended") is None,
        "strategy": strategy,
        "since": state.get("since"),
        "ended": state.get("ended"),
        "why": state.get("why"),
        "log": lines,
    }


def _note(what: str) -> None:
    try:
        journal.incident("paper trading", what)
    except Exception:  # the journal is busy or cannot be written: the state file still says what happened
        pass


def refusals(strategy: str, check_okx=reachable) -> list[str]:
    """Every reason not to start, in the order of scripts/start.ps1. Empty when it may start."""
    if not NAME.fullmatch(strategy or "") or not (gated.STRATEGIES / f"{strategy}.py").is_file():
        return [f"there is no strategy called {strategy!r}"]
    try:
        found = safety.violations(safety.effective_config())
    except Exception as error:
        found = [f"the configuration could not be read: {error}"]
    if found:
        return found
    found = gated.ungated(strategy)
    if found:
        return found
    if not check_okx():
        return ["OKX is not reachable from this network, so no live prices would arrive"]
    return []


def start(strategy: str, check_okx=reachable, launch=subprocess.Popen) -> dict:
    running = status()
    if running["running"]:
        raise Refused(f"{running['strategy']} is already paper trading on this computer. Stop it first")
    found = refusals(strategy, check_okx)
    if found:
        _note(f"{strategy} was not started: {'; '.join(found)}")
        raise Refused("; ".join(found))
    LOGS.mkdir(parents=True, exist_ok=True)
    hidden = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    try:
        with said(strategy).open("wb") as output:
            process = launch(
                command(strategy), cwd=ROOT, stdin=subprocess.DEVNULL, stdout=output,
                stderr=subprocess.STDOUT, creationflags=hidden,
            )  # fmt: skip
        created = psutil.Process(process.pid).create_time()
    except (OSError, psutil.Error) as error:
        _note(f"{strategy} could not be started: {error}")
        raise Refused(f"the program could not be started: {error}") from None
    _write(
        {
            "strategy": strategy, "pid": process.pid, "created": created,
            "since": datetime.now(UTC).isoformat(timespec="seconds"), "ended": None, "why": None,
        }
    )  # fmt: skip
    return status()


def stop() -> dict:
    """Ends the run this computer started, with everything it started itself. Open pretend trades stay in its database."""
    state = _read()
    process = _alive(state) if state.get("ended") is None else None
    if process is not None:
        family = [*process.children(recursive=True), process]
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
    if state and state.get("ended") is None:
        _write(state | {"ended": datetime.now(UTC).isoformat(timespec="seconds"), "why": "stopped by hand"})
    return status()


def main() -> int:
    """`start <Strategy>`, `stop`, or nothing for the state."""
    wanted = sys.argv[1:] or ["status"]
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
