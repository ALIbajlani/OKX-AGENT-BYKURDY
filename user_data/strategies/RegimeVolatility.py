"""Phase 2, analyst 1: the baseline's purchases, taken only while the state of the market suits an entry.

The analyst names the market from the last 400 hours alone: unstable, high volatility, strong trend, weak
trend or range. It proposes nothing of its own. It takes the three checks of the baseline (rules-v2) and
adds one: the market is a trend, strong or weak. Leaving is exactly the baseline's, and never waits for the
market to be named: a trade is left at a two-day low whatever the regime.

Six more checks grade the entry and decide nothing by themselves. With the four that must hold they make
ten, and the confidence is the share that passed: 80%, 90% or 100%. The gate refuses less than 80%, so a
purchase needs four of the six.

Every number below was fixed before the strategy was studied, from what is usual for these measures
(ADX 20 and 25, the top tenth and the top quarter of a range). None was tried against another. Experimental:
nothing here says it gains.
"""

import numpy as np
import talib
from pandas import DataFrame

from okx_agent.analyst import WINDOW, Proposal, plain
from okx_agent.gated import GatedStrategy


TREND, DAY, WEEK, TWO_DAYS = 200, 24, 168, 48  # hours, as the baseline
STRENGTH = 14  # hours behind the trend-strength index (ADX), its usual length
STRONG, PRESENT = 25.0, 20.0  # the index above which a trend is called strong, and present at all
BURST = 2.0  # a day that swings this many times as much as its week is unstable
HIGH, RAISED = 0.9, 0.75  # the day's range stands in the top tenth, or the top quarter, of the window's
QUIET_BURST = 1.5
BAND = 20  # hours of the price band (Bollinger) whose width is ranked


def rank(values: np.ndarray) -> float:
    """Where the newest value stands among those the window holds: 1.0 when none of them is larger."""
    known = values[~np.isnan(values)]
    return float((known <= known[-1]).mean()) if len(known) and not np.isnan(values[-1]) else float("nan")


def regime(e: dict[str, float]) -> str:
    """The state of the market, from the numbers alone. The first that applies names it."""
    rising = e["close"] > e["ema200"] > e["ema200_day_ago"]
    if not e["burst"] < BURST:
        return "unstable"
    if not e["range_rank"] < HIGH:
        return "high volatility"
    if rising and e["adx"] >= STRONG and e["structure"] > 0:
        return "strong trend"
    if rising and (e["adx"] >= PRESENT or e["structure"] > 0):
        return "weak trend"
    return "range"


class RegimeVolatilityAnalyst:
    """Fixed rules, not a language model. It reads candles and proposes, and can do nothing else."""

    name = "regime-volatility-v1"

    def propose(self, pair: str, candles: DataFrame) -> Proposal:
        candle = candles["date"].iloc[-1].to_pydatetime()
        if len(candles) < WINDOW:
            return Proposal(pair, candle, "hold", 0.0, f"needs {WINDOW} candles")
        recent = candles.iloc[-WINDOW:]
        close, high, low, volume = (recent[name].to_numpy(dtype=float) for name in ("close", "high", "low", "volume"))
        average = talib.EMA(close, TREND)
        moves = np.diff(close) / close[:-1]
        upper, middle, lower = talib.BBANDS(close, BAND, 2.0, 2.0)
        evidence = {
            "close": close[-1],
            "ema200": average[-1],
            "ema200_day_ago": average[-1 - DAY],
            "high168": close[-1 - WEEK : -1].max(),
            "low48": close[-1 - TWO_DAYS : -1].min(),
            "adx": talib.ADX(high, low, close, STRENGTH)[-1],
            # The day's usual hourly range, ranked among the same measure at every hour of the window.
            "range_rank": rank(talib.ATR(high, low, close, DAY) / close),
            "band_rank": rank((upper - lower) / middle),
            "burst": moves[-DAY:].std() / moves[-WEEK:].std() if moves[-WEEK:].std() > 0 else float("nan"),
            "volume_day": volume[-DAY:].mean(),
            "volume_week": volume[-WEEK:].mean(),
            # 1: the last two days stand above the two days before them, by their lowest and their highest price.
            "structure": float(low[-TWO_DAYS:].min() > low[-2 * TWO_DAYS : -TWO_DAYS].min() and high[-TWO_DAYS:].max() > high[-2 * TWO_DAYS : -TWO_DAYS].max()),
        }
        e = evidence = plain(evidence)
        named = regime(e)
        if e["close"] < e["low48"]:
            return Proposal(pair, candle, "sell", 1.0, f"close below the lowest close of the last 48 hours; market: {named}", evidence)
        must = {
            "price above EMA200": e["close"] > e["ema200"],
            "EMA200 above its value a day ago": e["ema200"] > e["ema200_day_ago"],
            "close above the highest close of the last 168 hours": e["close"] > e["high168"],
            "the market is a trend": named in ("strong trend", "weak trend"),
        }
        grades = {
            "the trend is strong": e["adx"] >= STRONG,
            "the last two days stand above the two before": e["structure"] > 0,
            "the day's range is not raised": e["range_rank"] < RAISED,
            "the day swings little more than its week": e["burst"] < QUIET_BURST,
            "the price band is not at its widest": e["band_rank"] < HIGH,
            "the day's volume is at least the week's": e["volume_day"] >= e["volume_week"],
        }
        passed = [name for name, ok in (must | grades).items() if ok]
        action = "buy" if all(must.values()) else "hold"
        reason = f"market: {named}; " + ("; ".join(passed) or "no check passed")
        return Proposal(pair, candle, action, len(passed) / (len(must) + len(grades)), reason, evidence)


class RegimeVolatility(GatedStrategy):
    analysts = (RegimeVolatilityAnalyst,)
