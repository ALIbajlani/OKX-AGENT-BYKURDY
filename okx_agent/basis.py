"""How far a coin's perpetual swap stands from the coin itself on OKX, hour by hour: the basis.

basis = the swap's closing price / the coin's closing price - 1, for the same hour.
Above zero, those betting on a rise pay more for the swap than the coin costs. It comes from another
market than the candles the analysts read. It is not independent of funding: funding is settled from
this same gap, averaged over eight hours and held within limits, so the basis says much the same, every hour.
An hour's basis is known when that hour's candle closes, as the closing price is.
Nothing here uses the network: both prices are OKX candle files that `import_okx` has already read.
Only in paper trading `load` adds the hours that `live_feed` asked from OKX, in memory.
"""

import sys
from pathlib import Path

import pandas as pd
from freqtrade.data.history import get_datahandler
from freqtrade.enums import CandleType

from okx_agent import live_feed, safety
from okx_agent.funding import fingerprint, swap
from okx_agent.import_okx import RAW
from okx_agent.market_data import OKX_DATA


def _closes(pair: str, folder: Path, market: CandleType) -> pd.Series:
    name = pair if market is CandleType.SPOT else f"{pair}:{pair.split('/')[1]}"
    # As `load_pair_history` reads them, but silent about a file that is not there: its advice is to download, which we never do.
    candles = get_datahandler(folder, "feather").ohlcv_load(
        name, "1h", candle_type=market, fill_missing=False, drop_incomplete=False, warn_no_data=False
    )
    return candles.set_index("date")["close"] if len(candles) else pd.Series(dtype=float, index=pd.DatetimeIndex([], tz="UTC"))


def stored(pair: str, folder: Path | None = None) -> pd.Series:
    """The basis of every hour that the files have of both the coin and its swap, by the hour's opening time. Empty when one is missing."""
    coin, perpetual = (_closes(pair, folder or OKX_DATA, market) for market in (CandleType.SPOT, CandleType.FUTURES))
    # Only hours that both have: a missing hour stays missing, it is never filled from its neighbours.
    return (perpetual / coin - 1).dropna().rename("basis")


def load(pair: str, folder: Path | None = None) -> pd.Series:
    """The basis of every known hour. In paper trading, also of the closed hours OKX gave after the files end."""
    found = stored(pair, folder)
    # Only a live run sees live hours: a backtest and its fingerprint rest on the files alone.
    return live_feed.joined(found, live_feed.basis(pair)) if live_feed.live else found


def lacking(pair: str, folder: Path | None = None, since: pd.Timestamp | None = None) -> pd.Series:
    """How many of the coin's hours, from `since` on, have no basis, by month (2025-03). Empty when none is missing."""
    hours = _closes(pair, folder or OKX_DATA, CandleType.SPOT).index
    hours = hours if since is None else hours[hours >= since]
    missing = hours[~hours.isin(load(pair, folder).index)]
    return pd.Series(missing.strftime("%Y-%m")).value_counts().sort_index()


def main() -> int:
    """Says what is there and what is missing. No basis is printed: most of the hours belong to the kept-aside period."""
    pairs = safety.effective_config()["exchange"]["pair_whitelist"]
    found = {pair: load(pair) for pair in pairs}
    # Hours before the youngest coin's first are never studied: the evaluation starts where every coin has candles.
    firsts = [coin.index[0] for coin in (_closes(pair, OKX_DATA, CandleType.SPOT) for pair in pairs) if len(coin)]
    since = max(firsts, default=None)
    if since is not None:
        print(f"Counted from {since:%Y-%m-%d %H:%M} UTC, the first hour that every coin has.")
    complete = True
    for pair, basis in found.items():
        months = lacking(pair, since=since)
        complete = complete and months.empty
        if basis.empty:
            print(f"  {pair}: no swap candles. Put OKX's {swap(pair)} candlestick files into {RAW}, then import")
            continue
        print(f"  {pair}: the basis of {len(basis)} hours, {basis.index[0]:%Y-%m-%d} to {basis.index[-1]:%Y-%m-%d}")
        if len(months):
            listed = ", ".join(f"{month} ({hours})" for month, hours in months.items())
            print(f"      {int(months.sum())} hours of the coin have no swap candle: {listed}")
    print(f"Fingerprint of the basis: {fingerprint(found)}")
    print("COMPLETE: every hour counted has its swap." if complete else "INCOMPLETE: some hours of the coins have no swap candle.")
    return 0 if complete else 1


if __name__ == "__main__":
    sys.exit(main())
