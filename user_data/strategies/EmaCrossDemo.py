"""The teaching example, now behind the gate: one rule, an analyst that proposes, and the risk layer that decides.

Buy in the hour the 20-hour average crosses above the 50-hour average while the price is above its 200-hour
average. Sell in the hour of the opposite cross. The stop at a 5% loss is the gate's, as for every strategy.

Until 2026-12-29 this was a plain Freqtrade strategy whose purchases nothing checked, so it was refused for
trading even with pretend money. Its earlier results stay in the registry as they were measured; what is
measured from now on is another thing, because the averages are worked out from the last 400 hours only and
every purchase passes the sixteen rules.

A purchase is proposed in one hour only, the hour of the cross. If the gate refuses it then, it is gone.
The confidence is the lowest the gate lets through, 80%: one rule holds or does not, and nothing grades it.
A teaching example, not a profitable strategy: nothing here says it gains.
"""

import talib
from pandas import DataFrame

from okx_agent.analyst import WINDOW, Proposal, plain
from okx_agent.gated import GatedStrategy


FAST, SLOW, TREND = 20, 50, 200  # hours


class EmaCrossAnalyst:
    """Fixed rules, not a language model. It reads candles and proposes, and can do nothing else."""

    name = "ema-cross-v1"

    def propose(self, pair: str, candles: DataFrame) -> Proposal:
        candle = candles["date"].iloc[-1].to_pydatetime()
        if len(candles) < WINDOW:
            return Proposal(pair, candle, "hold", 0.0, f"needs {WINDOW} candles")
        close = candles["close"].iloc[-WINDOW:].to_numpy(dtype=float)
        fast, slow = talib.EMA(close, FAST), talib.EMA(close, SLOW)
        evidence = {
            "close": close[-1],
            "ema20": fast[-1],
            "ema50": slow[-1],
            "ema20_before": fast[-2],
            "ema50_before": slow[-2],
            "ema200": talib.EMA(close, TREND)[-1],
        }
        e = evidence = plain(evidence)
        if any(value != value for value in e.values()):
            return Proposal(pair, candle, "hold", 0.0, "a price is missing, so no cross can be read", evidence)
        above, before = e["ema20"] > e["ema50"], e["ema20_before"] > e["ema50_before"]
        if before and not above:
            return Proposal(pair, candle, "sell", 1.0, "EMA20 crossed below EMA50", evidence)
        if above and not before and e["close"] > e["ema200"]:
            return Proposal(pair, candle, "buy", 0.8, "EMA20 crossed above EMA50; price above EMA200", evidence)
        return Proposal(pair, candle, "hold", 0.0, "no cross above EMA50 while the price is above EMA200", evidence)


class EmaCrossDemo(GatedStrategy):
    analysts = (EmaCrossAnalyst,)
