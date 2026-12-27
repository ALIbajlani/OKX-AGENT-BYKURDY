"""Decides whether a proposed purchase may happen. The analyst cannot change any of this.

Only entries are judged. Leaving a position is never blocked.
"""

import json
import math
import sys
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

from okx_agent.analyst import Proposal


USER_DATA = Path(__file__).parent.parent / "user_data"
LOCAL = USER_DATA / "risk.local.json"  # optional: may make limits stricter, never looser
STOP = USER_DATA / "STOP"  # the kill switch: while this file exists, nothing is bought


@dataclass(frozen=True)
class Limits:
    pairs: tuple[str, ...] = ("BTC/USDT", "ETH/USDT")
    min_confidence: float = 0.8
    max_stake: float = 50.0  # USDT in one trade
    max_open_trades: int = 2
    max_exposure: float = 100.0  # USDT in all open trades together
    stop_loss: float = 0.05
    max_daily_loss: float = 10.0  # USDT, closed trades, UTC day
    max_drawdown: float = 50.0  # USDT below the best closed total; stays blocked after that
    cooldown: timedelta = timedelta(hours=12)  # after a losing trade in the same pair
    max_age: timedelta = timedelta(hours=1)  # since the candle closed
    max_silence: timedelta = timedelta(hours=3)  # without a new candle before buying is switched off


# The direction in which each limit gets stricter. A local file may move it only that way.
STRICTER = {
    "min_confidence": 1, "max_stake": -1, "max_open_trades": -1, "max_exposure": -1,
    "stop_loss": -1, "max_daily_loss": -1, "max_drawdown": -1, "cooldown_hours": 1,
}  # fmt: skip


def load_limits(path: Path | None = None) -> Limits:
    """The built-in limits, made stricter by user_data/risk.local.json if it exists."""
    path, built_in = path or LOCAL, Limits()
    if not path.exists():
        return built_in
    wanted = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(wanted, dict):
        raise ValueError(f"{path.name}: expected names and values")
    changes = {}
    for name, value in wanted.items():
        if name == "pairs":
            if not isinstance(value, list) or not value or not set(value) <= set(built_in.pairs):
                raise ValueError(f"{path.name}: pairs may only be chosen from {built_in.pairs}")
            changes[name] = tuple(value)
            continue
        if name not in STRICTER:
            raise ValueError(f"{path.name}: unknown limit {name!r}")
        hours = name == "cooldown_hours"
        usual = built_in.cooldown.total_seconds() / 3600 if hours else getattr(built_in, name)
        valid = type(value) in (int, float) and math.isfinite(value) and value > 0
        valid = valid and (type(value) is int or name != "max_open_trades")
        valid = valid and (value <= 1 or name != "min_confidence")
        if not valid or (value - usual) * STRICTER[name] < 0:
            raise ValueError(f"{path.name}: {name}={value!r} is not valid, or looser than {usual}")
        changes["cooldown" if hours else name] = timedelta(hours=value) if hours else value
    return replace(built_in, **changes)


def stopped(path: Path | None = None) -> str:
    """The reason buying is switched off, or an empty text while it is on."""
    path = path or STOP
    return (path.read_text(encoding="utf-8").strip() or "no reason given") if path.exists() else ""


def stop(reason: str, path: Path | None = None) -> None:
    path = path or STOP
    if not path.exists():
        path.write_text(f"{datetime.now(UTC):%Y-%m-%d %H:%M} UTC: {reason}\n", encoding="utf-8")


def silent(newest: list[datetime | None], since: datetime, now: datetime, limits: Limits) -> bool:
    """True when some pair has had no new candle for too long. `newest` holds opening times."""
    heard = [max(candle + timedelta(hours=1), since) if candle else since for candle in newest]
    return not heard or any(not now - moment <= limits.max_silence for moment in heard)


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
    *,
    exposure: float,  # USDT already in open trades
    complete: bool,  # the candles behind the proposal have no gaps
    halted: bool,  # the kill switch is on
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
        "buying is switched off": halted is False,
        "not a buy proposal": proposal.action == "buy",
        "pair not allowed": proposal.pair in limits.pairs,
        "market data has gaps": complete is True,
        "confidence too low": limits.min_confidence <= proposal.confidence <= 1,
        "stake outside the limit": 0 < stake <= limits.max_stake * 1.001,
        "total exposure over the limit": 0 <= exposure
        and not exposure + stake > limits.max_exposure * 1.001,
        "proposal is stale or from the future": timedelta(0) <= age <= limits.max_age,
        "already holding this pair": proposal.pair not in open_pairs,
        "too many open trades": len(open_pairs) < limits.max_open_trades,
        "daily loss limit reached": day_loss < limits.max_daily_loss,
        "drawdown limit reached": best - total < limits.max_drawdown,
        "cooling down after a loss": not recent_loss,
    }
    reasons = tuple(reason for reason, holds in rules.items() if not holds)
    return Verdict(not reasons, reasons)


def main() -> int:
    """`stop [reason]` switches buying off, `resume` switches it on, nothing shows the state."""
    command, *words = sys.argv[1:] or ["status"]
    if command == "stop":
        stop(" ".join(words) or "switched off by hand")
    elif command == "resume" and STOP.exists():
        STOP.unlink()
    elif command not in ("status", "resume"):
        print("Use: stop [reason], resume or status")
        return 2
    reason = stopped()
    print(f"BUYING IS OFF since {reason}" if reason else "Buying is on.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
