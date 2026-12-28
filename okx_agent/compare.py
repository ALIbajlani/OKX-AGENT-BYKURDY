"""Measures every strategy on the studied period and sets it beside the baseline. The kept-aside period stays closed.

A trial is not an experiment: it writes nothing into the experiments and opens nothing. It says how a
strategy did on the prices that may be studied, after fees and slippage, and whether its lead over the
baseline is more than luck would give. Nothing here says a strategy is profitable: only the kept-aside
period can judge, once, through `evaluate --judge`.
"""

import argparse
import json
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
from freqtrade.exceptions import FreqtradeException

from okx_agent import adviser, backtest, evaluate, gated, memory, safety
from okx_agent.market_data import HOUR
from okx_agent.risk import load_limits


TRIALS = safety.DEFAULT_CONFIG.parent / "trials.json"
BASELINE = "AgentSlowTrend"  # what every other strategy is compared with
WEEK = pd.Timedelta(days=7)
REDRAWS = 20000


def names() -> list[str]:
    """Every strategy file of the project, the baseline first."""
    found = sorted(path.stem for path in gated.STRATEGIES.glob("*.py") if path.stem.isidentifier())
    return sorted(found, key=lambda name: name != BASELINE)


def load() -> dict[str, dict]:
    """The newest trial of each strategy. A file that cannot be read counts as no trials."""
    try:
        found = json.loads(TRIALS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def _save(trials: dict[str, dict]) -> None:
    part = TRIALS.with_suffix(".part")
    part.write_text(json.dumps(trials, indent=1, sort_keys=True, allow_nan=False), encoding="utf-8")
    os.replace(part, TRIALS)


def weekly(trades: pd.DataFrame, first: pd.Timestamp, last: pd.Timestamp) -> list[float]:
    """The result of every week of a period, by the hour each trade opened in. A week without trades is 0."""
    weeks = max(1, int(np.ceil((last + HOUR - first) / WEEK)))
    found = [0.0] * weeks
    for trade in trades.itertuples():
        found[min(max(int((trade.open_date - first) / WEEK), 0), weeks - 1)] += float(trade.profit_abs)
    return [round(value, 4) for value in found]


def trial(
    strategy: str, *, data: Path | None = None, instruments: Path = backtest.INSTRUMENTS, say=lambda stage: None
) -> dict:
    """One strategy on the studied period, as it is now. Remembered in place of its earlier trial."""
    began = time.monotonic()
    say("candles")
    candles, (first, cut, _), code, prices = evaluate._prepared(strategy, data)
    last = cut - HOUR
    say("simulate")
    # Only the tally begins again: what this run already paid for still counts against what was agreed to.
    adviser.recount()
    trades = evaluate._trades(strategy, first, last, data, instruments, "trial")
    heard = dict(adviser.tally)
    say("measure")
    train = evaluate.measure(trades, candles, first, last, load_limits().max_stake)
    slipped = trades.assign(profit_abs=trades["profit_abs"] - backtest.slippage(trades, candles))
    found = {
        "strategy": strategy,
        "when": datetime.now(UTC).isoformat(timespec="seconds"),
        "version": code,
        "data": prices,
        "pairs": sorted(candles),
        "train": train,
        "weeks": weekly(slipped, first, last),
        "seconds": round(time.monotonic() - began),
    }
    if "adviser" in gated.needs(strategy):
        # How often the adviser was really heard: a trial in which it never was has measured nothing.
        found["adviser"] = heard
    _save(load() | {strategy: found})
    say("saved")
    return found


def lead(weeks: list[float], against: list[float], room: float) -> dict:
    """How far a strategy stands from the baseline, and the range of that lead when luck gets `room`.

    The two are compared week by week, because they traded the same market at the same time: a good
    week for one is often a good week for the other. The weekly differences are drawn again many
    times, as if each week stood alone. They do not quite, so the true range is somewhat wider.
    """
    gaps = np.array(weeks, float) - np.array(against, float)
    draws = np.random.default_rng(0).choice(gaps, (REDRAWS, len(gaps))).sum(axis=1)
    low, high = (round(float(edge), 2) for edge in np.quantile(draws, [room / 2, 1 - room / 2]))
    return {"lead": round(float(gaps.sum()), 2), "low": low, "high": high}


def unasked(found: dict) -> bool:
    """Whether a trial of a strategy that reads the adviser never heard it. Its zero trades are then no result."""
    heard = found.get("adviser")
    if heard is None:  # a trial from before this was counted: it bought nothing when the adviser could not be asked
        return found["train"]["trades"] == 0
    return heard.get("kept", 0) + heard.get("new", 0) == 0 and heard.get("unheard", 0) > 0


def current(strategy: str) -> str | None:
    """The mark of the code a trial of this strategy would run now. None when its file is gone."""
    file = gated.STRATEGIES / f"{strategy}.py"
    return evaluate.version(file) if file.exists() else None


def table(prices: str | None = None) -> dict:
    """Every strategy with its newest trial, ranked by the lead over the baseline that luck does not explain.

    `prices` is the mark of the prices as they are now, when the caller knows it: a trial on other
    prices is said to be old. Only trials on the baseline's own prices and weeks are compared with it.
    """
    trials, rows = load(), []
    base = trials.get(BASELINE)
    comparable = [
        name for name, found in trials.items()
        if base and name != BASELINE and (found["data"], len(found["weeks"])) == (base["data"], len(base["weeks"]))
    ]  # fmt: skip
    # However many strategies are set beside the baseline, all their ranges together may mistake luck
    # for a lead only as often as one judgement may.
    room = memory.ALLOWED / max(len(comparable), 1)
    for name in names():
        found, reasons = trials.get(name), gated.ungated(name)
        row = {"strategy": name, "baseline": name == BASELINE, "gated": not reasons, "ungated": reasons, "trial": None}
        row["needs"] = sorted(gated.needs(name))
        if found:
            fresh = current(name)
            row["trial"] = {key: found[key] for key in ("when", "version", "data", "pairs", "train", "weeks", "seconds")}
            if "adviser" in found:
                row["trial"]["adviser"] = found["adviser"]
            row["stale"] = [
                word for word, old in (("code", fresh != found["version"]), ("prices", bool(prices) and prices != found["data"])) if old
            ]  # fmt: skip
            trades = found["train"]["trades"]
            if name == BASELINE:
                row["against"] = None
            elif name not in comparable:
                row["against"] = {"verdict": "no_baseline" if not base else "other_prices"}
            else:
                edge = lead(found["weeks"], base["weeks"], room)
                few = min(trades, base["train"]["trades"]) < evaluate.MIN_TRADES
                verdict = "too_few" if few else "beats" if edge["low"] > 0 else "worse" if edge["high"] < 0 else "no_clear_difference"
                row["against"] = edge | {"verdict": verdict}
            if "adviser" in row["needs"] and unasked(found):
                # Whatever else would have been said: nothing was bought because nobody was asked.
                row["against"], row["unasked"] = {"verdict": "adviser_not_asked"}, True
            elif "adviser" in row["needs"] and (found.get("adviser") or {}).get("unheard", 0) > 0:
                # Some purchases were refused only because nobody was asked: what is left is not the strategy's own result.
                row["against"], row["partial"] = {"verdict": "adviser_partly_asked"}, True
        rows.append(row)

    def place(row: dict) -> tuple:
        against = (row.get("against") or {}) if row["trial"] else {}
        return (not row["baseline"], row["trial"] is None, "low" not in against, -against.get("low", 0.0), row["strategy"])

    return {
        "baseline": BASELINE,
        "room": room,
        "compared": len(comparable),
        "allowed": memory.ALLOWED,
        "min_trades": evaluate.MIN_TRADES,
        "rows": sorted(rows, key=place),
    }


WORDS = {
    "beats": "AHEAD of the baseline beyond luck, on the studied period only. This is not proof of profit",
    "worse": "BEHIND the baseline beyond luck",
    "no_clear_difference": "NO CLEAR DIFFERENCE from the baseline",
    "too_few": f"NOT ENOUGH TRADES to compare (under {evaluate.MIN_TRADES})",
    "other_prices": "measured on other prices than the baseline: measure both again",
    "no_baseline": f"the baseline {BASELINE} has not been measured yet",
    "adviser_not_asked": "the adviser was not asked: this is not a result",
    "adviser_partly_asked": "the adviser was not asked every question: this is not a whole result yet, measure again",
}


def report(found: dict) -> str:
    lines = [
        f"Studied period only. {found['compared']} strategies beside {found['baseline']}:"
        f" each range leaves luck {found['room']:.2%} of room."
    ]
    for row in found["rows"]:
        if not row["trial"]:
            lines.append(f"  {row['strategy']:16} not measured yet")
            continue
        train, against = row["trial"]["train"], row.get("against")
        stale = "   [old: " + " and ".join(row["stale"]) + " changed]" if row.get("stale") else ""
        if row.get("unasked") or row.get("partial"):
            # No profit and no count of trades: zero trades of an adviser nobody asked would read like a result.
            lines.append(f"  {row['strategy']:16} {WORDS[against['verdict']]}{stale}")
            continue
        line = (
            f"  {row['strategy']:16} {train['profit']:+8.2f} USDT, {train['trades']:3} trades,"
            f" worst drop {train['drawdown']:.2f}"
        )
        if row["baseline"]:
            line += "   (the baseline)"
        elif "low" in against:
            line += f"   lead {against['lead']:+.2f} ({against['low']:+.2f} to {against['high']:+.2f}): {WORDS[against['verdict']]}"
        else:
            line += f"   {WORDS[against['verdict']]}"
        lines.append(line + stale)
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--strategy", action="append", help="measure this strategy now. May be given several times")
    parser.add_argument("--all", action="store_true", help="measure every strategy now")
    parser.add_argument(
        "--agree-questions", type=adviser.questions, default=0, metavar="N",
        help="new questions to the adviser the owner agreed to pay for in this run (see okx_agent.adviser --estimate)."
        " Without it only kept answers are used",
    )  # fmt: skip
    wanted = parser.parse_args()
    # Said here and nowhere else for a measurement: whatever the environment holds, a yes is given for one run.
    adviser.budget = wanted.agree_questions
    asked = names() if wanted.all else wanted.strategy or []
    unknown = [name for name in asked if name not in names()]
    if unknown:
        print(f"STOPPED: no strategy called {', '.join(unknown)}")
        return 1
    failed = 0
    for name in asked:
        try:
            found = trial(name, say=lambda stage, name=name: print(f"STAGE {name} {stage}", flush=True))
            print(f"DONE {name}: {found['train']['trades']} trades, {found['train']['profit']:+.2f} USDT in {found['seconds']} s{_heard(found)}", flush=True)
        except (FileNotFoundError, ValueError, FreqtradeException) as error:
            failed += 1
            print(f"FAILED {name}: {error}", flush=True)
    print(report(table(prices_now())))
    return 1 if failed else 0


def _heard(found: dict) -> str:
    """What the line of a finished trial adds about the adviser. Nothing for a strategy that does not read it."""
    heard = found.get("adviser")
    if heard is None:
        return ""
    said = f"; the adviser: {heard['kept']} kept answers used, {heard['new']} new ones paid for"
    if not heard["unheard"]:
        return said
    return said + f", {heard['unheard']} questions NOT asked" + (": this is not a result" if unasked(found) else "")


def prices_now(data: Path | None = None) -> str | None:
    """The mark a trial would give the prices now. None while the candles cannot be read."""
    try:
        return evaluate._prepared(BASELINE, data)[3]
    except (FileNotFoundError, ValueError):
        return None


if __name__ == "__main__":
    sys.exit(main())
