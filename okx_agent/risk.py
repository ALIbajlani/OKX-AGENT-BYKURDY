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
    # A pair joins only after `python -m okx_agent.join` answers SAME: a shorter history would move the kept-aside period.
    pairs: tuple[str, ...] = ("BTC/USDT", "ETH/USDT", "SHIB/USDT", "SOL/USDT", "XRP/USDT", "DOGE/USDT")
    min_confidence: float = 0.8
    max_stake: float = 50.0  # USDT in one trade
    max_open_trades: int = 2
    max_exposure: float = 100.0  # USDT in all open trades together
    stop_loss: float = 0.05
    max_daily_loss: float = 10.0  # USDT, closed trades, UTC day
    max_drawdown: float = 50.0  # USDT below the best closed total; stays blocked after that
    cooldown: timedelta = timedelta(hours=12)  # after a losing trade in the same pair
    max_age: timedelta = timedelta(hours=1)  # since the candle closed
    round_trip_cost: float = 0.004  # fees of 0.30% and a margin for slippage, buying and selling together
    min_reach: float = 5.0  # the usual day's range must be at least this many times that cost
    calm_reach: float = 0.03  # up to this usual day's range a trade gets the whole stake, beyond it less
    wild_share: float = 0.5  # the share of that stake left while the market is wild
    min_stake: float = 10.0  # USDT: where less than this is left, nothing is bought
    linked: float = 0.7  # pairs whose hourly moves agree at least this much are one bet
    max_linked_exposure: float = 75.0  # USDT in such pairs together
    max_silence: timedelta = timedelta(hours=3)  # without a new candle before buying is switched off


# The direction in which each limit gets stricter. A local file may move it only that way.
STRICTER = {
    "min_confidence": 1, "max_stake": -1, "max_open_trades": -1, "max_exposure": -1,
    "stop_loss": -1, "max_daily_loss": -1, "max_drawdown": -1, "cooldown_hours": 1,
    "round_trip_cost": 1, "min_reach": 1, "calm_reach": -1, "wild_share": -1, "min_stake": 1,
    "linked": -1, "max_linked_exposure": -1,
}  # fmt: skip


def written(limits: Limits) -> dict:
    """The limits as plain values for a record, times in seconds. `read_back` gives the same limits again."""
    return {
        name: list(value) if isinstance(value, tuple) else value.total_seconds() if isinstance(value, timedelta) else value
        for name, value in vars(limits).items()
    }


def read_back(record: dict) -> Limits:
    """The limits a record was written with. A name this program does not know is an error, not a guess."""
    usual = Limits()
    unknown = sorted(set(record) - set(vars(usual)))
    if unknown:
        raise ValueError(f"the record names limits this program does not know: {', '.join(unknown)}")
    return Limits(**{
        name: tuple(value) if isinstance(getattr(usual, name), tuple)
        else timedelta(seconds=value) if isinstance(getattr(usual, name), timedelta) else value
        for name, value in record.items()
    })  # fmt: skip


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
        valid = valid and (value <= 1 or name not in ("min_confidence", "wild_share", "linked"))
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


def sized(limits: Limits, reach: float, condition: str) -> float:
    """USDT one trade may take for the market it would be opened in.

    The whole stake while a usual day's range is small, less in proportion as it grows, and only a
    share of that while the market is wild or not yet known. Nothing when the range is not known.
    """
    if not reach > 0:
        return 0.0
    size = limits.max_stake * min(1.0, limits.calm_reach / reach)
    return size * (1.0 if condition.endswith("calm") else limits.wild_share)


def room(limits: Limits, reach: float, condition: str, linked_exposure: float) -> float:
    """What a new trade may take: what the market allows, and no more than is left beside linked pairs."""
    if not linked_exposure >= 0:
        return 0.0
    return max(0.0, min(sized(limits, reach, condition), limits.max_linked_exposure - linked_exposure))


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
    reach: float,  # how far the price usually travels in a day, as a share of it
    condition: str,  # the state of the market, as okx_agent.regime names it
    linked_exposure: float,  # USDT already in open trades of pairs that move with this one
    limits: Limits = Limits(),
) -> Verdict:
    day_loss, drawdown, recent_loss = account(proposal.pair, now, closed, limits)
    return decide(
        proposal, stake, now, open_pairs, day_loss=day_loss, drawdown=drawdown, recent_loss=recent_loss,
        exposure=exposure, complete=complete, halted=halted, reach=reach, condition=condition,
        linked_exposure=linked_exposure, limits=limits,
    )  # fmt: skip


def account(pair: str, now: datetime, closed: list[ClosedTrade], limits: Limits = Limits()) -> tuple[float, float, bool]:
    """What the closed trades say: USDT lost today, how far the total is under its best, a recent loss on the pair."""
    day_loss = -sum(t.profit for t in closed if t.closed.date() == now.date())
    total = best = 0.0
    for trade in sorted(closed, key=lambda t: t.closed):
        total += trade.profit
        best = max(best, total)
    recent_loss = any(t.pair == pair and t.profit < 0 and now - t.closed < limits.cooldown for t in closed)
    return day_loss, best - total, recent_loss


def decide(
    proposal: Proposal,
    stake: float,
    now: datetime,
    open_pairs: list[str],
    *,
    day_loss: float,  # USDT lost in trades closed today
    drawdown: float,  # how far the total of all closed trades is under the best it has been
    recent_loss: bool,  # a loss on this pair that is not yet a cooldown old
    exposure: float,
    complete: bool,
    halted: bool,
    reach: float,
    condition: str,
    linked_exposure: float,
    limits: Limits = Limits(),
) -> Verdict:
    """The sixteen rules, on the facts alone. `review` works the facts out of the closed trades and asks here,
    and a recorded decision can be put to the same rules again from the facts written beside it."""
    age = now - (proposal.candle + timedelta(hours=1))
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
        "drawdown limit reached": drawdown < limits.max_drawdown,
        "cooling down after a loss": recent_loss is False,
        "the market moves too little to cover costs": reach >= limits.min_reach * limits.round_trip_cost,
        "stake above what this market allows": stake <= sized(limits, reach, condition) * 1.001,
        "linked pairs together over the limit": 0 <= linked_exposure
        and not linked_exposure + stake > limits.max_linked_exposure * 1.001,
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
