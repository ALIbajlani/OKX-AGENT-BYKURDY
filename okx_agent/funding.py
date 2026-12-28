"""Funding rates of OKX perpetual swaps, from the files OKX publishes: what one side of the bet pays the other.

A positive rate means that those who bet on a rise pay those who bet on a fall, so it tells how
crowded the bet on a rise is. It comes from another market than the candles: the swap, not the spot.
Every file (.csv or .zip) lists every swap on OKX, so they are boiled down once and kept beside the candles.
Nothing here uses the network. Only in paper trading `load` adds what `live_feed` asked from OKX, in memory.
"""

import hashlib
import sys
from pathlib import Path

import pandas as pd

from okx_agent import live_feed, safety
from okx_agent.import_okx import RAW
from okx_agent.market_data import OKX_DATA, LocalOkxCandles


FUNDING = OKX_DATA / "funding"
KEPT = "rates.feather"
READ = "read.txt"  # which files the kept rates came from
COLUMNS = ["instrument_name", "funding_rate", "funding_time"]
ABSURD = 0.1  # a rate beyond 10% for one settlement is a broken row, not a market


def swap(pair: str) -> str:
    """The perpetual swap that belongs to a spot pair: BTC/USDT -> BTC-USDT-SWAP."""
    return pair.replace("/", "-") + "-SWAP"


def build(raw: Path = RAW, target: Path | None = None) -> int:
    """Boils the funding files down when the set of files has changed. Says how many files it read."""
    target = target or FUNDING
    files = sorted(path for path in raw.rglob("*fundingrates-*") if path.suffix.lower() in (".csv", ".zip"))
    kept, read = target / KEPT, target / READ
    # By name, size and date together: a file taken out of an archive keeps its old date, so dates alone would miss it.
    listed = "\n".join(f"{path.relative_to(raw).as_posix()} {path.stat().st_size} {path.stat().st_mtime_ns}" for path in files)
    if not files or (kept.exists() and read.exists() and read.read_text(encoding="utf-8") == listed):
        return 0
    rows = pd.concat([pd.read_csv(path, usecols=COLUMNS) for path in files])
    rows = rows.assign(
        rate=pd.to_numeric(rows["funding_rate"], errors="coerce"),
        date=pd.to_datetime(pd.to_numeric(rows["funding_time"], errors="coerce"), unit="ms", utc=True),
    ).dropna(subset=["rate", "date"])
    rows = rows[rows["rate"].abs() < ABSURD]
    # The same settlement can be in two files: the later file's word stands.
    rows = rows.drop_duplicates(["instrument_name", "date"], keep="last").sort_values(["instrument_name", "date"])
    target.mkdir(parents=True, exist_ok=True)
    rows[["instrument_name", "date", "rate"]].reset_index(drop=True).to_feather(kept)
    read.write_text(listed, encoding="utf-8")
    return len(files)


def stored(pair: str, folder: Path | None = None) -> pd.Series:
    """Every settlement of a pair's swap that the files hold: its time, and the rate paid then. Empty when there is none."""
    kept = (folder or FUNDING) / KEPT
    if not kept.exists():
        return pd.Series(dtype=float, index=pd.DatetimeIndex([], tz="UTC"), name="rate")
    rows = pd.read_feather(kept)
    return rows[rows["instrument_name"] == swap(pair)].set_index("date")["rate"].sort_index()


def load(pair: str, folder: Path | None = None) -> pd.Series:
    """Every known settlement of a pair's swap. In paper trading, also what OKX gave for the time after the files end."""
    found = stored(pair, folder)
    # Only a live run sees live rows: a backtest and its fingerprint rest on the files alone.
    return live_feed.joined(found, live_feed.funding(pair)) if live_feed.live else found


def fingerprint(rates: dict[str, pd.Series]) -> str:
    """Changes when any rate changes. The evaluation's own fingerprint covers the candles only."""
    digest = hashlib.sha256()
    for pair in sorted(rates):
        digest.update(pair.encode() + rates[pair].index.asi8.tobytes() + rates[pair].to_numpy(dtype=float).tobytes())
    return digest.hexdigest()[:12]


def covered(rates: pd.Series, first: pd.Timestamp, last: pd.Timestamp) -> float:
    """The share of the days from `first` to `last` that have at least one settlement."""
    days = pd.date_range(first.floor("D"), last.floor("D"), freq="D")
    return float(days.isin(rates.index.floor("D")).mean()) if len(days) else 0.0


def main() -> int:
    read = build()
    print(f"Boiled down {read} funding files." if read else "No new funding files.")
    pairs = safety.effective_config()["exchange"]["pair_whitelist"]
    rates = {pair: load(pair) for pair in pairs}
    for pair, found in rates.items():
        if found.empty:
            print(f"  {pair}: no funding rates. Put OKX's allswap-fundingrates files into {RAW}")
            continue
        widest = found.index.to_series().diff().max().total_seconds() / 3600 if len(found) > 1 else 0
        missing = 1 - covered(found, found.index[0], found.index[-1])
        print(
            f"  {pair}: {len(found)} settlements, {found.index[0]:%Y-%m-%d} to {found.index[-1]:%Y-%m-%d},"
            f" widest gap {widest:.0f} hours, {missing:.0%} of the days in between have none"
        )
        try:
            candles = LocalOkxCandles().candles(pair, "1h")["date"]
        except FileNotFoundError:
            continue
        share = covered(found, candles.iloc[0], candles.iloc[-1])
        print(f"      the candles run from {candles.iloc[0]:%Y-%m-%d} to {candles.iloc[-1]:%Y-%m-%d}: funding covers {share:.0%} of those days")
    print(f"Fingerprint of these rates: {fingerprint(rates)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
