"""Sets a paper-trading run beside a backtest of the very same hours, and shows every difference.

It is the check that the simulation tells the truth about live trading. For each purchase that reached the
gate on either side it says what was decided, at what price it was entered, and what entering cost. Where the
two sides part, the row is marked: the decision, the reasons of a refusal, the price, or the cost.

It reads the hours the live run traded, also when they lie after the kept-aside line. So it shows decisions,
prices and costs only: never how a trade ended, and no sum of results. Each time it reads hours at or after
the line it writes an incident. It is not an experiment and not a look, and writes nothing into the experiments.
"""

import argparse
import json
import sqlite3
import sys
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from freqtrade.exceptions import FreqtradeException
from pandas import DataFrame, Timedelta, Timestamp

from okx_agent import adviser, backtest, evaluate, gated, journal, paper
from okx_agent.evaluate import HOUR


KIND = "versus"  # how the backtest of a comparison is named in the journal: "versus <time>"
# Entry prices further apart than this share of the larger one are a difference. A paper purchase is filled at
# the price of its moment and a simulated one at the open of the hour, so a little distance is no finding.
PRICE_APART = 0.002
# Costs of entering further apart than this share of the larger one are a difference, when it is also more than
# one cent: the assumed slippage is a guess, so only a cost that is clearly another one is marked.
COST_APART = 0.25
CENT = 0.01
UPDATE = "update the data first"  # the page offers its key for it when a reason holds these words


QUIET = Timedelta(hours=48)  # how long the gate of a paper-trading run may be silent before its hours are no longer compared

def run(
    strategy: str, *, data: Path | None = None, instruments: Path = backtest.INSTRUMENTS,
    database: Path | None = None, say: Callable[[str], None] = lambda stage: None,
) -> dict:  # fmt: skip
    """Compares the paper-trading run of a strategy with a backtest of the same hours, and writes the report."""
    if not paper.NAME.fullmatch(strategy or "") or not (gated.STRATEGIES / f"{strategy}.py").is_file():
        raise ValueError(f"there is no strategy called {strategy!r}")
    found = _empty(strategy)
    say("journal")
    started, live = _live(found["run"])
    if started is None or not live:
        found["why"] = f"{strategy} has no paper-trading run in the journal yet" if started is None else (
            f"the paper-trading run of {strategy} has not put a purchase to the gate yet"
        )  # fmt: skip
        return _saved(found, say)
    first = started.floor("h")
    try:
        candles = evaluate.local_candles(data)
    except FileNotFoundError as missing:
        found["why"] = f"{missing}: {UPDATE}"
        return _saved(found, say)
    last = min(frame["date"].iloc[-1] for frame in candles.values())
    if last < first:
        found["why"] = (
            f"the stored candles end at {last:%Y-%m-%d %H:%M}, before the paper-trading run began"
            f" ({started:%Y-%m-%d %H:%M}): {UPDATE}"
        )
        return _saved(found, say)
    # Nobody knows whether paper trading still ran long after the last thing its gate was asked (the computer
    # may have been off). Past two days of such silence the hours are left out, or every purchase of the test
    # there would count as a difference.
    asked = max(_utc(row[1]) for row in live) + QUIET
    if first <= asked < last:
        last, quiet = asked, (
            f"the comparison ends at {asked:%Y-%m-%d %H:%M}, two days after paper trading last put a purchase to"
            " its gate: nobody knows whether it still ran after that"
        )
    else:
        quiet = None
    # Said before a single price of those hours is read: a comparison that is cut short read them all the same.
    found["after_line"] = _after_line(strategy, first, last, candles)
    say("simulate")
    since = f"{KIND} {datetime.now(UTC):%F %T.%f}"
    try:
        trades = evaluate._trades(strategy, first, last, data, instruments, label=KIND)
    except FreqtradeException as error:
        if not quiet:
            raise
        # The hours that are left are too few for the engine: said, with the reason they are so few.
        found["why"] = f"the backtest could not play these hours ({error}): {quiet}"
        return _saved(found, say)
    could, test = _simulated(strategy, since)
    if could is not None and could > first:
        # Freqtrade moves the start when the files do not hold the past the analyst needs before it.
        found["note"] = (
            f"the backtest could decide only from {could:%Y-%m-%d %H:%M}: the stored candles do not reach far enough"
            " before the start of the paper-trading run. The hours before it are left out"
        )
        first = could
    if quiet:
        found["note"] = f"{found['note']}. Also, {quiet}" if found["note"] else quiet
    say("compare")
    prices, found["why_prices"] = _paper(database or paper.database(strategy))
    costs = _assumed(trades, candles)
    inside = [(first - HOUR + HOUR * step).isoformat() for step in range(int((last - first) / HOUR) + 1)]
    sides = {"live": _chosen(live, set(inside)), "test": _chosen(test, set(inside))}
    rows = []
    for candle, pair in sorted({(candle, pair) for side in sides.values() for pair, candle in side}):
        ours, theirs = sides["live"].get((pair, candle)), sides["test"].get((pair, candle))
        row = {"pair": pair, "candle": candle, "live": None, "test": None}
        if ours:
            trade = prices.get(ours["trade_id"], {}) if ours["trade_id"] is not None else {}
            if trade.get("pair") not in (None, pair):
                trade = {}  # the number belongs to another trade: the paper database was replaced since
            row["live"] = _side(ours, ours["state"]) | {"trade": ours["trade_id"], **_money(trade)}
        if theirs:
            trade = costs.get((pair, candle), {})
            # An approved purchase the engine made no trade of was never filled, as in paper trading.
            state = "unfilled" if theirs["approved"] and not trade else None
            row["test"] = _side(theirs, state) | _money(trade)
        rows.append(row | {"differs": differences(row["live"], row["test"])})
    marks = [mark for row in rows for mark in row["differs"]]
    found |= {
        "first": first.isoformat(), "last": last.isoformat(), "hours": len(inside), "rows": rows,
        "counts": {"rows": len(rows), "same": sum(not row["differs"] for row in rows)}
        | {mark: marks.count(mark) for mark in ("decision", "reasons", "price", "cost")},
    }  # fmt: skip
    return _saved(found, say)


def load(strategy: str) -> dict | None:
    """The newest report of a strategy, or nothing when none was written or it cannot be read."""
    try:
        found = json.loads(_file(strategy).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return found if isinstance(found, dict) else None


def differences(live: dict | None, test: dict | None) -> list[str]:
    """Where the two sides of one purchase part: in the decision, the reasons, the price or the cost."""
    if live is None or test is None:
        return ["decision"]
    marks = []
    if _outcome(live) != _outcome(test):
        marks.append("decision")
    elif not live["approved"] and set(live["refusals"]) != set(test["refusals"]):
        marks.append("reasons")
    ours, theirs = live["price"], test["price"]
    if ours is not None and theirs is not None and abs(ours - theirs) > PRICE_APART * max(ours, theirs):
        marks.append("price")
    ours, theirs = live["cost"], test["cost"]
    if ours is not None and theirs is not None and abs(ours - theirs) > max(COST_APART * max(ours, theirs), CENT):
        marks.append("cost")
    return marks


def _outcome(side: dict) -> str:
    return "refused" if not side["approved"] else side["state"] or "approved"


def _empty(strategy: str) -> dict:
    return {
        "strategy": strategy, "when": datetime.now(UTC).isoformat(timespec="seconds"),
        "run": f"{journal.LIVE} {strategy}", "first": None, "last": None, "hours": 0, "after_line": 0,
        "why": None, "why_prices": None, "note": None,
        "assumed": {"fee": float(backtest.COST), "slip": backtest.SLIP},
        "counts": {"rows": 0, "same": 0, "decision": 0, "reasons": 0, "price": 0, "cost": 0},
        "rows": [],
    }  # fmt: skip


def _file(strategy: str) -> Path:
    return paper.LOGS / f"versus-{strategy}.json"


def _saved(found: dict, say: Callable[[str], None]) -> dict:
    target = _file(found["strategy"])
    target.parent.mkdir(parents=True, exist_ok=True)
    # Written beside and moved into place, so the page never reads half a report.
    beside = target.with_name(target.name + ".new")
    beside.write_text(json.dumps(found, indent=1), encoding="utf-8")
    beside.replace(target)
    say("saved")
    return found


DECISION = "SELECT pair, candle, approved, risk_reasons, confidence, state, trade_id FROM decisions WHERE run=? ORDER BY id"


def _live(run: str) -> tuple[Timestamp | None, list[tuple]]:
    """When the paper-trading run could first trade, and everything its gate was asked."""
    if not journal.JOURNAL.exists():
        return None, []
    with closing(journal.connect(journal.JOURNAL)) as db:
        began = db.execute("SELECT first FROM runs WHERE run=?", (run,)).fetchone()
        if not began:
            return None, []
        return _utc(began[0]), db.execute(DECISION, (run,)).fetchall()


def _simulated(strategy: str, since: str) -> tuple[Timestamp | None, list[tuple]]:
    """The backtest that has just run: the first hour it could decide in, and what its gate was asked.

    It is the newest run of this kind and this strategy that was named after `since`. A backtest that put no
    purchase to the gate still has its line among the runs.
    """
    with closing(journal.connect(journal.JOURNAL)) as db:
        newest = db.execute(
            "SELECT run, first FROM runs WHERE run > ? AND run LIKE ? AND strategy=? ORDER BY run DESC LIMIT 1",
            (since, f"{KIND} %", strategy),
        ).fetchone()
        if not newest:
            return None, []
        return _utc(newest[1]).ceil("h"), db.execute(DECISION, (newest[0],)).fetchall()


def _utc(text: str) -> Timestamp:
    moment = Timestamp(text)
    return moment.tz_localize("UTC") if moment.tzinfo is None else moment.tz_convert("UTC")


def _chosen(decisions: list[tuple], inside: set[str]) -> dict[tuple[str, str], dict]:
    """One answer for each pair and candle: the approval when there was one, else the last refusal.

    Paper trading asks the gate again and again within an hour, and the answer can change in it.
    """
    found: dict[tuple[str, str], dict] = {}
    for pair, candle, approved, reasons, confidence, state, trade_id in decisions:
        key = (pair, _utc(candle).isoformat())
        if key[1] not in inside or (found.get(key, {}).get("approved") and not approved):
            continue
        found[key] = {
            "approved": bool(approved), "refusals": [reason for reason in reasons.split("; ") if reason],
            "confidence": confidence, "state": state, "trade_id": trade_id,
        }  # fmt: skip
    return found


def _side(decision: dict, state: str | None) -> dict:
    return {
        "approved": decision["approved"], "state": state, "refusals": decision["refusals"],
        "confidence": round(float(decision["confidence"]), 4),
    }  # fmt: skip


def _money(trade: dict) -> dict:
    return {"price": trade.get("price"), "cost": trade.get("cost")}


def _after_line(strategy: str, first: Timestamp, last: Timestamp, candles: dict[str, DataFrame]) -> int:
    """How many of the compared hours lie at or after the kept-aside line. More than none is written down."""
    try:
        line = evaluate.kept_from() or evaluate.periods(candles)[1]
    except ValueError:
        line = None  # nobody can say where the line is: every hour is taken to lie after it
    hours = int((last - first) / HOUR) + 1
    after = hours if line is None else min(max(int((last - line) / HOUR) + 1, 0), hours)
    if after:
        journal.incident(
            "kept-aside line",
            f"{strategy}: the comparison with paper trading read {after} hours after the line."
            " Decisions, prices and costs only: no result was shown",
        )
    return after


def _assumed(trades: DataFrame, candles: dict[str, DataFrame]) -> dict[tuple[str, str], dict]:
    """The entry price of each simulated trade and what entering is taken to cost, by pair and decided candle."""
    if not len(trades):
        return {}
    # With nothing sold, what `slippage` counts is the buying half alone, exactly as every result counts it.
    slipped = backtest.slippage(trades.assign(close_rate=0.0), candles)
    found = {}
    for trade, slip in zip(trades.itertuples(), slipped, strict=True):
        stake = float(trade.amount * trade.open_rate)
        # The decision was made on the candle before the one the trade opened in.
        candle = (Timestamp(trade.open_date).floor("h") - HOUR).isoformat()
        found[trade.pair, candle] = {
            "price": float(trade.open_rate), "cost": round(stake * float(backtest.COST) + float(slip), 6)
        }
    return found


def _paper(database: Path) -> tuple[dict[int, dict], str | None]:
    """Entry price and the fee charged for entering of every paper trade, by Freqtrade's number of the trade.

    The database is only read. Freqtrade keeps the fee of a purchase on the trade (`fee_open_cost`), not on
    the order. Where it is missing or counted in the coin, it is the trade's own rate on what the order paid.
    """
    if not database.exists():
        return {}, f"there is no paper-trading database ({database.name}), so prices and costs of the live side are unknown"
    try:
        with closing(sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True)) as db:
            trades = db.execute(
                "SELECT id, open_rate, amount, stake_currency, fee_open, fee_open_cost, fee_open_currency, pair FROM trades"
            ).fetchall()
            orders = db.execute(
                "SELECT ft_trade_id, average, price, filled FROM orders"
                " WHERE ft_order_side='buy' AND coalesce(filled, 0) > 0 ORDER BY id"
            ).fetchall()
    except sqlite3.Error as error:
        return {}, f"the paper-trading database ({database.name}) could not be read: {error}"
    bought: dict[int, list[tuple[float, float]]] = {}
    for number, average, price, filled in orders:
        if average or price:
            bought.setdefault(number, []).append((float(average or price), float(filled)))
    found = {}
    for number, rate, amount, stake_currency, fee, fee_cost, fee_currency, pair in trades:
        fills = bought.get(number) or ([(float(rate), float(amount))] if rate and amount else [])
        if not fills:
            continue  # nothing of it was filled yet
        coins = sum(filled for _, filled in fills)
        paid = sum(price * filled for price, filled in fills)
        in_usdt = fee_cost is not None and fee_currency in (None, "", stake_currency)
        cost = float(fee_cost) if in_usdt else paid * float(fee or 0.0)
        found[number] = {"price": paid / coins, "cost": round(cost, 6), "pair": pair}
    return found, None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--strategy", required=True, help="the strategy whose paper trading is compared")
    name = parser.parse_args().strategy
    # A comparison never pays for a question to the adviser, whatever the window it was started from holds:
    # only answers that are already kept are used.
    adviser.budget = 0
    try:
        found = run(name, say=lambda stage: print(f"STAGE {name} {stage}", flush=True))
    except (FileNotFoundError, ValueError, FreqtradeException, sqlite3.Error) as error:
        print(f"FAILED {name}: {error}", flush=True)
        return 1
    if found["why"]:
        print(f"FAILED {name}: {found['why']}", flush=True)
        return 1
    differing = found["counts"]["rows"] - found["counts"]["same"]
    print(f"DONE {name}: {found['hours']} hours, {differing} differences", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
