"""Four-hour candles: the baseline's rule, decided only when a four-hour candle closes.

The lengths are the baseline's own, kept in time: an average over 200 hours, its value a day ago,
the highest close of a week, the lowest close of two days. Only the clock changes. The closes
read are those of the four-hour candles, and nothing is proposed between them, so a break-out
has to last until its four-hour candle closes. A trade begins and ends at the opening of the
next hour, which is the opening of the next four-hour candle. The stop loss, the risk gate and
the measuring of costs stay on the hourly candles, exactly as for the baseline.

The question: are there fewer break-outs that fail, and is less of the gain paid in costs?

Experimental. Fixed before it was studied, and studied once.
"""

import talib
from pandas import DataFrame

from okx_agent.analyst import WINDOW, Proposal
from okx_agent.gated import GatedStrategy


HOURS = 4  # in one candle; OKX opens them at 00:00, 04:00, ... UTC
BARS = WINDOW // HOURS
TREND, DAY, WEEK, TWO_DAYS = (hours // HOURS for hours in (200, 24, 168, 48))  # the baseline's lengths, in candles


class FourHourTrendAnalyst:
    """Fixed rules, not a language model. It reads candles and proposes, and can do nothing else."""

    name = "rules-v2-4h"

    def propose(self, pair: str, candles: DataFrame) -> Proposal:
        candle = candles["date"].iloc[-1].to_pydatetime()
        if candle.hour % HOURS != HOURS - 1:
            return Proposal(pair, candle, "hold", 0.0, "waiting for the four-hour candle to close")
        # A four-hour candle closes where its last hour closes, so its close is that hour's close.
        recent = candles.iloc[-WINDOW:]
        close = recent["close"][recent["date"].dt.hour % HOURS == HOURS - 1].to_numpy(dtype=float)
        if len(close) < BARS:
            return Proposal(pair, candle, "hold", 0.0, f"needs {BARS} four-hour candles")
        average = talib.EMA(close, TREND)
        # Named as the baseline names them, by the time they span.
        evidence = {
            "close": close[-1],
            "ema200": average[-1],
            "ema200_day_ago": average[-1 - DAY],
            "high168": close[-1 - WEEK : -1].max(),
            "low48": close[-1 - TWO_DAYS : -1].min(),
        }
        e = evidence = {name: round(float(value), 6) for name, value in evidence.items()}
        if e["close"] < e["low48"]:
            return Proposal(pair, candle, "sell", 1.0, "close below the lowest close of the last 48 hours", evidence)
        checks = {
            "price above EMA200": e["close"] > e["ema200"],
            "EMA200 above its value a day ago": e["ema200"] > e["ema200_day_ago"],
            "close above the highest close of the last 168 hours": e["close"] > e["high168"],
        }
        passed = [name for name, ok in checks.items() if ok]
        action = "buy" if len(passed) == len(checks) else "hold"
        return Proposal(pair, candle, action, len(passed) / len(checks), "; ".join(passed) or "no check passed", evidence)


class SlowTrend4h(GatedStrategy):
    analysts = (FourHourTrendAnalyst,)
