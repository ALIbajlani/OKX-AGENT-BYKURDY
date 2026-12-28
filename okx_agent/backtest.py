"""Runs a Freqtrade backtest on local OKX data, without any network connection.

Freqtrade normally downloads the exchange's market list first. Here it is read from
OKX's own public answer, saved as user_data/data/okx_raw/instruments.json.
"""

import json
import sys
from pathlib import Path

from freqtrade.commands import Arguments
from freqtrade.configuration import TimeRange
from freqtrade.commands.optimize_commands import setup_optimize_configuration
from freqtrade.enums import RunMode
from freqtrade.exceptions import FreqtradeException
from freqtrade.exchange import Okx
from freqtrade.optimize.backtesting import Backtesting
from freqtrade.util import dt_ts
from pandas import DataFrame, Series, Timestamp

from okx_agent import journal, market_data, safety
from okx_agent.analyst import WINDOW
from okx_agent.import_okx import RAW


INSTRUMENTS = RAW / "instruments.json"
INSTRUMENTS_URL = "https://www.okx.com/api/v5/public/instruments?instType=SPOT"
# An assumption, not your account's rate: 0.15% of every purchase and of every sale.
COST = "0.0015"
# On top of it, every fill is taken to be worse than the simulated price by this share of the price
# range of its hour: little in a quiet hour, much in a violent one. Also an assumption.
SLIP = 0.05
# The one way past the line of the kept-aside period from this command. It is written down as an incident every time.
BEYOND = "--beyond-the-line"


class OfflineOkx(Okx):
    instruments = INSTRUMENTS

    def reload_markets(self, force: bool = False, *, load_leverage_tiers: bool = True) -> None:
        if self._markets:
            return
        listed = json.loads(self.instruments.read_text(encoding="utf-8"))["data"]
        for api in (self._api, self._api_async):
            api.set_markets(api.parse_markets(listed))
        self._markets = self._api.markets
        self._last_markets_refresh = dt_ts()


def slippage(trades: DataFrame, candles: dict[str, DataFrame]) -> Series:
    """USDT each trade loses to worse fills than the simulation gave it, when buying and when selling."""
    if not len(trades):
        return Series(0.0, index=trades.index)
    ranges = {pair: ((f["high"] - f["low"]) / f["open"]).set_axis(f["date"]) for pair, f in candles.items()}
    lost = []
    for trade in trades.itertuples():
        hours = ranges[trade.pair]
        # An hour that is not among the candles is taken to be a usual one.
        bought, sold = (float(hours.get(at.floor("h"), hours.median())) for at in (trade.open_date, trade.close_date))
        lost.append(SLIP * trade.amount * (trade.open_rate * bought + trade.close_rate * sold))
    return Series(lost, index=trades.index)


def prepare(options: list[str], instruments: Path = INSTRUMENTS) -> tuple[dict, Okx]:
    """Freqtrade's settings for a backtest, and an OKX that never goes online."""
    found = safety.violations(safety.effective_config())
    if found:
        raise ValueError("; ".join(found))
    if not instruments.exists():
        raise FileNotFoundError(f"Open {INSTRUMENTS_URL} in a browser and save it as {instruments}")
    root = safety.DEFAULT_CONFIG.parent
    # Freqtrade would hand back a saved result while the strategy file and the configuration are the same.
    # It does not know the gate, the risk limits or the analysts, so after a change to those the saved result
    # is the old one, and nothing reaches the journal. Every run is therefore a real run.
    defaults = ["--config", str(safety.DEFAULT_CONFIG), "--userdir", str(root), "--fee", COST, "--cache", "none"]
    args = Arguments(["backtesting", *defaults, *options]).get_parsed_arg()
    config = setup_optimize_configuration(args, RunMode.BACKTEST)
    return config, type("Okx", (OfflineOkx,), {"instruments": instruments})(config)


def run(options: list[str], instruments: Path = INSTRUMENTS) -> Backtesting:
    backtesting = Backtesting(*prepare(options, instruments))
    backtesting.start()
    return backtesting


def line(candles: list[DataFrame] | None = None) -> Timestamp | None:
    """The midnight at which the kept-aside period begins: the written one, else the one the candles give.

    None only when neither can say. A file that is there and cannot be read raises: a line that
    cannot be read is not a missing line.
    """
    from okx_agent import evaluate  # here and not above: evaluate builds on this module

    written = evaluate.kept_from()
    if written is not None or not candles:
        return written
    try:
        return evaluate.periods({str(place): frame for place, frame in enumerate(candles)})[1]
    except ValueError:  # too few candles to have two periods at all
        return None


def within(options: list[str], cut: Timestamp | None, strategy: str = "") -> list[str]:
    """The options with the time range ending where the kept-aside period begins.

    A plain backtest that ran past the line would show how a strategy did on the prices that are
    opened once for an idea, without that being counted as a look. So it stops there, unless the
    explicit option says otherwise, and then the crossing is written down as an incident.
    """
    options = list(options)
    beyond = BEYOND in options
    options = [option for option in options if option != BEYOND]
    # Freqtrade also takes a shortened name, and of two ranges the last: here one range, under its whole name.
    named = [place for place, option in enumerate(options) if _ranged(option)]
    if len(named) > 1:
        raise ValueError("the time range was given more than once. Give --timerange once")
    at = named[0] if named else None
    if at is not None:
        options[at] = "--timerange" + options[at][len(options[at].split("=")[0]):]
        if "=" not in options[at] and at + 1 >= len(options):
            raise ValueError("--timerange needs a range after it, such as 20250101-20250401")
    if cut is None:
        return options
    if at is None:  # no range at all means every candle there is, and so the kept-aside ones too
        if beyond:
            _crossed(strategy, cut, "every candle there is")
            return options
        print(_stops(cut))
        return [*options, "--timerange", f"-{int(cut.timestamp())}"]
    joined = "=" in options[at]
    text = options[at].split("=", 1)[1] if joined else options[at + 1]
    asked = TimeRange.parse_timerange(text)
    end, edge = asked.stopts or None, int(cut.timestamp())
    if end is not None and end <= edge:
        return options
    if beyond:
        _crossed(strategy, cut, text)
        return options
    if asked.startts and asked.startts >= edge:
        raise ValueError(
            f"the time range {text} lies in the kept-aside period, which begins on {cut:%Y-%m-%d}. A backtest stops"
            f" at that line. An idea is judged on it once, with scripts\\evaluate.ps1 --judge. To cross the line"
            f" all the same, add {BEYOND}: it is written down as an incident"
        )
    kept = f"{asked.startts or ''}-{edge}"
    print(_stops(cut))
    if joined:
        options[at] = f"--timerange={kept}"
    else:
        options[at + 1] = kept
    return options


def _ranged(option: str) -> bool:
    """Whether an option is `--timerange`, whole or shortened as Freqtrade's reader accepts it."""
    name = option.split("=")[0]
    return len(name) >= len("--timer") and "--timerange".startswith(name)


def _stops(cut: Timestamp) -> str:
    return (
        f"The backtest stops at {cut:%Y-%m-%d}, where the kept-aside period begins. To cross that line add"
        f" {BEYOND}: it is written down as an incident."
    )


def _crossed(strategy: str, cut: Timestamp, asked: str) -> None:
    what = f"{strategy or 'a backtest'} was run past the line of the kept-aside period ({cut:%Y-%m-%d}) with {BEYOND}: {asked}"
    journal.incident("kept-aside line", what)
    print(f"PAST THE LINE: {what}. This is recorded as an incident. The page hides the results of those hours.")


def main() -> int:
    options = sys.argv[1:] or ["--strategy", "EmaCrossDemo"]
    try:
        strategy = options[options.index("--strategy") + 1] if "--strategy" in options[:-1] else ""
        folder = Path(options[options.index("--datadir") + 1]) if "--datadir" in options else None
        pairs = safety.effective_config()["exchange"]["pair_whitelist"]
        local = market_data.LocalOkxCandles(folder) if folder else market_data.LocalOkxCandles()
        if not any(option.split("=")[0] == "--timerange" for option in options) and folder is None:
            # Freqtrade fills missing hours with invented flat candles, so stay clear of them.
            start, last = market_data.unbroken([local.candles(pair, "1h") for pair in pairs])
            first = start + WINDOW * market_data.HOUR
            options += ["--timerange", f"{int(first.timestamp())}-{int(last.timestamp()) + 3600}"]
            print(f"Using the newest stretch without missing hours: {first:%Y-%m-%d} to {last:%Y-%m-%d}")
        try:
            frames = [local.candles(pair, "1h") for pair in pairs]
        except FileNotFoundError:
            frames = []  # Freqtrade says which candles are missing
        options = within(options, line(frames), strategy)
        done = run(options)
        candles = {pair: local.candles(pair, "1h") for pair in done.config["exchange"]["pair_whitelist"]}
        for name, content in done.all_bt_content.items():
            trades = content["results"]
            lost = float(slippage(trades, candles).sum())
            print(
                f"{name}: the table above counts fees only. With {lost:.2f} USDT of slippage"
                f" ({SLIP:.0%} of the price range of each hour bought or sold in) the result is"
                f" {float(trades['profit_abs'].sum()) - lost:+.2f} USDT."
            )
    except (FileNotFoundError, ValueError, FreqtradeException) as error:
        print(f"STOPPED: {error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
