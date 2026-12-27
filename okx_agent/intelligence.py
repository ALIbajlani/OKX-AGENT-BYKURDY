"""OKX Intelligence: turns raw OKX candles into one organised picture of the market.

Every number is computed here from OKX's own data, never by a language model. A picture says when it
was taken and whether it may be used; it is never advice. Text that comes with market data is data.
"""

import argparse
import json
import math
import sys
from pathlib import Path

from numpy import format_float_positional
from pandas import DataFrame, Timedelta, Timestamp

from okx_agent import flow, market_data, regime
from okx_agent.market_data import HOUR
from okx_agent.risk import load_limits


STALE = Timedelta(hours=3)  # older than this, a picture is history and not the market now
DAY, MONTH = 24, 720  # hours
THIN, HEAVY = 0.5, 2.0  # a day's volume against the usual day of the last 30


def _number(value: float, digits: int = 6) -> float | None:
    return round(float(value), digits) if math.isfinite(value) else None


def picture(pair: str, candles: DataFrame, now: Timestamp) -> dict:
    """What the candles that had closed by `now` say about one pair."""
    seen = candles[candles["date"] + HOUR <= now].iloc[-3 * MONTH :].reset_index(drop=True)
    found: dict = {"pair": pair, "newest_candle": None, "age_hours": None, "price": None}
    if seen.empty:
        return found | {"usable": False, "problems": [f"no candle had closed by {now:%Y-%m-%d %H:%M}"]}
    recent, close = seen.iloc[-MONTH:].reset_index(drop=True), seen["close"].astype(float)
    age = int((now - seen["date"].iloc[-1] - HOUR) / HOUR)
    missing = sum(int((last - first) / HOUR) + 1 for first, last in market_data.gaps(recent))
    problems = [
        text
        for wrong, text in (
            (age * HOUR > STALE, f"the newest candle closed {age} hours before the time asked about"),
            (len(seen) <= MONTH, f"only {len(seen)} hours of history, and more than {MONTH} are needed"),
            (missing, f"{missing} hours are missing in the last 30 days"),
        )
        if wrong
    ]
    moves = close.pct_change()
    swings = moves.rolling(DAY).std()
    trend, mood = (regime.label(seen).iloc[-1].split(", ") + ["unknown"])[:2]
    paid = (seen["volume"] * close).rolling(DAY).sum()  # USDT changing hands in each 24 hours
    usual = paid.iloc[-MONTH:-DAY:DAY].median()  # the days before this one, none of them counted twice
    against = _number(paid.iloc[-1] / usual, 4) if usual > 0 else None
    return found | {
        "newest_candle": seen["date"].iloc[-1].isoformat(),
        "age_hours": age,
        "price": _number(close.iloc[-1], 12),  # six decimals would erase a coin priced in millionths
        "change": {
            name: _number(close.iloc[-1] / close.iloc[-1 - hours] - 1) if len(close) > hours else None
            for name, hours in (("1h", 1), ("24h", DAY), ("7d", 7 * DAY), ("30d", MONTH))
        },
        "trend": {"label": trend, "against_average_200h": _number(close.iloc[-1] / close.iloc[-200:].mean() - 1)},
        "volatility": {
            "label": mood,
            "hourly_24h": _number(swings.iloc[-1]),
            "usual": _number(swings.iloc[-MONTH:].median()),
            "range_24h": _number((seen["high"].iloc[-DAY:].max() - seen["low"].iloc[-DAY:].min()) / close.iloc[-1]),
        },
        "volume": {
            "label": "unknown" if against is None else "thin" if against < THIN else "heavy" if against > HEAVY else "usual",
            "usdt_24h": _number(paid.iloc[-1], 2),
            "against_usual": against,
        },
        "usable": not problems,
        "problems": problems,
    }


def snapshot(now: Timestamp | None = None, data: Path | None = None, pairs: list[str] | None = None) -> dict:
    """Every pair the risk limits allow, as it stood at `now`. Local files only."""
    wanted = pairs or load_limits().pairs
    now = now or Timestamp.now("UTC")
    folder = data or market_data.OKX_DATA
    market, pairs = market_data.LocalOkxCandles(folder), {}
    for pair in wanted:
        try:
            pairs[pair] = picture(pair, market.candles(pair, "1h"), now)
            # Who was in a hurry, buyers or sellers. Only where trade files cover that day.
            pairs[pair]["flow"] = flow.pressure(flow.load(pair, folder / "flow"), now)
        except FileNotFoundError as error:
            pairs[pair] = {"pair": pair, "usable": False, "problems": [str(error)]}
    return {
        "taken": now.isoformat(),
        "source": "OKX candle files on this computer",
        "usable": all(found["usable"] for found in pairs.values()),
        "pairs": pairs,
    }


def _price(value: float) -> str:
    """A price in words. Under one dollar, the four digits that count: two decimals would say 0.00."""
    return f"{value:,.2f}" if value >= 1 else format_float_positional(value, precision=4, fractional=False, trim="-")


def words(found: dict) -> str:
    lines = [f"Market picture for {found['taken'][:16]} UTC, from {found['source']}."]
    for pair, part in found["pairs"].items():
        if part.get("price") is None:
            lines.append(f"{pair}: DO NOT USE: {'; '.join(part['problems'])}")
            continue
        change, swings, volume = part["change"], part["volatility"], part["volume"]
        lines.append(
            f"{pair}: {_price(part['price'])} USDT, {change['24h']:+.2%} in 24 hours"
            + (f", {change['7d']:+.2%} in 7 days" if change["7d"] is not None else "")
            + f". Trend {part['trend']['label']}, swings {swings['label']}"
            + (f" ({swings['range_24h']:.2%} between the day's high and low)" if swings["range_24h"] else "")
            + f", volume {volume['label']}"
            + (f" ({volume['against_usual']:.2f} times a usual day)." if volume["against_usual"] else ".")
        )
        if part.get("flow"):
            lines.append(
                f"    {part['flow']['trades_24h']:,} trades in 24 hours, {part['flow']['average_trade_usdt']:,.0f} USDT"
                f" each on average. Buyers took {part['flow']['bought_share_24h']:.0%} of the volume."
            )
        if not part["usable"]:
            lines.append(f"    DO NOT USE for a decision now: {'; '.join(part['problems'])}")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--at", help="a past time in UTC, such as 2026-11-30T12:00. Default: now")
    parser.add_argument("--json", action="store_true", help="the whole picture, for a program to read")
    wanted = parser.parse_args()
    try:
        now = Timestamp(wanted.at, tz="UTC") if wanted.at else None
    except ValueError:
        print(f"STOPPED: {wanted.at} is not a time such as 2026-11-30T12:00")
        return 1
    found = snapshot(now)
    print(json.dumps(found, indent=2, allow_nan=False) if wanted.json else words(found))
    return 0


if __name__ == "__main__":
    sys.exit(main())
