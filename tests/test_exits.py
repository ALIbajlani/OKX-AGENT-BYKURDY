"""The exit study: two ways out added to the baseline, and the question the gate asks an analyst about its own trade. Invented prices."""

import sys
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from freqtrade.data.history import get_datahandler
from freqtrade.enums import CandleType, RunMode
from freqtrade.resolvers import StrategyResolver
from test_backtest import instruments  # noqa: F401
from test_new_generation import candles, ran

from okx_agent import lookahead, safety
from okx_agent.analyst import WINDOW, Proposal
from okx_agent.risk import Limits


sys.path.append(str(safety.DEFAULT_CONFIG.parent / "strategies"))
from AgentSlowTrend import SlowTrendAnalyst  # noqa: E402
from RegimeTrend import RegimeTrendAnalyst  # noqa: E402
from SlowTrendTimed import TimeExitAnalyst  # noqa: E402
from SlowTrendTrail import TrailExitAnalyst  # noqa: E402


RISING = 1000 + np.arange(500) * 0.5
TWO_DAYS = timedelta(hours=48)


def test_the_trail_adds_one_way_out_and_changes_nothing_else():
    analyst, baseline = TrailExitAnalyst(), SlowTrendAnalyst()
    bought, plain = analyst.propose("BTC/USDT", candles(RISING)), baseline.propose("BTC/USDT", candles(RISING))
    assert analyst.name == "trail-exit-v1" and (bought.action, bought.confidence, bought.reason) == (plain.action, plain.confidence, plain.reason)
    e = bought.evidence
    assert bought.action == "buy" and e["top168"] == RISING[-1] and e["floor"] == pytest.approx(e["top168"] * (1 - e["reach"]), abs=1e-3)
    # The same floor as the strategy that had this exit first, and it lies above the two-day low here.
    assert e["floor"] == RegimeTrendAnalyst().propose("BTC/USDT", candles(RISING)).evidence["floor"] > e["low48"]
    assert {name: e[name] for name in plain.evidence} == plain.evidence
    # Below the floor but above the two-day low: the baseline waits, this one leaves.
    under = candles(np.append(RISING, e["floor"] - 3))
    assert baseline.propose("BTC/USDT", under).action == "hold"
    left = analyst.propose("BTC/USDT", under)
    assert (left.action, left.confidence, left.reason) == ("sell", 1.0, "close a usual day's range below the week's highest close")
    over = candles(np.append(RISING, e["floor"] + 3))
    assert analyst.propose("BTC/USDT", over).action == baseline.propose("BTC/USDT", over).action == "hold"
    # The baseline's own way out keeps its own reason.
    fallen = candles(np.append(RISING, RISING[-48] - 1))
    assert analyst.propose("BTC/USDT", fallen).reason == baseline.propose("BTC/USDT", fallen).reason == "close below the lowest close of the last 48 hours"
    # Too little past: the baseline's answer, untouched. And nothing older than the window is read.
    short = candles(RISING[: WINDOW - 1])
    assert analyst.propose("BTC/USDT", short) == baseline.propose("BTC/USDT", short)
    whole = candles(np.concatenate([np.full(300, 5000.0), np.append(RISING, e["floor"] - 3)]))
    assert analyst.propose("BTC/USDT", whole) == analyst.propose("BTC/USDT", whole.iloc[-WINDOW:])
    # The floor hangs from the highest close of the last week, not from an older and higher one.
    old_peak = RISING.copy()
    old_peak[200] = 5000.0
    assert analyst.propose("BTC/USDT", candles(old_peak)).evidence["top168"] == RISING[-1]


def test_the_timed_one_proposes_what_the_baseline_proposes_and_gives_up_only_after_two_days_not_ahead():
    analyst, baseline = TimeExitAnalyst(), SlowTrendAnalyst()
    for closes in (RISING, np.append(RISING, RISING[-1] - 2), np.append(RISING, RISING[-48] - 1), RISING[: WINDOW - 1]):
        assert analyst.propose("BTC/USDT", candles(closes)) == baseline.propose("BTC/USDT", candles(closes))
    waiting = Proposal("BTC/USDT", datetime(2026, 3, 1, tzinfo=UTC), "hold", 2 / 3, "price above EMA200", {"close": 100.0})
    assert analyst.name == "time-exit-v1" and analyst.gives_up(waiting, TWO_DAYS, 100.0) is True  # two days, and no higher than paid
    assert analyst.gives_up(waiting, TWO_DAYS, 99.99) is False  # ahead, however little
    assert analyst.gives_up(waiting, TWO_DAYS - timedelta(hours=1), 120.0) is False  # behind, but not two days yet
    assert analyst.gives_up(waiting, timedelta(days=9), 100.5) is True  # a trade that came all the way back
    # A proposal without a price is no reason to leave.
    assert analyst.gives_up(Proposal("BTC/USDT", waiting.candle, "hold", 0.0, "needs 400 candles"), timedelta(days=9), 100.0) is False


@pytest.fixture
def gate():
    config = safety.effective_config() | {"strategy": "SlowTrendTimed", "user_data_dir": safety.DEFAULT_CONFIG.parent}
    strategy = StrategyResolver.load_strategy(config | {"runmode": RunMode.BACKTEST})
    strategy.dp = None
    strategy.bot_start()
    return strategy


def test_the_gate_asks_only_the_analyst_that_opened_the_trade_and_can_only_leave(gate):
    now = datetime(2026, 3, 3, 12, tzinfo=UTC)
    candle = now - timedelta(hours=1)
    opened = SimpleNamespace(enter_tag="time-exit-v1", open_date_utc=now - TWO_DAYS, open_rate=100.0)

    def asked(action, close, trade=opened, at=now):
        gate.proposals["time-exit-v1"] = {("BTC/USDT", candle): Proposal("BTC/USDT", candle, action, 1.0, "said", {"close": close})}
        return gate.custom_exit("BTC/USDT", trade, at, close, 0.0)

    assert asked("hold", 99.0) == "gave_up" and asked("buy", 100.0) == "gave_up"
    assert asked("hold", 101.0) is None  # ahead
    assert asked("sell", 101.0) == "exit_signal" and asked("sell", 99.0) == "exit_signal"  # its own rules come first
    young = SimpleNamespace(enter_tag="time-exit-v1", open_date_utc=now - timedelta(hours=47), open_rate=100.0)
    assert asked("hold", 99.0, young) is None
    # Minutes into the hour change nothing: the trade is old enough, and the last closed candle is the same.
    assert asked("hold", 99.0, at=now + timedelta(minutes=5)) == "gave_up"
    # A trade another analyst opened, or an hour with no proposal, is left alone.
    theirs = SimpleNamespace(enter_tag="rules-v2", open_date_utc=now - TWO_DAYS, open_rate=100.0)
    assert asked("hold", 99.0, theirs) is None
    assert gate.custom_exit("ETH/USDT", opened, now, 99.0, 0.0) is None
    # Also when that analyst sits in the same strategy and said nothing but "wait" this hour.
    gate.team.append(SimpleNamespace(name="rules-v2"))
    gate.proposals["rules-v2"] = {("BTC/USDT", candle): Proposal("BTC/USDT", candle, "hold", 0.0, "said", {"close": 99.0})}
    assert gate.custom_exit("BTC/USDT", theirs, now, 99.0, 0.0) is None and asked("hold", 99.0) == "gave_up"
    # An analyst that has no such answer is never asked: only its sale closes its trade.
    gate.team[0] = SimpleNamespace(name="time-exit-v1")
    assert asked("hold", 99.0) is None and asked("sell", 99.0) == "exit_signal"


def staged():
    """Prices built by hand, flat but for four break-outs, so that each way out has its moment.

    Two break-outs stall: a jump, a small step back, then two days and more of creeping up below the
    price paid, and only then a fall. Two run: a jump, forty hours of climbing, a step back of more
    than a day's range that stays far above the two-day low, a long pause, and then a fall.
    """
    close, level = np.full(1500, 1000.0), 1000.0
    for start, runs in ((500, False), (750, True), (1000, False), (1250, True)):
        if runs:
            close[start : start + 41] = level + 30 + 2 * np.arange(41)
            close[start + 41 : start + 110] = level + 60
            level += 50
        else:
            close[start] = level + 50
            close[start + 1 : start + 80] = level + 40 + 0.1 * np.arange(79)
            level += 30
        close[start + (110 if runs else 80) :] = level
    opened = np.concatenate([[close[0]], close[:-1]])
    return pd.DataFrame(
        {
            "date": pd.date_range("2026-01-01", periods=1500, freq="h", tz="UTC"),
            "open": opened,
            # Hours wide enough for a day's range to cover the costs the gate asks for.
            "high": np.maximum(opened, close) + 15,
            "low": np.minimum(opened, close) - 15,
            "close": close,
            "volume": 10.0,
        }
    )


@pytest.fixture
def stage(tmp_path):
    folder = tmp_path / "okx"
    folder.mkdir()
    for pair in Limits.pairs:
        get_datahandler(folder, "feather").ohlcv_store(pair, "1h", staged(), CandleType.SPOT)
    return folder


@pytest.mark.parametrize("strategy, analyst, added", [("SlowTrendTrail", "trail-exit-v1", "exit_signal"), ("SlowTrendTimed", "time-exit-v1", "gave_up")])
def test_an_added_way_out_only_ever_ends_a_trade_sooner(strategy, analyst, added, stage, instruments):  # noqa: F811
    data = stage
    base, _ = ran("AgentSlowTrend", data, instruments)
    trades, rows = ran(strategy, data, instruments)
    # Both runs wrote to the one journal, each under its analyst's name.
    assert {row["analyst"] for row in rows} == {"rules-v2", analyst}
    approved = [row for row in rows if row["approved"] and row["analyst"] == analyst]
    assert len(trades) == len(approved) > 0
    assert set(trades["exit_reason"]) <= {"exit_signal", "stop_loss", "force_exit", "gave_up"} and added in set(trades["exit_reason"])
    assert {row["exit_reason"] for row in approved if row["exit_reason"]} == set(trades["exit_reason"])
    # Where both entered at the same hour, the variant never stays longer, and at least once it leaves sooner.
    same = base.merge(trades, on=["pair", "open_date"], suffixes=("_base", "_new"))
    assert len(same) > 0 and (same["close_date_new"] <= same["close_date_base"]).all()
    assert (same["close_date_new"] < same["close_date_base"]).any()
    sooner = same[same["close_date_new"] < same["close_date_base"]]
    hours = sorted(set(sooner["open_date"].dt.strftime("%m-%d %H")))
    start = staged()["date"]
    if added == "gave_up":
        # Only the two break-outs that stalled, exactly two days after they were bought, and at a small loss.
        assert hours == [f"{start[at + 1]:%m-%d %H}" for at in (500, 1000)]
        assert set(sooner["exit_reason_new"]) == {"gave_up"} and set(same["exit_reason_base"]) == {"exit_signal"}
        assert (sooner["close_date_new"] - sooner["open_date"] == TWO_DAYS).all()
        assert sooner["profit_ratio_new"].between(-0.02, 0).all() and (sooner["profit_ratio_new"] > sooner["profit_ratio_base"]).all()
    else:
        # Only the two break-outs that ran, at the step back, and with more kept than the baseline kept.
        assert hours == [f"{start[at + 1]:%m-%d %H}" for at in (750, 1250)]
        assert (sooner["close_date_new"] == sooner["open_date"] + timedelta(hours=41)).all()
        assert (sooner["profit_ratio_new"] > sooner["profit_ratio_base"]).all() and (sooner["profit_ratio_base"] > 0).all()


@pytest.mark.parametrize("strategy", ["SlowTrendTrail", "SlowTrendTimed"])
def test_neither_looks_ahead(strategy, stage, instruments):  # noqa: F811
    found = lookahead.check(strategy, days=45, trades=4, data=stage, instruments=instruments)
    assert found["enough"] and not found["looks_ahead"], found
