"""The two strategies of the new generation and their portfolio. Invented prices: this proves the rules and the plumbing, not a gain."""

import sqlite3
import sys

import numpy as np
import pandas as pd
import pytest
from freqtrade.data.history import get_datahandler
from freqtrade.enums import CandleType
from test_backtest import instruments  # noqa: F401

from okx_agent import backtest, journal, lookahead, safety
from okx_agent.analyst import WINDOW
from okx_agent.risk import Limits


sys.path.append(str(safety.DEFAULT_CONFIG.parent / "strategies"))
from RegimeTrend import RegimeTrendAnalyst  # noqa: E402
from SqueezeBreakout import SqueezeBreakoutAnalyst  # noqa: E402


def candles(close, volume=10.0):
    close = np.asarray(close, dtype=float)
    opened = np.concatenate([[close[0]], close[:-1]])
    return pd.DataFrame(
        {
            "date": pd.date_range("2026-01-01", periods=len(close), freq="h", tz="UTC"),
            "open": opened,
            "high": np.maximum(opened, close) + 1,
            "low": np.minimum(opened, close) - 1,
            "close": close,
            "volume": volume,
        }
    )


def test_the_trend_is_bought_only_at_a_new_week_high_in_a_rising_market():
    analyst, rising = RegimeTrendAnalyst(), 1000 + np.arange(500) * 0.5
    found = analyst.propose("BTC/USDT", candles(rising))
    assert (found.action, found.confidence) == ("buy", 1.0) and found.candle == candles(rising)["date"].iloc[-1]
    e = found.evidence
    assert (e["high168"], e["top168"]) == (rising[-2], rising[-1]) and 0.005 < e["reach"] < 0.02
    assert e["floor"] == pytest.approx(e["top168"] * (1 - e["reach"]), abs=1e-3)
    short = analyst.propose("BTC/USDT", candles(rising[: WINDOW - 1]))
    assert (short.action, short.reason) == ("hold", f"needs {WINDOW} candles")
    # Rising, but the newest close is no new high: it waits.
    paused = analyst.propose("BTC/USDT", candles(np.append(rising, rising[-1] - 2)))
    assert (paused.action, paused.confidence, paused.reason) == ("hold", 0.5, "the market is rising")
    # A new high while the long average still falls is not a rising market, and the gate would refuse it too.
    jump = analyst.propose("BTC/USDT", candles(np.append(2000 - np.arange(500) * 0.5, 1900)))
    assert jump.action == "hold" and jump.confidence == 0.5 < Limits.min_confidence and "rising" not in jump.reason


def test_the_trend_is_left_a_day_s_range_below_the_top_or_when_the_market_turns_down():
    analyst, rising = RegimeTrendAnalyst(), 1000 + np.arange(500) * 0.5
    floor = analyst.propose("BTC/USDT", candles(rising)).evidence["floor"]
    # The floor moves a little with the newest hour, so step clearly to either side of it.
    fallen = analyst.propose("BTC/USDT", candles(np.append(rising, floor - 3)))
    assert (fallen.action, fallen.reason) == ("sell", "close a usual day's range below the week's highest close")
    assert analyst.propose("BTC/USDT", candles(np.append(rising, floor + 3))).action == "hold"
    falling = analyst.propose("BTC/USDT", candles(2000 - np.arange(500) * 0.5))
    assert (falling.action, falling.reason) == ("sell", "the market turned down")
    # It reads nothing older than its window.
    whole = candles(np.concatenate([np.full(300, 5000.0), rising]))
    assert analyst.propose("BTC/USDT", whole) == analyst.propose("BTC/USDT", whole.iloc[-WINDOW:])


def quiet_then(last, *, before=5.0, quiet=0.2, volume=30.0, line=0.0):
    """A noisy stretch, then 39 quiet hours, then one last close. `line` is how much the price falls an hour."""
    random = np.random.default_rng(3)
    close = 1000 + np.concatenate([random.normal(0, before, 460), random.normal(0, quiet, 39)]) - line * np.arange(499)
    frame = candles(np.append(close, close[-1] + last))
    frame.loc[frame.index[-1], "volume"] = volume
    return frame


def test_a_break_out_of_a_quiet_stretch_is_bought_only_with_volume_in_a_liquid_market_that_is_not_falling():
    analyst = SqueezeBreakoutAnalyst()
    found = analyst.propose("BTC/USDT", quiet_then(+10))
    e = found.evidence
    assert (found.action, found.confidence) == ("buy", 1.0), found
    assert e["narrowest12"] <= e["narrow_fifth168"] and e["close"] > e["upper20"] > e["mean20"]
    assert (e["volume"], e["volume24"]) == (30.0, 10.0) and e["turnover24"] > e["turnover_usual"]
    assert analyst.propose("BTC/USDT", quiet_then(+10).iloc[-(WINDOW - 1) :]).reason == f"needs {WINDOW} candles"

    def missing(frame):
        proposal = analyst.propose("BTC/USDT", frame)
        assert proposal.action == "hold" and proposal.confidence == 0.8, proposal
        return proposal.reason

    assert "volume" not in missing(quiet_then(+10, volume=14.0))  # under 1.5 times the usual volume
    inside = analyst.propose("BTC/USDT", quiet_then(+0.5))  # a move, but not out of the band
    assert inside.action == "hold" and "upper band" not in inside.reason and "squeeze" in inside.reason
    assert "squeeze" not in missing(quiet_then(+30, before=0.2, quiet=5.0))  # the same move out of a noisy stretch
    thin = quiet_then(+10)
    thin.loc[thin.index[-24:], "volume"] = [1.0] * 23 + [3.0]  # a day with a tenth of the usual trading
    assert "turnover" not in missing(thin)
    assert "not falling" not in missing(quiet_then(+18, line=0.5))  # a jump, far below a falling long average


def test_a_break_out_is_left_below_its_20_hour_mean_and_reads_nothing_older_than_its_window():
    analyst = SqueezeBreakoutAnalyst()
    back = analyst.propose("BTC/USDT", quiet_then(-3))
    assert (back.action, back.reason) == ("sell", "close below its 20-hour mean")
    whole = pd.concat([quiet_then(+10).assign(close=5000.0, volume=99.0).iloc[:300], quiet_then(+10)], ignore_index=True)
    whole["date"] = pd.date_range("2026-01-01", periods=len(whole), freq="h", tz="UTC")
    assert analyst.propose("BTC/USDT", whole) == analyst.propose("BTC/USDT", whole.iloc[-WINDOW:])


def invented():
    """Prices in which both strategies find something to buy and something to leave.

    Long waves on a rising line, for the trend to be entered and left, with quiet stretches that end in a jump.
    """
    hour, random = np.arange(1500), np.random.default_rng(7)
    close = 1000 + hour * 0.4 + 80 * np.sin(hour / 30) + random.normal(0, 4, 1500)
    volume = random.uniform(5, 15, 1500)
    for start in range(450, 1450, 110):
        close[start : start + 40] = close[start] + np.sin(np.arange(40)) * 0.3
        close[start + 40 :] += 25 - (close[start + 40] - close[start])  # the jump, and all later prices with it
        volume[start + 40] *= 4
    opened = np.concatenate([[close[0]], close[:-1]])
    return pd.DataFrame(
        {
            "date": pd.date_range("2026-01-01", periods=1500, freq="h", tz="UTC"),
            "open": opened,
            # Hours wide enough for a day's range to cover the costs the gate asks for.
            "high": np.maximum(opened, close) + 13,
            "low": np.minimum(opened, close) - 13,
            "close": close,
            "volume": volume,
        }
    )


@pytest.fixture
def data(tmp_path):
    folder = tmp_path / "okx"
    folder.mkdir()
    for pair in ("BTC/USDT", "ETH/USDT"):
        get_datahandler(folder, "feather").ohlcv_store(pair, "1h", invented(), CandleType.SPOT)
    return folder


def ran(strategy, data, instruments):  # noqa: F811
    options = ["--strategy", strategy, "--datadir", str(data), "--export", "none", "--cache", "none"]
    trades = backtest.run(options, instruments).all_bt_content[strategy]["results"]
    db = sqlite3.connect(journal.JOURNAL)
    db.row_factory = sqlite3.Row
    rows = db.execute("SELECT * FROM decisions").fetchall()
    db.close()
    return trades, rows


@pytest.mark.parametrize(
    "strategy, analysts",
    [
        ("RegimeTrend", {"regime-trend-v1"}),
        ("SqueezeBreakout", {"squeeze-breakout-v1"}),
        ("Portfolio", {"regime-trend-v1", "squeeze-breakout-v1"}),
    ],
)
def test_every_trade_passed_the_gate_and_is_in_the_journal(strategy, analysts, data, instruments):  # noqa: F811
    trades, rows = ran(strategy, data, instruments)
    approved = [row for row in rows if row["approved"]]
    assert len(trades) == len(approved) > 0 and {row["analyst"] for row in rows} == analysts
    assert set(trades["enter_tag"]) == analysts == {row["analyst"] for row in approved}
    assert all(row["confidence"] == 1.0 for row in approved)
    assert set(trades["exit_reason"]) <= {"exit_signal", "stop_loss", "force_exit"}
    # Both coins move as one here, so together they never hold more than linked pairs may.
    assert trades["stake_amount"].max() <= Limits.max_stake + 1e-9
    for opened in trades["open_date"]:
        held = trades[(trades["open_date"] <= opened) & (trades["close_date"] > opened)]
        assert held["stake_amount"].sum() <= Limits.max_linked_exposure * 1.001


def test_in_the_portfolio_each_strategy_closes_only_its_own_trades(data, instruments):  # noqa: F811
    trades, _ = ran("Portfolio", data, instruments)
    alone = {name: ran(name, data, instruments)[0] for name in ("RegimeTrend", "SqueezeBreakout")}
    # A trade that the portfolio opened at the same hour as a strategy alone ends where that strategy ends it,
    # unless the stop loss or the end of the prices came first.
    compared = 0
    for name, tag in (("RegimeTrend", "regime-trend-v1"), ("SqueezeBreakout", "squeeze-breakout-v1")):
        mine = trades[(trades["enter_tag"] == tag) & (trades["exit_reason"] == "exit_signal")]
        both = mine.merge(alone[name], on=["pair", "open_date"], suffixes=("", "_alone"))
        compared += len(both)
        assert (both["close_date"] == both["close_date_alone"]).all()
    assert compared > 0


@pytest.mark.parametrize("strategy", ["RegimeTrend", "SqueezeBreakout", "Portfolio"])
def test_none_of_them_looks_ahead(strategy, data, instruments):  # noqa: F811
    found = lookahead.check(strategy, days=45, trades=4, data=data, instruments=instruments)
    assert found["enough"] and not found["looks_ahead"], found
    assert found["changed"] == {"entries": 0, "exits": 0, "columns": []}
