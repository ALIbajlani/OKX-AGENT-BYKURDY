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

from okx_agent import market_data, safety
from okx_agent.analyst import WINDOW
from okx_agent.import_okx import RAW


INSTRUMENTS = RAW / "instruments.json"
INSTRUMENTS_URL = "https://www.okx.com/api/v5/public/instruments?instType=SPOT"
# An assumption, not your account's rate: a 0.10% fee plus 0.05% for slippage, each way.
COST = "0.0015"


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


def prepare(options: list[str], instruments: Path = INSTRUMENTS) -> tuple[dict, Okx]:
    """Freqtrade's settings for a backtest, and an OKX that never goes online."""
    found = safety.violations(safety.effective_config())
    if found:
        raise ValueError("; ".join(found))
    if not instruments.exists():
        raise FileNotFoundError(f"Open {INSTRUMENTS_URL} in a browser and save it as {instruments}")
    root = safety.DEFAULT_CONFIG.parent
    defaults = ["--config", str(safety.DEFAULT_CONFIG), "--userdir", str(root), "--fee", COST]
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
        run(options)
    except (FileNotFoundError, ValueError, FreqtradeException) as error:
        print(f"STOPPED: {error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
