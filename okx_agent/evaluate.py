"""Studies a strategy on the prices it may learn from, and judges it once on a later period kept aside.

Any number of ideas may be studied. The kept-aside period is opened for an idea only after it gained
where it could study, and only once. Every further idea judged on it needs a clearer gain to count.

A result here says how a strategy behaved on past prices. It never says the strategy is profitable.
"""

import argparse
import hashlib
import json
import re
import sys
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pandas as pd
from freqtrade.exceptions import FreqtradeException
from pandas import DataFrame, Timedelta, Timestamp

from okx_agent import backtest, basis, funding, journal, lookahead, market_data, memory, regime, safety
from okx_agent.analyst import WINDOW
from okx_agent.risk import load_limits


TEST_SHARE = 0.3  # the last part of the data, never used to choose or tune anything
MIN_TRADES = 30  # fewer trades than this on the test period decide nothing
MIN_TRAIN, MIN_TEST = Timedelta(days=30), Timedelta(days=14)
REDRAWS = 20000  # for the range of an average trade
BEST = 3  # a gain that rests on this many trades is not a rule
PARTS = 4  # a period is cut into this many equal stretches, to see whether a result holds through time
PACKAGE = Path(__file__).parent
# What every strategy's result rests on beside its own file: who proposes and who decides, how the market
# is named, what a trade is taken to cost (backtest.py), and the readers of what is not a candle.
SHARED = ("analyst.py", "risk.py", "gated.py", "regime.py", "backtest.py", "funding.py", "basis.py", "adviser.py")
COST = float(backtest.COST)
HOUR = Timedelta(hours=1)
# Where the kept-aside period begins, once it is written down. Without the file the line is worked out
# from the candles, and then every new month and every older one would move it across prices that
# were studied or kept aside before.
KEPT = safety.DEFAULT_CONFIG.parent / "kept_aside.json"


def version(strategy_file: Path) -> str:
    """Changes whenever the strategy, one it builds on, the gate, the analyst, the market labels, the assumed
    costs, a reader of funding, of swap prices or of the adviser, the limits or the configuration change."""
    parts = [*_sources(strategy_file), *(PACKAGE / name for name in SHARED)]
    text = b"".join(path.read_bytes() for path in parts) + repr(load_limits()).encode() + _settings()
    return hashlib.sha256(text).hexdigest()[:12]


def _settings() -> bytes:
    """What the configuration says about trading. A reformatted file is the same configuration."""
    try:
        config = json.loads(safety.DEFAULT_CONFIG.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return b""
    return json.dumps(config, sort_keys=True).encode()


def _sources(strategy_file: Path) -> list[Path]:
    """The strategy file, then every strategy file beside it that it imports, directly or not."""
    found, text = [strategy_file], strategy_file.read_text(encoding="utf-8")
    for other in sorted(strategy_file.parent.glob("*.py")):
        if other != strategy_file and re.search(rf"^\s*(from|import)\s+{other.stem}\b", text, re.MULTILINE):
            found += [path for path in _sources(other) if path not in found]
    return found


def fingerprint(candles: dict[str, DataFrame]) -> str:
    """Changes whenever any candle that was used changes, so results on other prices are not compared."""
    mark = hashlib.sha256()
    for pair in sorted(candles):
        columns = candles[pair][["date", "open", "high", "low", "close", "volume"]]
        mark.update(pair.encode() + columns.to_csv(index=False, date_format="%Y-%m-%dT%H:%M").encode())
    return mark.hexdigest()[:12]


def sources(candles: dict[str, DataFrame]) -> str:
    """The mark of everything a result was measured on: the candles, and what analysts read beside them.

    Funding rates and swap prices come from other files than the candles. While none are there for
    these pairs the mark is the candles' own, so a project without them is marked as before.
    """
    since = min(frame["date"].iloc[0] for frame in candles.values())
    beside = [
        {pair: found[found.index >= since] for pair in candles if len(found := load(pair))}
        for load in (funding.load, basis.load)
    ]
    if not any(beside):
        return fingerprint(candles)
    marks = fingerprint(candles) + "".join(funding.fingerprint(found) for found in beside)
    return hashlib.sha256(marks.encode()).hexdigest()[:12]


def interval(profits: pd.Series) -> list[float] | None:
    """Where the average profit of one trade lies, 95 times in 100, if the same trades are drawn again.

    A range that reaches zero means the result can come from chance alone. The trades are drawn as if
    each stood alone. They do not, because losses come in runs, so the true range is wider than this.
    """
    if len(profits) < MIN_TRADES:
        return None
    edges = np.quantile(_redrawn(profits), [memory.ALLOWED / 2, 1 - memory.ALLOWED / 2])
    return [round(float(edge), 4) for edge in edges]


def bar(profits: pd.Series, look: int) -> float | None:
    """The least an average trade is worth, once luck is given only the room left at this look.

    At the first look it is the low end of the usual range. At every later look at the same
    kept-aside period it lies lower, so an idea judged after many others needs a clearer gain.
    """
    if len(profits) < MIN_TRADES:
        return None
    return round(float(np.quantile(_redrawn(profits), memory.chance(look))), 4)


def _redrawn(profits: pd.Series) -> np.ndarray:
    """The average profit of the same trades drawn again, many times over. Always the same draws."""
    values, random = profits.to_numpy(float), np.random.default_rng(0)
    return np.concatenate([random.choice(values, (REDRAWS // 10, len(values))).mean(axis=1) for _ in range(10)])


def periods(candles: dict[str, DataFrame]) -> tuple[Timestamp, Timestamp, Timestamp]:
    """First tradable hour, the midnight where the test period starts, and the last hour.

    Only the newest stretch without missing hours is used: Freqtrade would fill a hole with
    invented flat candles, and a result that leans on those says nothing.
    """
    start, last = market_data.unbroken(list(candles.values()))
    first = start + WINDOW * HOUR  # the analyst needs that much past, and it must be real
    cut = kept_from() or (last - (last - first) * TEST_SHARE).floor("D")
    if cut - first < MIN_TRAIN or last - cut < MIN_TEST:
        raise ValueError(
            f"the candles cover too little time: {(last - first).days} days after the first"
            f" {WINDOW} hours, and at least {(MIN_TRAIN + MIN_TEST).days * 10 // 7} are needed"
        )
    return first, cut, last


def kept_from() -> Timestamp | None:
    """The midnight at which the kept-aside period begins, when user_data/kept_aside.json writes it down."""
    if not KEPT.exists():
        return None
    try:
        cut = Timestamp(json.loads(KEPT.read_text(encoding="utf-8"))["from"])
    except (ValueError, KeyError, TypeError) as error:
        raise ValueError(f"{KEPT.name} does not say where the kept-aside period begins: {error!r}") from None
    cut = cut.tz_localize("UTC") if cut.tzinfo is None else cut.tz_convert("UTC")
    if cut != cut.floor("D"):
        raise ValueError(f"{KEPT.name}: the kept-aside period begins at a midnight (UTC), not at {cut}")
    return cut


def measure(
    trades: DataFrame, candles: dict[str, DataFrame], first: Timestamp, last: Timestamp, stake: float
) -> dict:
    """Results of the trades opened in a period, after fees and slippage, beside what the market itself did in it."""
    slipped = backtest.slippage(trades, candles)
    trades = trades.assign(profit_abs=trades["profit_abs"] - slipped)  # Freqtrade took the fees off already
    conditions = {pair: regime.label(frame).set_axis(frame["date"]) for pair, frame in candles.items()}
    inside = {p: f[(f["date"] >= first) & (f["date"] <= last)] for p, f in candles.items()}
    hours = sum(len(frame) for frame in inside.values())
    market = pd.concat([conditions[p].loc[f["date"]] for p, f in inside.items()]).value_counts()
    by_condition: dict[str, dict] = {}
    for trade in trades.itertuples():
        # The decision was made on the candle before the one the trade opened in.
        name = conditions[trade.pair].get(trade.open_date - HOUR, "unknown")
        entry = by_condition.setdefault(name, {"trades": 0, "profit": 0.0})
        entry["trades"] += 1
        entry["profit"] = round(entry["profit"] + trade.profit_abs, 4)
    running = trades.sort_values("close_date")["profit_abs"].cumsum() if len(trades) else None
    costs = turnover = 0.0
    if len(trades):
        bought, sold = trades["amount"] * trades["open_rate"], trades["amount"] * trades["close_rate"]
        costs = float((bought * trades["fee_open"] + sold * trades["fee_close"]).sum() + slipped.sum())
        turnover = float((bought + sold).sum())
    enough = len(trades) >= MIN_TRADES
    gains, losses = (float(trades.loc[side, "profit_abs"].sum()) for side in (trades["profit_abs"] > 0, trades["profit_abs"] < 0))
    return {
        "first": first.isoformat(),
        "last": last.isoformat(),
        "trades": len(trades),
        "wins": int((trades["profit_abs"] > 0).sum()) if len(trades) else 0,
        "profit": round(float(trades["profit_abs"].sum()), 4) if len(trades) else 0.0,
        "interval": interval(trades["profit_abs"]),
        "costs": round(costs, 4),
        "slippage": round(float(slipped.sum()), 4),
        "paid": round(costs / turnover, 6) if turnover else None,  # fees and slippage, a side
        "expectancy": round(float(trades["profit_abs"].mean()), 4) if len(trades) else None,
        "profit_factor": round(gains / -losses, 3) if losses < 0 else None,  # gains for every USDT lost
        # The cost a side at which these same trades end at nothing. Below zero: they lose even for free.
        "breakeven": round((float(trades["profit_abs"].sum()) + costs) / turnover, 6) if turnover else None,
        "without_best": round(float(trades["profit_abs"].sort_values().iloc[:-BEST].sum()), 4) if enough else None,
        "parts": through_time(trades, first, last),
        "drawdown": round(float((running.cummax().clip(lower=0) - running).max()), 4) if len(trades) else 0.0,
        "hold": round(sum(stake * (f["close"].iloc[-1] / f["open"].iloc[0] - 1) for f in inside.values()), 4),
        "market": {name: round(count / hours, 4) for name, count in market.items()},
        "by_condition": by_condition,
    }


def through_time(trades: DataFrame, first: Timestamp, last: Timestamp) -> list[dict]:
    """The same result cut into equal stretches of time, by the hour each trade opened in."""
    span = (last + HOUR - first) / PARTS
    found = [{"first": (first + span * k).floor("h").isoformat(), "trades": 0, "profit": 0.0} for k in range(PARTS)]
    for trade in trades.itertuples():
        part = found[min(max(int((trade.open_date - first) / span), 0), PARTS - 1)]
        part["trades"] += 1
        part["profit"] = round(part["profit"] + trade.profit_abs, 4)
    return found


def studied(train: dict) -> str:
    """Whether an idea earned a look at the kept-aside period, before it is checked for looking ahead."""
    if train["trades"] < MIN_TRADES:
        return "few_studied"
    return "may_look" if train["profit"] > 0 else "fails_studied"


def verdict(train: dict, test: dict) -> str:
    if test["trades"] < MIN_TRADES:
        return "too_few_trades"
    if test["profit"] <= 0:
        return "good_only_on_seen" if train["profit"] > 0 else "fails"
    if train["profit"] <= 0:
        return "inconsistent"
    return "candidate" if test["bar"] > 0 else "may_be_chance"


def run(
    strategy: str, change: str, parent: int | None = None, *,
    data: Path | None = None, instruments: Path = backtest.INSTRUMENTS,
) -> dict:  # fmt: skip
    """Studies an idea on the period that may be studied. The period kept aside stays closed."""
    if parent is not None and parent not in memory.experiments():
        raise ValueError(f"there is no experiment {parent} to compare with")
    candles, (first, cut, last), code, prices = _prepared(strategy, data)
    trades = _trades(strategy, first, cut - HOUR, data, instruments)
    train = measure(trades, candles, first, cut - HOUR, load_limits().max_stake)
    found = studied(train)
    if found == "may_look":
        # A strategy that reads later candles gains on any past prices, so it must not earn a look.
        # The check runs on the newest days and says only whether signals change, never how trades ended.
        for days in (lookahead.DAYS, (last - cut).days):
            seen = lookahead.check(strategy, days=days, data=data, instruments=instruments)
            if seen["enough"]:
                break
        found = "unchecked" if not seen["enough"] else "looks_ahead" if seen["looks_ahead"] else found
    kept = {"first": cut.isoformat(), "last": last.isoformat()}
    return memory.record(strategy, code, prices, change, train, kept, found, parent)


def judge(
    number: int, *, data: Path | None = None, instruments: Path = backtest.INSTRUMENTS,
    confirm: Callable[[dict, int], bool] | None = None,
) -> dict:  # fmt: skip
    """Opens the kept-aside period for one studied idea. It happens once, and the result stands.

    `confirm` is asked last, when nothing else stands in the way, with the experiment and the number
    of the look. Unless it answers yes, nothing is opened and nothing is written.
    """
    found = memory.experiments().get(number)
    if found is None:
        raise ValueError(f"there is no experiment {number}")
    if memory.judged(found):
        raise ValueError(f"experiment {number} has already been judged, and its result stands")
    if memory.opened(found):
        raise ValueError(
            f"the kept-aside period was opened for experiment {number} on {found['test']['opened'][:10]}, and the"
            " look was cut short. It was a look all the same. Study the idea again to judge it"
        )
    if found["verdict"] != "may_look":
        raise ValueError(
            f"experiment {number} has not earned a look at the kept-aside period. {WORDS[found['verdict']]}"
        )
    strategy = found["strategy"]
    candles, (_, cut, last), code, prices = _prepared(strategy, data)
    if code != found["version"]:
        raise ValueError(
            f"{strategy}, the analyst, the risk rules or the limits changed after experiment {number}"
            " studied them. Study the code as it is now first"
        )
    if prices != found["data"]:
        raise ValueError(f"the prices changed after experiment {number}. Study the idea on these prices first")
    for other in memory.experiments().values():
        if memory.judged(other) and (other["version"], other["data"]) == (code, prices):
            raise ValueError(
                f"experiment {other['id']} already judged this same code on these same prices,"
                " and its result stands"
            )
    look = memory.looks(found["test"]["first"], found["test"]["last"], code) + 1
    if confirm is not None and not confirm(found, look):
        raise ValueError(f"not confirmed. The kept-aside period stays closed for experiment {number}")
    # Written down before a single price of the period is read: a look that is cut short was a look.
    memory.opening(number)
    trades = _trades(strategy, cut, last, data, instruments)
    test = measure(trades, candles, cut, last, load_limits().max_stake)
    # After slippage, as every other number of the result: a bar from the profits before it lies too high.
    slipped = trades["profit_abs"] - backtest.slippage(trades, candles)
    test |= {"bar": bar(slipped, look), "chance": memory.chance(look)}
    return memory.judge(number, test, verdict(found["train"], test))


def _prepared(strategy: str, data: Path | None) -> tuple[dict[str, DataFrame], tuple, str, str]:
    """The candles that count, the three dates that divide them, and the marks of the code and the prices."""
    candles = local_candles(data)
    first, cut, last = periods(candles)
    # Older candles lie beyond a hole and must not colour the market conditions either.
    candles = {
        pair: frame[frame["date"] >= first - WINDOW * HOUR].reset_index(drop=True)
        for pair, frame in candles.items()
    }
    strategy_file = safety.DEFAULT_CONFIG.parent / "strategies" / f"{strategy}.py"
    return candles, (first, cut, last), version(strategy_file), sources(candles)


def _trades(
    strategy: str, start: Timestamp, end: Timestamp, data: Path | None, instruments: Path, label: str = "experiment"
) -> DataFrame:
    """The simulated trades of one period, decided on nothing outside it. `label` names the run in the journal."""
    # Freqtrade reads "from this second up to that second".
    window = f"{int(start.timestamp())}-{int((end + HOUR).timestamp())}"
    options = ["--strategy", strategy, "--timerange", window, "--export", "none", "--cache", "none"]
    options += ["--datadir", str(data)] if data else []
    journal.label = label
    try:
        return backtest.run(options, instruments).all_bt_content[strategy]["results"]
    finally:
        journal.label = None


def local_candles(data: Path | None = None) -> dict[str, DataFrame]:
    market = market_data.LocalOkxCandles(data or market_data.OKX_DATA)
    return {pair: market.candles(pair, "1h") for pair in load_limits().pairs}


def unused(candles: dict[str, DataFrame]) -> list[str]:
    """Says which older candles were left out, and which missing hours caused it."""
    start, _ = market_data.unbroken(list(candles.values()))
    holes = [
        f"{pair} has no candles from {first:%Y-%m-%d %H:%M} to {last:%Y-%m-%d %H:%M}"
        for pair, frame in candles.items()
        for first, last in market_data.gaps(frame)
    ]
    if not holes:
        return []
    return [f"Candles before {start:%Y-%m-%d %H:%M} were not used, because of missing hours:", *holes]


WORDS = {
    "too_few_trades": f"NOT ENOUGH EVIDENCE: fewer than {MIN_TRADES} trades on the test period.",
    "fails": "FAILS: it lost on the prices it could study and on the ones kept aside.",
    "good_only_on_seen": "FAILS ON NEW PRICES: it gained only on the period it could study.",
    "inconsistent": "INCONSISTENT: it gained on the test period but lost on the one before.",
    "may_be_chance": "MAY BE CHANCE: it gained on both periods, but the average trade on the test period"
    " cannot be told apart from zero.",
    "few_studied": f"NOT ENOUGH EVIDENCE: fewer than {MIN_TRADES} trades on the period it could study."
    " The kept-aside period stays closed for it.",
    "fails_studied": "FAILS: it lost on the period it could study. The kept-aside period stays closed for it.",
    "looks_ahead": "LOOKS AHEAD: it gained on the period it could study, but it reads candles it could not"
    " have had yet. The kept-aside period stays closed for it.",
    "unchecked": "NOT CHECKED: it gained on the period it could study, but it trades too rarely in the newest"
    " months to check that it does not look ahead. The kept-aside period stays closed for it.",
    "may_look": "MAY BE JUDGED: it gained on the period it could study and does not look ahead. That proves"
    " nothing yet. The kept-aside period decides, and it is opened for an idea once.",
    "candidate": "CANDIDATE for paper trading: it gained on both periods, beyond what chance explains."
    " This is not proof of profit.",
}


def report(found: dict, before: dict | None = None) -> str:
    lines = [
        f"Experiment {found['id']}: {found['strategy']} (version {found['version']},"
        f" prices {found['data'] or 'not recorded'}): {found['change']}"
    ]
    for name in ("train", "test"):
        part = found[name]
        if "trades" not in part:
            state = "opened, and the look was cut short" if "opened" in part else "kept aside and still closed"
            lines.append(f"  {name:5} {part['first'][:10]} to {part['last'][:10]}: {state}")
            continue
        lines.append(
            f"  {name:5} {part['first'][:10]} to {part['last'][:10]}: {part['trades']} trades,"
            f" {part['wins']} won, {part['profit']:+.2f} USDT, worst drop {part['drawdown']:.2f},"
            f" holding instead {part['hold']:+.2f}"
        )
        edges = part.get("interval")
        lines.append(
            f"          an average trade lies between {edges[0]:+.2f} and {edges[1]:+.2f} USDT"
            if edges
            else f"          too few trades to give a range for an average trade (under {MIN_TRADES})"
        )
        if part.get("breakeven") is not None:
            edge, paid = part["breakeven"], part.get("paid") or COST
            slip = f", {part['slippage']:.2f} of them to slippage" if "slippage" in part else ", slippage not counted"
            lines.append(
                f"          costs paid {part['costs']:.2f} USDT{slip}; the result is zero at {edge:.2%} a side"
                + (
                    " (it loses before any cost)" if edge <= 0
                    else f" (it paid {paid:.2%}); at twice that cost it loses" if paid < edge < 2 * paid
                    else f" (it paid {paid:.2%})"
                )
            )  # fmt: skip
        if part.get("expectancy") is not None:
            factor = part["profit_factor"]
            lines.append(
                f"          a trade is worth {part['expectancy']:+.2f} USDT on average"
                + (f"; it gained {factor:.2f} USDT for every USDT it lost" if factor is not None else "; it never lost")
            )
        if part.get("without_best") is not None:
            lines.append(f"          without its {BEST} best trades: {part['without_best']:+.2f} USDT")
        if part.get("parts") and part["trades"]:
            gained = sum(piece["profit"] > 0 for piece in part["parts"])
            lines.append(
                f"          in {len(part['parts'])} equal stretches of time: "
                + ", ".join(f"{piece['profit']:+.2f} ({piece['trades']} trades)" for piece in part["parts"])
                + f". It gained in {gained} of {len(part['parts'])}"
                + (", so the gain came from only a part of the period." if part["profit"] > 0 and gained * 2 <= PARTS else ".")
            )
        for condition, result in sorted(part["by_condition"].items()):
            share = part["market"].get(condition, 0)
            lines.append(
                f"          {condition:12} {result['trades']:3} trades {result['profit']:+7.2f} USDT"
                f"   (the market was like this {share:.0%} of the time)"
            )
    lines.append("  " + WORDS[found["verdict"]])
    if "chance" in found["test"]:
        lines.append(
            f"  This was look number {found['test_uses'] + 1} at the kept-aside period: luck was given"
            f" {found['test']['chance']:.2%} of room, where the first look gets {memory.chance(1):.2%}."
            + (
                f" With that little room an average trade is worth at least {found['test']['bar']:+.2f} USDT."
                if found["test"]["bar"] is not None
                else ""
            )
        )
    elif found["test_uses"]:
        lines.append(
            f"  This test period had already judged {found['test_uses']} other versions."
            " The more often it is used to choose between ideas, the less a good result on it means."
        )
    if before and before["data"] == found["data"]:
        name = "test" if memory.judged(found) and memory.judged(before) else "train"
        if "slippage" in found[name] and "slippage" not in before[name]:
            lines.append(f"  Experiment {before['id']} was measured before slippage was counted, so it looks better than it would now.")
        lines.append(
            f"  Against experiment {before['id']} on the {name} period:"
            f" {found[name]['profit'] - before[name]['profit']:+.2f} USDT,"
            f" {found[name]['trades'] - before[name]['trades']:+d} trades."
        )
    elif before:
        lines.append(
            f"  Experiment {before['id']} was measured on other prices, or before prices were recorded,"
            " so the two results cannot be compared. Measure its strategy again on these prices first."
        )
    return "\n".join(lines)


def ahead(found: dict) -> str:
    """What opening the kept-aside period for a studied idea would take."""
    look = memory.looks(found["test"]["first"], found["test"]["last"], found["version"]) + 1
    return (
        f"  To open the kept-aside period for it:  scripts\\evaluate.ps1 --judge {found['id']}\n"
        f"  It would be look number {look} at that period, with {memory.chance(look):.2%} of room for luck"
        f" (the first look gets {memory.chance(1):.2%}). The result cannot be taken back or measured again."
    )


def asked(found: dict, look: int, read: Callable[[str], str] = input) -> bool:
    """Shows what opening the kept-aside period would spend, and opens it only for the number typed again."""
    kept = found["test"]
    print(
        f"About to open the kept-aside period, {kept['first'][:10]} to {kept['last'][:10]}.\n"
        f"  Strategy:    {found['strategy']}\n"
        f"  Experiment:  {found['id']}: {found['change']}\n"
        f"  Look number: {look} at that period\n"
        f"  Room for luck: {memory.chance(look):.2%} (the first look gets {memory.chance(1):.2%})\n"
        "It happens once. The result cannot be taken back or measured again, and every idea judged"
        " after it needs a clearer gain."
    )
    try:
        typed = read(f"Type the number of the experiment again ({found['id']}) to open it, or press Enter to leave it closed: ")
    except EOFError:  # nobody is there to answer
        return False
    return typed.strip() == str(found["id"])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--strategy", default="AgentStrategy")
    parser.add_argument("--change", default="unchanged", help="what is different from the parent, and why")
    parser.add_argument("--parent", type=int, help="number of the experiment this one changes")
    parser.add_argument("--list", action="store_true", help="show the experiments so far and run nothing")
    parser.add_argument(
        "--judge", type=int, metavar="NUMBER", help="open the kept-aside period, once, for an experiment that earned it"
    )
    from okx_agent import adviser  # here: only this door needs it, and the rest of the file reads no adviser

    parser.add_argument(
        "--agree-questions", type=adviser.questions, default=0, metavar="N",
        help="new questions to the adviser the owner agreed to pay for in this run (see okx_agent.adviser --estimate)."
        " Without it only kept answers are used",
    )  # fmt: skip
    wanted = parser.parse_args()
    adviser.budget = wanted.agree_questions
    if wanted.list:
        for found in memory.experiments().values():
            print(report(found), end="\n\n")
        return 0
    try:
        if wanted.judge is not None:
            found = judge(wanted.judge, confirm=asked)
        else:
            found = run(wanted.strategy, wanted.change, wanted.parent)
    except (FileNotFoundError, ValueError, FreqtradeException) as error:
        print(f"STOPPED: {error}")
        return 1
    print(report(found, memory.experiments().get(found["parent"])))
    if found["verdict"] == "may_look":
        print(ahead(found))
    print("\n".join(unused(local_candles())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
