"""Analyst 2 of phase 2. Invented prices: this proves the rules and the plumbing, not a gain."""

import sys

import numpy as np
import pandas as pd
import pytest
from freqtrade.data.history import get_datahandler
from freqtrade.enums import CandleType
from test_backtest import instruments  # noqa: F401
from test_new_generation import invented, ran

from okx_agent import gated, lookahead, safety
from okx_agent.analyst import WINDOW
from okx_agent.risk import Limits


sys.path.append(str(safety.DEFAULT_CONFIG.parent / "strategies"))
from AgentSlowTrend import SlowTrendAnalyst  # noqa: E402
from TimeframeConsensus import HOURS, TimeframeConsensusAnalyst  # noqa: E402


def candles(close, start="2026-01-01"):
    close = np.asarray(close, dtype=float)
    opened = np.concatenate([[close[0]], close[:-1]])
    return pd.DataFrame({
        "date": pd.date_range(start, periods=len(close), freq="h", tz="UTC"), "open": opened,
        "high": np.maximum(opened, close) + 1, "low": np.minimum(opened, close) - 1, "close": close, "volume": 10.0,
    })  # fmt: skip


@pytest.fixture
def data(tmp_path):
    folder = tmp_path / "okx"
    folder.mkdir()
    for pair in Limits.pairs:
        get_datahandler(folder, "feather").ohlcv_store(pair, "1h", invented(), CandleType.SPOT)
    return folder


def test_it_buys_what_the_baseline_buys_while_the_four_hour_candles_agree():
    analyst, rising = TimeframeConsensusAnalyst(), 1000 + np.arange(500) * 0.5
    found = analyst.propose("BTC/USDT", candles(rising))
    assert found.action == "buy" and found.reason.startswith("the clocks agree; price above EMA200")
    assert found.confidence >= Limits.min_confidence and found.candle == candles(rising)["date"].iloc[-1]
    e = found.evidence
    assert e["close_4h"] > e["ema20_4h"] > e["ema50_4h"] and e["close_4h"] > e["close_4h_before"]
    short = analyst.propose("BTC/USDT", candles(rising[: WINDOW - 1]))
    assert (short.action, short.reason) == ("hold", f"needs {WINDOW} candles")


def test_a_purchase_of_the_baseline_is_not_taken_while_the_four_hour_candles_disagree():
    analyst, baseline = TimeframeConsensusAnalyst(), SlowTrendAnalyst()
    # A long rise, two and a half days of falling, and then one hour that jumps to a new high: the hourly rules are met,
    # the last closed four-hour candle still stands under its averages.
    line = np.concatenate([1000 + np.arange(500) * 0.5, 1250 - np.arange(1, 60) * 0.6])
    line = np.append(line, line.max() + 5)
    prices = candles(line, "2026-01-01 01:00")
    assert prices["date"].iloc[-1].hour % HOURS != HOURS - 1  # the jump is inside a four-hour candle that is still open
    assert baseline.propose("BTC/USDT", prices).action == "buy"
    found = analyst.propose("BTC/USDT", prices)
    assert found.action == "hold" and found.reason.startswith("the four-hour clock does not agree")
    assert found.evidence["close_4h"] < found.evidence["ema20_4h"]


def test_a_four_hour_candle_that_is_still_open_is_never_read():
    analyst, rising = TimeframeConsensusAnalyst(), 1000 + np.arange(520) * 0.5
    closed = candles(rising[:500], "2026-01-01 00:00")  # 500 hours from midnight end at 19:00, a four-hour close
    assert closed["date"].iloc[-1].hour % HOURS == HOURS - 1
    at_close = analyst.propose("BTC/USDT", closed).evidence
    slower = [name for name in at_close if "_4h" in name]
    for more, price in ((1, 5000.0), (2, 1.0), (3, 9999.0)):  # the hours after it, at any price at all
        line = np.append(rising[: 500 + more - 1], price)
        seen = analyst.propose("BTC/USDT", candles(line, "2026-01-01 00:00")).evidence
        assert {name: seen[name] for name in slower} == {name: at_close[name] for name in slower}
    # The fourth hour closes the next four-hour candle, and only then does the slower picture move.
    moved = analyst.propose("BTC/USDT", candles(np.append(rising[:503], 9999.0), "2026-01-01 00:00")).evidence
    assert moved["close_4h"] == 9999.0 and moved["close_4h_before"] == at_close["close_4h"]


def test_it_proposes_a_purchase_only_where_the_baseline_does_and_leaves_exactly_where_it_leaves():
    analyst, baseline, prices = TimeframeConsensusAnalyst(), SlowTrendAnalyst(), invented()
    bought = both = 0
    for end in range(WINDOW, len(prices) + 1, 3):
        seen = prices.iloc[end - WINDOW : end]
        mine, theirs = analyst.propose("BTC/USDT", seen), baseline.propose("BTC/USDT", seen)
        assert (mine.action == "sell") == (theirs.action == "sell") and (mine.action != "buy" or theirs.action == "buy")
        assert mine.action != "sell" or (mine.reason, mine.confidence) == (theirs.reason, 1.0)
        bought, both = bought + (theirs.action == "buy"), both + (mine.action == "buy")
    assert bought >= both > 0


def test_every_trade_passed_the_gate_and_is_in_the_journal(data, instruments):  # noqa: F811
    assert gated.ungated("TimeframeConsensus") == []
    trades, rows = ran("TimeframeConsensus", data, instruments)
    approved = [row for row in rows if row["approved"]]
    assert len(trades) == len(approved) > 0 and {row["analyst"] for row in rows} == {"timeframe-consensus-v1"}
    assert {row["confidence"] for row in approved} <= {0.8, 0.9, 1.0}
    assert all(row["facts"] and row["decision_id"] for row in rows)
    assert set(trades["exit_reason"]) <= {"exit_signal", "stop_loss", "force_exit"}


def test_it_does_not_look_ahead(data, instruments):  # noqa: F811
    found = lookahead.check("TimeframeConsensus", days=45, trades=4, data=data, instruments=instruments)
    assert found["enough"] and not found["looks_ahead"], found
    assert found["changed"] == {"entries": 0, "exits": 0, "columns": []}
