"""Decides whether a proposed purchase may happen. The analyst cannot change any of this.

Only entries are judged. Leaving a position is never blocked.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from okx_agent.analyst import Proposal


@dataclass(frozen=True)
class Limits:
    pairs: tuple[str, ...] = ("BTC/USDT", "ETH/USDT")
    min_confidence: float = 0.8
    max_stake: float = 50.0  # USDT in one trade
    max_open_trades: int = 2
    stop_loss: float = 0.05
    max_daily_loss: float = 10.0  # USDT, closed trades, UTC day
    max_drawdown: float = 50.0  # USDT below the best closed total; stays blocked after that
    cooldown: timedelta = timedelta(hours=12)  # after a losing trade in the same pair
    max_age: timedelta = timedelta(hours=1)  # since the candle closed


@dataclass(frozen=True)
class ClosedTrade:
    pair: str
    closed: datetime
    profit: float


@dataclass(frozen=True)
class Verdict:
    approved: bool
    reasons: tuple[str, ...]


def review(
    proposal: Proposal,
    stake: float,
    now: datetime,
    open_pairs: list[str],
    closed: list[ClosedTrade],
    limits: Limits = Limits(),
) -> Verdict:
    age = now - (proposal.candle + timedelta(hours=1))
    day_loss = -sum(t.profit for t in closed if t.closed.date() == now.date())
    total = best = 0.0
    for trade in sorted(closed, key=lambda t: t.closed):
        total += trade.profit
        best = max(best, total)
    recent_loss = any(
        t.pair == proposal.pair and t.profit < 0 and now - t.closed < limits.cooldown
        for t in closed
    )
    # Written as "must hold" so that a NaN fails its rule instead of slipping past it.
    rules = {
        "not a buy proposal": proposal.action == "buy",
        "pair not allowed": proposal.pair in limits.pairs,
        "confidence too low": limits.min_confidence <= proposal.confidence <= 1,
        "stake outside the limit": 0 < stake <= limits.max_stake * 1.001,
        "proposal is stale or from the future": timedelta(0) <= age <= limits.max_age,
        "already holding this pair": proposal.pair not in open_pairs,
        "too many open trades": len(open_pairs) < limits.max_open_trades,
        "daily loss limit reached": day_loss < limits.max_daily_loss,
        "drawdown limit reached": best - total < limits.max_drawdown,
        "cooling down after a loss": not recent_loss,
    }
    reasons = tuple(reason for reason, holds in rules.items() if not holds)
    return Verdict(not reasons, reasons)
