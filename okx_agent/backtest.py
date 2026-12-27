"""Runs a Freqtrade backtest on local OKX data, without any network connection.

Freqtrade normally downloads the exchange's market list first. Here it is read from
OKX's own public answer, saved as user_data/data/okx_raw/instruments.json.
"""

import json
import sys
from pathlib import Path

from freqtrade.commands import Arguments
from freqtrade.commands.optimize_commands import setup_optimize_configuration
from freqtrade.enums import RunMode
from freqtrade.exceptions import FreqtradeException
from freqtrade.exchange import Okx
from freqtrade.optimize.backtesting import Backtesting
from freqtrade.util import dt_ts
from pandas import DataFrame, Series

from okx_agent import market_data, safety
from okx_agent.analyst import WINDOW
from okx_agent.import_okx import RAW


INSTRUMENTS = RAW / "instruments.json"
INSTRUMENTS_URL = "https://www.okx.com/api/v5/public/instruments?instType=SPOT"
# An assumption, not your account's rate: 0.15% of every purchase and of every sale.
COST = "0.0015"
# On top of it, every fill is taken to be worse than the simulated price by this share of the price
# range of its hour: little in a quiet hour, much in a violent one. Also an assumption.
SLIP = 0.05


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


def main() -> int:
    options = sys.argv[1:] or ["--strategy", "EmaCrossDemo"]
    try:
        if "--timerange" not in options and "--datadir" not in options:
            # Freqtrade fills missing hours with invented flat candles, so stay clear of them.
            pairs = safety.effective_config()["exchange"]["pair_whitelist"]
            local = market_data.LocalOkxCandles()
            start, last = market_data.unbroken([local.candles(pair, "1h") for pair in pairs])
            first = start + WINDOW * market_data.HOUR
            options += ["--timerange", f"{int(first.timestamp())}-{int(last.timestamp()) + 3600}"]
            print(f"Using the newest stretch without missing hours: {first:%Y-%m-%d} to {last:%Y-%m-%d}")
        done = run(options)
        folder = Path(options[options.index("--datadir") + 1]) if "--datadir" in options else None
        local = market_data.LocalOkxCandles(folder) if folder else market_data.LocalOkxCandles()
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
