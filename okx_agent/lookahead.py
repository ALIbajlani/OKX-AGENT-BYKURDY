"""Asks Freqtrade whether a strategy reads candles it could not have had yet.

A strategy that looks ahead is brilliant on past prices and useless live. Freqtrade cuts the prices
off at each trade and checks that the same signals still come out. Nothing is written to the journal.
"""

import argparse
import sys
import tempfile
from pathlib import Path

from freqtrade.exceptions import FreqtradeException
from freqtrade.optimize.analysis.lookahead import LookaheadAnalysis
from freqtrade.util import get_progress_tracker
from pandas import Timedelta

from okx_agent import backtest, journal, market_data, safety
from okx_agent.analyst import WINDOW


DAYS, TRADES, FEWEST = 45, 8, 3  # every trade checked costs two more backtests, so only the newest days that may be studied


def check(
    strategy: str, *, days: int = DAYS, trades: int = TRADES,
    data: Path | None = None, instruments: Path = backtest.INSTRUMENTS, folder: Path | None = None,
) -> dict:  # fmt: skip
    """`folder` is where the strategy file is, when it is not among the project's own."""
    pairs = safety.effective_config()["exchange"]["pair_whitelist"]
    local = market_data.LocalOkxCandles(data or market_data.OKX_DATA)
    candles = [local.candles(pair, "1h") for pair in pairs]
    start, last = market_data.unbroken(candles)
    # The check stops where the kept-aside period begins. It only asks whether signals change, never how a
    # trade ended, but the prices of that period are read by nothing before an idea is judged on them.
    cut = backtest.line(candles)
    if cut is not None:
        last = min(last, cut - market_data.HOUR)
    first = max(start + WINDOW * market_data.HOUR, last - Timedelta(days=days))
    # Freqtrade reads up to the second it is given, that second included: so one second less than the next hour,
    # or the candle that opens at the line would be read.
    options = ["--strategy", strategy, "--timerange", f"{int(first.timestamp())}-{int(last.timestamp()) + 3599}"]
    options += ["--cache", "none", "--export", "none"] + (["--datadir", str(data)] if data else [])
    options += ["--strategy-path", str(folder)] if folder else []
    config, exchange = backtest.prepare(options, instruments)
    config |= {"pairs": pairs, "minimum_trade_amount": FEWEST, "targeted_trade_amount": trades}
    analysis = LookaheadAnalysis(config, {"name": strategy})
    analysis.exchange = exchange
    kept = journal.JOURNAL
    # The strategies keep their journals open, which Windows will not delete.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
        journal.JOURNAL = Path(scratch) / "journal.sqlite"
        try:
            with get_progress_tracker() as progress:
                analysis.start(progress)
        finally:
            journal.JOURNAL = kept
    found = analysis.current_analysis
    return {
        "strategy": strategy,
        "first": first.isoformat(),
        "last": last.isoformat(),
        "signals": found.total_signals,
        "enough": found.total_signals >= FEWEST,
        "looks_ahead": bool(found.has_bias),
        "changed": {
            "entries": found.false_entry_signals,
            "exits": found.false_exit_signals,
            "columns": sorted(found.false_indicators),
        },
    }


def report(found: dict) -> str:
    span = f"{found['first'][:10]} to {found['last'][:10]}"
    if not found["enough"]:
        return f"NOT CHECKED: {found['strategy']} made only {found['signals']} trades from {span}, too few to check."
    if not found["looks_ahead"]:
        return (
            f"CLEAN: {found['signals']} trades of {found['strategy']} ({span}) come out the same"
            " when the later prices are cut off. This does not say the strategy is any good."
        )
    changed = found["changed"]
    return (
        f"LOOKS AHEAD: {found['strategy']} changes when the later prices are cut off ({span})."
        f" {changed['entries']} entries and {changed['exits']} exits of {found['signals']} differ."
        f" Columns that differ: {', '.join(changed['columns']) or 'none named'}."
        " Its results on past prices mean nothing until that is repaired."
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--strategy", default="AgentStrategy")
    parser.add_argument("--days", type=int, default=DAYS)
    parser.add_argument("--trades", type=int, default=TRADES)
    wanted = parser.parse_args()
    try:
        found = check(wanted.strategy, days=wanted.days, trades=wanted.trades)
    except (FileNotFoundError, ValueError, FreqtradeException) as error:
        print(f"STOPPED: {error}")
        return 1
    print(report(found))
    return 1 if found["looks_ahead"] else 0


if __name__ == "__main__":
    sys.exit(main())
