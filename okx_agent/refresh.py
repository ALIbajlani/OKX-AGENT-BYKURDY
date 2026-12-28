"""Brings the market data up to date in one step, and says which measurements became old.

For every coin of the limits (and the swaps already stored beside them) the missing monthly archives are
fetched from OKX's file server, then the daily archives of the month that has not ended, because OKX
publishes a monthly file only after it. Everything is imported, the holes of the last 90 days are listed,
and the strategies that were measured on older prices are named. Funding rates are not fetched.

OKX counts its days and months in UTC+8: the file of 1 December begins on 30 November at 16:00 UTC.
"""

import json
import os
import re
import sys
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pandas as pd

from okx_agent import compare, fetch_okx, import_okx, market_data, paper
from okx_agent.risk import load_limits


REPORT = "update.json"  # in paper.LOGS, which is read when it is needed: a state file of this computer
DAILY = "https://static.okx.com/cdn/okex/traderecords/candlesticks/daily/{day:%Y%m%d}/{name}"
DAY_FILE = re.compile(r"(?P<instrument>[A-Z0-9-]+)-candlesticks-(?P<month>\d{4}-\d\d)-\d\d\.zip")
AHEAD = timedelta(hours=8)  # OKX's files are cut at midnight in UTC+8
RECENT = timedelta(days=90)
GIVE_UP = 2  # instruments that could not connect before anything ever answered: the server is not there
FUNDING = "Funding-rate files are not fetched by this update, because their address on OKX's file server is not known."


def _report_path() -> Path:
    return paper.LOGS / REPORT


def load() -> dict | None:
    """The last report. None when there is none or it cannot be read."""
    try:
        found = json.loads(_report_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return found if isinstance(found, dict) else None


def _save(report: dict) -> None:
    path = _report_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    part.write_text(json.dumps(report, indent=1), encoding="utf-8")
    os.replace(part, path)


def _stored(target: Path, pair: str, kind: str) -> pd.Series:
    """The hours that are stored for a pair, oldest first. Empty when there is no file."""
    coin = pair.replace("/", "_")
    path = target / "futures" / f"{coin}_USDT-1h-futures.feather" if kind == "swap" else target / f"{coin}-1h.feather"
    if not path.exists():
        return pd.Series([], dtype="datetime64[ns, UTC]")
    return pd.read_feather(path, columns=["date"])["date"]


def _instruments(target: Path) -> list[dict]:
    spot = [(pair.replace("/", "-"), pair, "spot") for pair in load_limits().pairs]
    swaps = [(f"{name}-SWAP", pair, "swap") for name, pair, _ in spot if len(_stored(target, pair, "swap"))]
    return [
        {"instrument": instrument, "pair": pair, "kind": kind, "months": {"fetched": [], "kept": 0, "none": []},
         "days": {"fetched": 0, "kept": 0, "none": 0}, "error": None}
        for instrument, pair, kind in spot + swaps
    ]  # fmt: skip


def _fetch_day(instrument: str, day: date, raw: Path, read: Callable) -> str:
    """One day of one instrument, with the same safety as `fetch_okx.fetch`. Answers "kept", "fetched" or "none"."""
    name = f"{instrument}-candlesticks-{day:%Y-%m-%d}"
    folder = raw / "daily"
    if any((place / f"{name}{ending}").exists() for place in (raw, folder) for ending in (".zip", ".csv")):
        return "kept"
    folder.mkdir(parents=True, exist_ok=True)
    for attempt in range(fetch_okx.TRIES):
        try:
            with read(DAILY.format(day=day, name=f"{name}.zip"), timeout=60) as answer:
                content = answer.read(fetch_okx.LARGEST + 1)
            break
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return "none"
            raise OSError(f"OKX answered {error.code} for {name}") from None
        except OSError as error:  # a connection that was cut passes by itself, so it is tried again
            if attempt == fetch_okx.TRIES - 1:
                raise OSError(f"{name} could not be fetched after {fetch_okx.TRIES} tries: {error}") from None
            fetch_okx.wait(fetch_okx.WAIT * (attempt + 1))
    if len(content) > fetch_okx.LARGEST:
        raise ValueError(f"{name}: larger than a day of candles can be")
    part = folder / f"{name}.part"
    try:
        part.write_bytes(content)
        fetch_okx.checked(part)
        part.replace(folder / f"{name}.zip")
    except (ValueError, zipfile.BadZipFile) as error:
        raise ValueError(f"{name}: {error}") from None
    finally:
        part.unlink(missing_ok=True)
    return "fetched"


def _fetch(one: dict, hours: pd.Series, today: date, raw: Path, read: Callable) -> bool:
    """Fetches what one instrument misses, counting into `one`. Says whether a file waits to be imported."""
    if not len(hours):
        # One month alone would be a history too short to judge on, and it would move everybody's periods.
        raise ValueError(f"{one['instrument']}: no stored candles. Fetch its history with scripts\\fetch.ps1 first")
    newest, have, waiting = hours.iloc[-1], set(hours), False
    this_month = today.replace(day=1)
    first = f"{newest + AHEAD:%Y-%m}"
    last = f"{this_month - timedelta(days=1):%Y-%m}"
    missing_from = None  # the first of the months at the end that OKX has not published yet
    for year, month in fetch_okx.months(first, last) if first <= last else []:
        answer = fetch_okx.fetch(one["instrument"], year, month, raw, read)
        start = date(int(year), int(month), 1)
        if answer == "none":
            one["months"]["none"].append(f"{year}-{month}")
            missing_from = missing_from or start
            continue
        missing_from = None
        if answer == "fetched":
            one["months"]["fetched"].append(f"{year}-{month}")
            waiting = True
        else:
            one["months"]["kept"] += 1
            end = pd.Timestamp(start, tz="UTC") + pd.offsets.MonthBegin() - AHEAD
            waiting = waiting or newest < end - import_okx.HOUR  # there, but never imported
    day = missing_from or this_month
    while day < today:
        opens = pd.Timestamp(day, tz="UTC") - AHEAD
        if not have.issuperset(pd.date_range(opens, periods=24, freq="h")):
            answer = _fetch_day(one["instrument"], day, raw, read)
            one["days"][answer] += 1
            waiting = waiting or answer != "none"  # a kept day that is not stored was never imported
        day += timedelta(days=1)
    return waiting


def _drop_replaced_days(raw: Path) -> None:
    """A month's archive holds the same minutes as its days, so the days this tool fetched are no longer needed."""
    for path in (raw / "daily").glob("*.zip"):
        found = DAY_FILE.fullmatch(path.name)
        if found and any((raw / f"{found['instrument']}-candlesticks-{found['month']}{e}").exists() for e in (".zip", ".csv")):
            path.unlink()


def _coin(before: pd.Series, after: pd.Series) -> dict:
    def when(hours: pd.Series) -> str | None:
        return hours.iloc[-1].isoformat() if len(hours) else None

    holes = []
    if len(after):
        since = after.iloc[-1] - RECENT
        found = market_data.gaps(after.to_frame("date").reset_index(drop=True))
        holes = [[first.isoformat(), last.isoformat()] for first, last in found if last >= since]
    return {"before": when(before), "after": when(after), "added": len(after) - len(before), "gaps": holes}


def _measurements(target: Path) -> tuple[list[str], int]:
    """The strategies whose trial was on other prices than these, and how many have a trial at all."""
    prices = compare.prices_now(target)
    measured = [row for row in compare.table(prices)["rows"] if row["trial"]]
    # Prices that cannot be marked now cannot be called the same as any trial's: all of them count as old.
    return [row["strategy"] for row in measured if not prices or "prices" in row["stale"]], len(measured)


def run(
    *,
    say: Callable[[str, str], None] = lambda name, stage: None,
    today: date | None = None,
    raw: Path | None = None,
    target: Path | None = None,
    read: Callable = urllib.request.urlopen,
) -> dict:
    """Fetch, import, look for holes and for old measurements. Writes the report and returns it."""
    today = today or datetime.now(UTC).date()
    raw, target = raw or import_okx.RAW, target or market_data.OKX_DATA
    report = {
        "when": datetime.now(UTC).isoformat(timespec="seconds"), "ok": True, "why": None, "instruments": [],
        "coins": {}, "stale": [], "measured": 0, "funding": FUNDING,
    }  # fmt: skip
    answered, unconnected, waiting = False, [], False

    def listening(address, timeout):
        nonlocal answered
        try:
            found = read(address, timeout=timeout)
        except urllib.error.HTTPError:
            answered = True
            raise
        answered = True
        return found

    try:
        report["instruments"] = _instruments(target)
        before = {one["instrument"]: _stored(target, one["pair"], one["kind"]) for one in report["instruments"]}
    except (OSError, ValueError) as error:
        report |= {"ok": False, "why": f"The stored candles or the limits cannot be read: {error}"}
        _save(report)
        return report

    for one in report["instruments"]:
        say(one["instrument"], "fetch")
        if not answered and len(unconnected) >= GIVE_UP:
            one["error"] = f"{one['instrument']}: not tried, the file server does not answer"
            continue
        try:
            waiting = _fetch(one, before[one["instrument"]], today, raw, listening) or waiting
        except (OSError, ValueError, zipfile.BadZipFile) as error:
            one["error"] = str(error)
            if isinstance(error, OSError):
                unconnected.append(str(error))
        waiting = waiting or bool(one["months"]["fetched"] or one["days"]["fetched"])  # also of a fetch that failed later

    if unconnected and not answered:
        report |= {"ok": False, "why": f"OKX's file server could not be reached. Check the connection. ({unconnected[0]})"}
    elif report["instruments"] and all(one["error"] for one in report["instruments"]):
        report |= {"ok": False, "why": f"Nothing could be fetched for any instrument. The first reason: {report['instruments'][0]['error']}"}
    try:
        _drop_replaced_days(raw)
        if waiting:
            say("all", "import")
            import_okx.import_folder(raw, target)
    except (OSError, ValueError, zipfile.BadZipFile) as error:
            report |= {"ok": False, "why": f"The files were not imported, the stored candles are as they were: {error}"}

    say("all", "check")
    try:
        for one in report["instruments"]:
            if one["kind"] == "spot":
                report["coins"][one["pair"]] = _coin(before[one["instrument"]], _stored(target, one["pair"], "spot"))
        report["stale"], report["measured"] = _measurements(target)
    except Exception as error:  # whatever breaks here, what was fetched and imported must still be reported
        report |= {"ok": False, "why": report["why"] or f"The check after the import failed: {error!r}"}
    _save(report)
    return report


def _many(count: int, word: str) -> str:
    return f"{count} {word}" + ("" if count == 1 else "s")


def _done(one: dict) -> str:
    months, days = one["months"], one["days"]
    text = f"fetched {_many(len(months['fetched']), 'month')} and {_many(days['fetched'], 'day')}"
    missing = [*months["none"], *([_many(days["none"], "day")] if days["none"] else [])]
    return text + (f", OKX has no file yet for {', '.join(missing)}" if missing else "")


def _summary(report: dict) -> str:
    lines = []
    for pair, coin in report["coins"].items():
        newest = f"{coin['after'][:16].replace('T', ' ')} UTC" if coin["after"] else "nothing stored"
        lines.append(f"{pair}: {_many(coin['added'], 'hour')} added, newest {newest}")
        lines += [f"    no candles from {first[:16]} to {last[:16]}" for first, last in coin["gaps"]]
    lines.append(f"Measurements on older prices: {len(report['stale'])} of {report['measured']}"
                 + (f" ({', '.join(report['stale'])}). Measure them again." if report["stale"] else "."))  # fmt: skip
    return "\n".join([*lines, report["funding"]])


def main(*, today: date | None = None, read: Callable = urllib.request.urlopen) -> int:
    report = run(say=lambda name, stage: print(f"STAGE {name} {stage}", flush=True), today=today, read=read)
    for one in report["instruments"]:
        line = f"FAILED {one['instrument']}: {one['error']}" if one["error"] else f"DONE {one['instrument']}: {_done(one)}"
        print(line, flush=True)
    if not report["ok"]:
        print(f"STOPPED: {report['why']}", flush=True)
    print(_summary(report), flush=True)
    return 0 if report["ok"] and not any(one["error"] for one in report["instruments"]) else 1


if __name__ == "__main__":
    sys.exit(main())
