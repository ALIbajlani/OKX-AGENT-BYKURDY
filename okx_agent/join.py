"""Whether a new pair may join without moving the line between the studied and the kept-aside period.

That line is worked out from the hours that every pair has. A pair with a shorter history, or with
a missing hour, would move it, and prices that were kept aside would be studied. So this is asked
before a pair is added to the limits and the configuration, and a pair that is refused is not added.
Nothing here uses the network or changes a file.
"""

import sys
from pathlib import Path

from pandas import DataFrame, Timestamp

from okx_agent import evaluate, market_data
from okx_agent.analyst import WINDOW
from okx_agent.risk import load_limits


def check(candles: dict[str, DataFrame], joining: dict[str, DataFrame]) -> dict:
    """The periods as they are, as they would be, and whether they are the same."""
    now = evaluate.periods(candles)
    try:
        then = evaluate.periods(candles | joining)
    except ValueError as error:
        return {"now": now, "then": None, "same": False, "why": str(error)}
    return {"now": now, "then": then, "same": then == now, "why": ""}


def spans(periods: tuple[Timestamp, Timestamp, Timestamp]) -> str:
    first, cut, last = periods
    return f"studied {first:%Y-%m-%d %H:%M} to {cut - market_data.HOUR:%Y-%m-%d %H:%M}, kept aside {cut:%Y-%m-%d} to {last:%Y-%m-%d}"


def report(found: dict, candles: dict[str, DataFrame], joining: dict[str, DataFrame]) -> list[str]:
    names = ", ".join(joining)
    lines = [f"NOW   {', '.join(candles)}: {spans(found['now'])}"]
    if found["same"]:
        return [*lines, f"SAME: with {names} the two periods stay exactly where they are. It may join."]
    lines.append(f"WITH  {names}: {spans(found['then'])}" if found["then"] else f"WITH  {names}: {found['why']}")
    first, cut, last = found["now"]
    if found["then"] and found["then"][1] != cut:
        days = abs((found["then"][1] - cut).days)
        lines.append(f"      the line between them would move by {days} days, so prices that are kept aside would be studied, or the other way round")
    start = first - WINDOW * market_data.HOUR
    for pair, frame in joining.items():
        holes = market_data.gaps(frame)
        has = (holes[-1][1] + market_data.HOUR) if holes else frame["date"].iloc[0]
        hole = " after its last missing hour" if holes else ""
        if has > start or frame["date"].iloc[-1] < last:
            lines.append(
                f"      {pair} needs every hour from {start:%Y-%m-%d %H:%M} to {last:%Y-%m-%d %H:%M} UTC."
                f" It has them from {has:%Y-%m-%d %H:%M}{hole} to {frame['date'].iloc[-1]:%Y-%m-%d %H:%M}"
            )
    return [*lines, f"REFUSED: {names} would move the periods. Nothing was changed."]


def main(data: Path | None = None) -> int:
    market = market_data.LocalOkxCandles(data or market_data.OKX_DATA)
    asked = [pair for pair in sys.argv[1:] if not pair.startswith("-")]
    if not asked:
        print("Name the pairs that would join, for example:  python -m okx_agent.join SHIB/USDT")
        return 1
    try:
        candles = {pair: market.candles(pair, "1h") for pair in load_limits().pairs}
        joining = {pair: market.candles(pair, "1h") for pair in asked if pair not in candles}
    except FileNotFoundError as error:
        print(f"REFUSED: {error}. Put its candle files into user_data\\data\\okx_raw and import them first.")
        return 1
    if not joining:
        print(f"{', '.join(asked)}: already among the pairs.")
        return 0
    found = check(candles, joining)
    print("\n".join(report(found, candles, joining)))
    return 0 if found["same"] else 1


if __name__ == "__main__":
    sys.exit(main())
