"""Reads candles and proposes. Cannot place orders, size them, or see the account."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Protocol

import talib
from pandas import DataFrame


WINDOW = 400  # hours of history behind every proposal


@dataclass(frozen=True)
class Proposal:
    pair: str
    candle: datetime  # opening time of the last closed candle that was read
    action: Literal["buy", "sell", "hold"]
    confidence: float  # 0 to 1: a share of checks passed, not a probability of profit
    reason: str
    evidence: dict[str, float] = field(default_factory=dict)


def plain(numbers: dict) -> dict[str, float]:
    """Evidence as plain numbers, kept to the twelve digits that count.

    A fixed number of decimals would erase a coin priced in millionths of a dollar: all its
    prices would round to the same number, and no rule could tell one from another.
    """
    return {name: float(f"{float(value):.12g}") for name, value in numbers.items()}


class Analyst(Protocol):
    name: str

    def propose(self, pair: str, candles: DataFrame) -> Proposal: ...


class RuleAnalyst:
    """Fixed rules, not a language model. Any other Analyst can take its place."""

    name = "rules-v1"

    def propose(self, pair: str, candles: DataFrame) -> Proposal:
        candle = candles["date"].iloc[-1].to_pydatetime()
        if len(candles) < WINDOW:
            return Proposal(pair, candle, "hold", 0.0, f"needs {WINDOW} candles")
        recent = candles.iloc[-WINDOW:]
        close = recent["close"].to_numpy(dtype=float)
        volume = recent["volume"].to_numpy(dtype=float)
        evidence = {
            "close": close[-1],
            "ema20": talib.EMA(close, 20)[-1],
            "ema50": talib.EMA(close, 50)[-1],
            "ema200": talib.EMA(close, 200)[-1],
            "rsi14": talib.RSI(close, 14)[-1],
            "high20": close[-21:-1].max(),
            "volume": volume[-1],
            "volume20": volume[-21:-1].mean(),
        }
        evidence = plain(evidence)
        e = evidence
        checks = {
            "price above EMA200": e["close"] > e["ema200"],
            "EMA20 above EMA50": e["ema20"] > e["ema50"],
            "RSI between 50 and 70": 50 <= e["rsi14"] <= 70,
            "price above the last 20 closes": e["close"] > e["high20"],
            "volume above its 20-hour mean": e["volume"] > e["volume20"],
        }
        passed = [name for name, ok in checks.items() if ok]
        if e["close"] < e["ema50"]:
            return Proposal(pair, candle, "sell", 1.0, "price below EMA50", evidence)
        action = "buy" if checks["price above EMA200"] and len(passed) >= 3 else "hold"
        reason = "; ".join(passed) or "no check passed"
        return Proposal(pair, candle, action, len(passed) / len(checks), reason, evidence)
