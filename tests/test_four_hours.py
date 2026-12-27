"""The baseline's rule on four-hour candles: decided when one closes, traded on the hourly simulator. Invented prices."""

import sys

import numpy as np
import pandas as pd
import pytest
import talib
from test_backtest import instruments  # noqa: F401
from test_new_generation import candles, data, ran  # noqa: F401

from okx_agent import lookahead, safety
from okx_agent.analyst import WINDOW
from okx_agent.risk import Limits


sys.path.append(str(safety.DEFAULT_CONFIG.parent / "strategies"))
from AgentSlowTrend import SlowTrendAnalyst  # noqa: E402
from SlowTrend4h import FourHourTrendAnalyst  # noqa: E402


RISING = 1000 + np.arange(500) * 0.5  # its last hour is 19:00, the last hour of the candle that opened at 16:00
TOP = RISING[-1]


def then(*closes):
    """The rising prices, and the hours of the next four-hour candle after them."""
    return candles(np.append(RISING, closes))


def test_it_reads_the_closes_of_four_hour_candles_and_keeps_the_baseline_s_lengths_in_time():
    analyst = FourHourTrendAnalyst()
    found = analyst.propose("BTC/USDT", candles(RISING))
    assert analyst.name == "rules-v2-4h" and (found.action, found.confidence) == ("buy", 1.0)
    assert found.candle == candles(RISING)["date"].iloc[-1] and found.candle.hour == 19
    assert found.reason == SlowTrendAnalyst().propose("BTC/USDT", candles(RISING)).reason
    # The same numbers as from candles put together the usual way: 100 of them, the newest last.
    four = candles(RISING).set_index("date")["close"].resample("4h").last().to_numpy()[-100:]
    average = talib.EMA(four, 50)
    e = found.evidence
    assert (e["close"], e["high168"], e["low48"]) == (TOP, four[-43:-1].max(), four[-13:-1].min()) == (TOP, RISING[-5], RISING[-49])
    assert (e["ema200"], e["ema200_day_ago"]) == (round(average[-1], 6), round(average[-7], 6))
    # The candles are the clock's, not the file's: the same prices an hour later end inside a candle.
    late = candles(RISING)
    late["date"] += pd.Timedelta(hours=1)
    assert analyst.propose("BTC/USDT", late).reason == "waiting for the four-hour candle to close"
    assert analyst.propose("BTC/USDT", late.iloc[:-1]).evidence["close"] == RISING[-2]
    # A missing hour does not shift them either: the closes are still those of 03:00, 07:00, 11:00 and so on.
    holed = candles(RISING).drop(index=300)
    assert analyst.propose("BTC/USDT", holed).evidence["ema200"] == round(talib.EMA(RISING[99::4], 50)[-1], 6)


def test_between_two_closes_it_proposes_nothing():
    analyst, baseline = FourHourTrendAnalyst(), SlowTrendAnalyst()
    for hours in (1, 2, 3):
        waiting = analyst.propose("BTC/USDT", candles(RISING[:-hours]))
        assert (waiting.action, waiting.confidence, waiting.reason, waiting.evidence) == ("hold", 0.0, "waiting for the four-hour candle to close", {})
        assert baseline.propose("BTC/USDT", candles(RISING[:-hours])).action == "buy"
    # A jump that is gone before its candle closes: the hourly baseline buys it, this one never does.
    spike = then(TOP - 2, TOP + 30, TOP - 2, TOP - 2)
    assert baseline.propose("BTC/USDT", spike.iloc[:-2]).action == "buy"
    assert [analyst.propose("BTC/USDT", spike.iloc[: len(spike) - left]).action for left in (3, 2, 1, 0)] == ["hold"] * 4
    closed = analyst.propose("BTC/USDT", spike)
    assert closed.confidence == pytest.approx(2 / 3) and closed.confidence < Limits.min_confidence and "highest close" not in closed.reason
    # A jump that lasts to the close is bought, at the close.
    assert analyst.propose("BTC/USDT", then(TOP - 2, TOP - 2, TOP - 2, TOP + 30)).action == "buy"


def test_each_of_its_three_checks_can_stop_a_purchase():
    analyst = FourHourTrendAnalyst()
    # A higher four-hour close within the week: no new high. The same close eight days ago does not count.
    for hours_ago, action in ((100, "hold"), (172, "buy")):
        peaked = RISING.copy()
        peaked[-1 - hours_ago] = TOP + 50
        found = analyst.propose("BTC/USDT", candles(peaked))
        assert found.action == action and (found.evidence["high168"] == TOP + 50) == (action == "hold")
    # A jump to a new week high while the long average still falls.
    falling = 2000 - np.arange(500) * 0.5
    jump = analyst.propose("BTC/USDT", candles(np.append(falling, [falling[-1]] * 3 + [1900])))
    assert jump.action == "hold" and jump.reason == "price above EMA200; close above the highest close of the last 168 hours"
    assert jump.confidence == pytest.approx(2 / 3) and jump.confidence < Limits.min_confidence
    # A falling market that pauses just above its two-day low passes nothing.
    paused = analyst.propose("BTC/USDT", candles(np.append(falling[:-1], falling[-5] + 1)))
    assert (paused.action, paused.confidence, paused.reason) == ("hold", 0.0, "no check passed")


def test_it_leaves_at_a_two_day_low_of_four_hour_closes_only():
    analyst, baseline = FourHourTrendAnalyst(), SlowTrendAnalyst()
    low = RISING[-45]  # the lowest of the twelve four-hour closes before the candle that follows
    fallen = analyst.propose("BTC/USDT", then(TOP, TOP, TOP, low - 0.01))
    assert (fallen.action, fallen.confidence, fallen.reason) == ("sell", 1.0, "close below the lowest close of the last 48 hours")
    assert fallen.evidence["low48"] == low and analyst.propose("BTC/USDT", then(TOP, TOP, TOP, low + 0.01)).action == "hold"
    # A dip that is over before the candle closes: the hourly baseline leaves, this one stays.
    dip = then(TOP, low - 50, TOP - 2, TOP - 2)
    assert baseline.propose("BTC/USDT", dip.iloc[:-2]).action == "sell"
    assert [analyst.propose("BTC/USDT", dip.iloc[: len(dip) - left]).action for left in (3, 2, 1, 0)] == ["hold"] * 4


def test_it_needs_a_hundred_candles_and_reads_nothing_older():
    analyst = FourHourTrendAnalyst()
    short = analyst.propose("BTC/USDT", candles(RISING[: WINDOW - 4]))
    assert (short.action, short.confidence, short.reason) == ("hold", 0.0, "needs 100 four-hour candles")
    assert analyst.propose("BTC/USDT", candles(RISING[:WINDOW])).action == "buy"
    whole = candles(np.concatenate([np.full(300, 5000.0), RISING]))
    assert analyst.propose("BTC/USDT", whole) == analyst.propose("BTC/USDT", whole.iloc[-WINDOW:])
    assert analyst.propose("BTC/USDT", whole).evidence["high168"] == RISING[-5]


def test_its_trades_pass_the_gate_and_begin_and_end_where_a_four_hour_candle_opens(data, instruments):  # noqa: F811
    trades, rows = ran("SlowTrend4h", data, instruments)
    approved = [row for row in rows if row["approved"]]
    assert len(trades) == len(approved) > 0 and {row["analyst"] for row in rows} == {"rules-v2-4h"}
    assert all(row["confidence"] == 1.0 and "high168" in row["evidence"] for row in approved)
    assert all(pd.Timestamp(row["candle"]).hour % 4 == 3 for row in rows)
    assert (trades["open_date"].dt.hour % 4 == 0).all() and trades["stake_amount"].max() <= Limits.max_stake + 1e-9
    assert set(trades["exit_reason"]) <= {"exit_signal", "stop_loss", "force_exit"}
    by_rule = trades[trades["exit_reason"] == "exit_signal"]
    assert len(by_rule) > 0 and (by_rule["close_date"].dt.hour % 4 == 0).all()


def test_it_does_not_look_ahead(data, instruments):  # noqa: F811
    found = lookahead.check("SlowTrend4h", days=45, trades=4, data=data, instruments=instruments)
    assert found["enough"] and not found["looks_ahead"], found
