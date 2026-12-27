"""Tries a strategy on a period it may study and on a later one kept aside, and remembers the result.

A result here says how a strategy behaved on past prices. It never says the strategy is profitable.
"""

import argparse
import hashlib
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from freqtrade.exceptions import FreqtradeException
from pandas import DataFrame, Timedelta, Timestamp

from okx_agent import backtest, journal, market_data, memory, regime, safety
from okx_agent.analyst import WINDOW
from okx_agent.risk import load_limits


TEST_SHARE = 0.3  # the last part of the data, never used to choose or tune anything
MIN_TRADES = 30  # fewer trades than this on the test period decide nothing
MIN_TRAIN, MIN_TEST = Timedelta(days=30), Timedelta(days=14)
REDRAWS, SURE = 2000, 0.95  # for the range of an average trade
BEST = 3  # a gain that rests on this many trades is not a rule
PACKAGE = Path(__file__).parent
COST = float(backtest.COST)
HOUR = Timedelta(hours=1)


def version(strategy_file: Path) -> str:
    """Changes whenever the strategy, the analyst, the risk rules or the local limits change."""
    parts = [strategy_file, PACKAGE / "analyst.py", PACKAGE / "risk.py"]
    text = b"".join(path.read_bytes() for path in parts) + repr(load_limits()).encode()
    return hashlib.sha256(text).hexdigest()[:12]


def fingerprint(candles: dict[str, DataFrame]) -> str:
    """Changes whenever any candle that was used changes, so results on other prices are not compared."""
    mark = hashlib.sha256()
    for pair in sorted(candles):
        columns = candles[pair][["date", "open", "high", "low", "close", "volume"]]
        mark.update(pair.encode() + columns.to_csv(index=False, date_format="%Y-%m-%dT%H:%M").encode())
    return mark.hexdigest()[:12]


def interval(profits: pd.Series) -> list[float] | None:
    """Where the average profit of one trade lies, 95 times in 100, if the same trades are drawn again.

    A range that reaches zero means the result can come from chance alone. The trades are drawn as if
    each stood alone. They do not, because losses come in runs, so the true range is wider than this.
    """
    if len(profits) < MIN_TRADES:
        return None
    drawn = np.random.default_rng(0).choice(profits.to_numpy(float), (REDRAWS, len(profits))).mean(axis=1)
    return [round(float(edge), 4) for edge in np.quantile(drawn, [(1 - SURE) / 2, (1 + SURE) / 2])]


def periods(candles: dict[str, DataFrame]) -> tuple[Timestamp, Timestamp, Timestamp]:
    """First tradable hour, the midnight where the test period starts, and the last hour.

    Only the newest stretch without missing hours is used: Freqtrade would fill a hole with
    invented flat candles, and a result that leans on those says nothing.
    """
    start, last = market_data.unbroken(list(candles.values()))
    first = start + WINDOW * HOUR  # the analyst needs that much past, and it must be real
    cut = (last - (last - first) * TEST_SHARE).floor("D")
    if cut - first < MIN_TRAIN or last - cut < MIN_TEST:
        raise ValueError(
            f"the candles cover too little time: {(last - first).days} days after the first"
            f" {WINDOW} hours, and at least {(MIN_TRAIN + MIN_TEST).days * 10 // 7} are needed"
        )
    return first, cut, last


def measure(
    trades: DataFrame, candles: dict[str, DataFrame], first: Timestamp, last: Timestamp, stake: float
) -> dict:
    """Results of the trades opened in a period, beside what the market itself did in it."""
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
        costs = float((bought * trades["fee_open"] + sold * trades["fee_close"]).sum())
        turnover = float((bought + sold).sum())
    enough = len(trades) >= MIN_TRADES
    return {
        "first": first.isoformat(),
        "last": last.isoformat(),
        "trades": len(trades),
        "wins": int((trades["profit_abs"] > 0).sum()) if len(trades) else 0,
        "profit": round(float(trades["profit_abs"].sum()), 4) if len(trades) else 0.0,
        "interval": interval(trades["profit_abs"]),
        "costs": round(costs, 4),
        # The cost a side at which these same trades end at nothing. Below zero: they lose even for free.
        "breakeven": round((float(trades["profit_abs"].sum()) + costs) / turnover, 6) if turnover else None,
        "without_best": round(float(trades["profit_abs"].sort_values().iloc[:-BEST].sum()), 4) if enough else None,
        "drawdown": round(float((running.cummax().clip(lower=0) - running).max()), 4) if len(trades) else 0.0,
        "hold": round(sum(stake * (f["close"].iloc[-1] / f["open"].iloc[0] - 1) for f in inside.values()), 4),
        "market": {name: round(count / hours, 4) for name, count in market.items()},
        "by_condition": by_condition,
    }


def verdict(train: dict, test: dict) -> str:
    if test["trades"] < MIN_TRADES:
        return "too_few_trades"
    if test["profit"] <= 0:
        return "good_only_on_seen" if train["profit"] > 0 else "fails"
    if train["profit"] <= 0:
        return "inconsistent"
    return "candidate" if test["interval"][0] > 0 else "may_be_chance"


def run(
    strategy: str, change: str, parent: int | None = None, *,
    data: Path | None = None, instruments: Path = backtest.INSTRUMENTS,
) -> dict:  # fmt: skip
    before = memory.experiments().get(parent)
    if parent is not None and before is None:
        raise ValueError(f"there is no experiment {parent} to compare with")
    limits, candles = load_limits(), local_candles(data)
    first, cut, last = periods(candles)
    # Older candles lie beyond a hole and must not colour the market conditions either.
    candles = {
        pair: frame[frame["date"] >= first - WINDOW * HOUR].reset_index(drop=True)
        for pair, frame in candles.items()
    }
    strategy_file = safety.DEFAULT_CONFIG.parent / "strategies" / f"{strategy}.py"
    results = []
    journal.label = "experiment"
    try:
        for start, end in ((first, cut - HOUR), (cut, last)):
            # Freqtrade reads "from this second up to that second".
            window = f"{int(start.timestamp())}-{int((end + HOUR).timestamp())}"
            options = ["--strategy", strategy, "--timerange", window, "--export", "none", "--cache", "none"]
            options += ["--datadir", str(data)] if data else []
            done = backtest.run(options, instruments)
            trades = done.all_bt_content[strategy]["results"]
            results.append(measure(trades, candles, start, end, limits.max_stake))
    finally:
        journal.label = None
    train, test = results
    return memory.record(
        strategy, version(strategy_file), fingerprint(candles), change, train, test, verdict(train, test), parent
    )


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
            edge = part["breakeven"]
            lines.append(
                f"          costs paid {part['costs']:.2f} USDT; the result is zero at {edge:.2%} a side"
                + (
                    " (it loses before any cost)" if edge <= 0
                    else f" (assumed {COST:.2%}); at twice the assumed cost it loses" if COST < edge < 2 * COST
                    else f" (assumed {COST:.2%})"
                )
            )  # fmt: skip
        if part.get("without_best") is not None:
            lines.append(f"          without its {BEST} best trades: {part['without_best']:+.2f} USDT")
        for condition, result in sorted(part["by_condition"].items()):
            share = part["market"].get(condition, 0)
            lines.append(
                f"          {condition:12} {result['trades']:3} trades {result['profit']:+7.2f} USDT"
                f"   (the market was like this {share:.0%} of the time)"
            )
    lines.append("  " + WORDS[found["verdict"]])
    if found["test_uses"]:
        lines.append(
            f"  This test period had already judged {found['test_uses']} other versions."
            " The more often it is used to choose between ideas, the less a good result on it means."
        )
    if before and before["data"] == found["data"]:
        lines.append(
            f"  Against experiment {before['id']} on the test period:"
            f" {found['test']['profit'] - before['test']['profit']:+.2f} USDT,"
            f" {found['test']['trades'] - before['test']['trades']:+d} trades."
        )
    elif before:
        lines.append(
            f"  Experiment {before['id']} was measured on other prices, or before prices were recorded,"
            " so the two results cannot be compared. Measure its strategy again on these prices first."
        )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--strategy", default="AgentStrategy")
    parser.add_argument("--change", default="unchanged", help="what is different from the parent, and why")
    parser.add_argument("--parent", type=int, help="number of the experiment this one changes")
    parser.add_argument("--list", action="store_true", help="show the experiments so far and run nothing")
    wanted = parser.parse_args()
    if wanted.list:
        for found in memory.experiments().values():
            print(report(found), end="\n\n")
        return 0
    try:
        found = run(wanted.strategy, wanted.change, wanted.parent)
    except (FileNotFoundError, ValueError, FreqtradeException) as error:
        print(f"STOPPED: {error}")
        return 1
    print(report(found, memory.experiments().get(found["parent"])))
    print("\n".join(unused(local_candles())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
