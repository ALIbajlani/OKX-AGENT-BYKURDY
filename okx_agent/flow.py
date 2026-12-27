"""Buying and selling pressure for every hour, from OKX trade files: each single trade on the exchange.

The files are huge, so each one is boiled down once to a small table of hours and kept beside the candles.
"""

import sys
from pathlib import Path

import pandas as pd

from okx_agent.import_okx import RAW
from okx_agent.market_data import HOUR, OKX_DATA


FLOW = OKX_DATA / "flow"
DAY = 24
COLUMNS = ["instrument_name", "side", "price", "size", "created_time"]


def hourly(path: Path) -> pd.DataFrame:
    """Trades, USDT traded, and USDT of the trades where the taker was the buyer, for every hour of one file."""
    parts = []
    for chunk in pd.read_csv(path, usecols=COLUMNS, chunksize=2_000_000):  # in pieces: a file can be a gigabyte
        usdt = chunk["price"] * chunk["size"]
        hours = chunk.assign(
            date=pd.to_datetime(chunk["created_time"] // 3_600_000 * 3_600_000, unit="ms", utc=True),
            usdt=usdt,
            bought=usdt.where(chunk["side"] == "buy", 0.0),
        ).groupby(["instrument_name", "date"])
        parts.append(hours.agg(trades=("usdt", "size"), usdt=("usdt", "sum"), bought=("bought", "sum")))
    return pd.concat(parts).groupby(level=[0, 1]).sum().reset_index()


def build(raw: Path = RAW, target: Path = FLOW) -> list[str]:
    """Boils down the trade files that are new or changed, and names them."""
    target.mkdir(parents=True, exist_ok=True)
    done = []
    for path in sorted(raw.glob("*-trades-*.csv")):
        kept = target / f"{path.stem}.feather"
        if not kept.exists() or kept.stat().st_mtime < path.stat().st_mtime:
            hourly(path).to_feather(kept)
            done.append(path.name)
    return done


def load(pair: str, folder: Path = FLOW) -> pd.DataFrame:
    name = pair.replace("/", "-")
    tables = [pd.read_feather(path) for path in sorted(folder.glob(f"{name}-trades-*.feather"))]
    if not tables:
        return pd.DataFrame(columns=["date", "trades", "usdt", "bought"])
    hours = pd.concat(tables)
    # A month's file can spill into the next one, so the same hour may come from two files.
    return hours[hours["instrument_name"] == name].groupby("date", as_index=False)[["trades", "usdt", "bought"]].sum()


def pressure(hours: pd.DataFrame, now: pd.Timestamp) -> dict | None:
    """The 24 hours that had ended by `now`. None unless every one of them is there."""
    if hours.empty:
        return None
    day = hours[(hours["date"] + HOUR <= now) & (hours["date"] + HOUR > now.floor("h") - DAY * HOUR)]
    if len(day) < DAY or not day["usdt"].sum() > 0:
        return None
    trades, usdt = int(day["trades"].sum()), float(day["usdt"].sum())
    return {
        "trades_24h": trades,
        "average_trade_usdt": round(usdt / trades, 2),
        # Above one half, those who could not wait were mostly buyers.
        "bought_share_24h": round(float(day["bought"].sum()) / usdt, 4),
    }


def main() -> int:
    done = build()
    print(f"Boiled down {len(done)} trade files." if done else "No new trade files.")
    for path in sorted(FLOW.glob("*.feather")):
        hours = pd.read_feather(path)
        print(f"  {path.stem}: {len(hours)} hours, {int(hours['trades'].sum()):,} trades")
    return 0


if __name__ == "__main__":
    sys.exit(main())
