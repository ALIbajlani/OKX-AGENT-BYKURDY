"""Analyst 1 of phase 2. Invented prices: this proves the rules and the plumbing, not a gain."""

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
from RegimeVolatility import RegimeVolatilityAnalyst, rank, regime  # noqa: E402


def candles(close, swing=1.0, volume=10.0):
    close = np.asarray(close, dtype=float)
    opened = np.concatenate([[close[0]], close[:-1]])
    return pd.DataFrame({
        "date": pd.date_range("2026-01-01", periods=len(close), freq="h", tz="UTC"), "open": opened,
        "high": np.maximum(opened, close) + swing, "low": np.minimum(opened, close) - swing, "close": close, "volume": volume,
    })  # fmt: skip


@pytest.fixture
def data(tmp_path):
    folder = tmp_path / "okx"
    folder.mkdir()
    for pair in Limits.pairs:
        get_datahandler(folder, "feather").ohlcv_store(pair, "1h", invented(), CandleType.SPOT)
    return folder


MARKET = {"close": 110.0, "ema200": 100.0, "ema200_day_ago": 99.0, "adx": 30.0, "structure": 1.0, "burst": 1.0, "range_rank": 0.5}


@pytest.mark.parametrize(
    "changed, named",
    [
        ({}, "strong trend"),
        ({"adx": 22.0}, "weak trend"),  # the trend is there, and not strong
        ({"structure": 0.0}, "weak trend"),
        ({"adx": 15.0, "structure": 0.0}, "range"),
        ({"close": 90.0}, "range"),  # under its long average, whatever the strength
        ({"ema200_day_ago": 101.0}, "range"),
        ({"range_rank": 0.9}, "high volatility"),
        ({"burst": 2.0}, "unstable"),
        ({"burst": 2.0, "range_rank": 0.95}, "unstable"),  # the first that applies names it
        ({"burst": float("nan")}, "unstable"),  # what cannot be measured is never called calm
        ({"range_rank": float("nan")}, "high volatility"),
    ],
)
def test_the_market_is_named_from_the_numbers_alone(changed, named):
    assert regime(MARKET | changed) == named


def test_a_value_is_ranked_among_those_of_its_window():
    assert rank(np.array([1.0, 2.0, 3.0, 4.0])) == 1.0 and rank(np.array([4.0, 3.0, 2.0, 1.0])) == 0.25
    assert rank(np.array([np.nan, np.nan, 2.0, 1.0])) == 0.5  # the hours an average has no value for are not counted
    assert np.isnan(rank(np.array([1.0, np.nan]))) and np.isnan(rank(np.array([np.nan])))


def test_it_buys_what_the_baseline_buys_while_the_market_is_a_trend():
    analyst, rising = RegimeVolatilityAnalyst(), 1000 + np.arange(500) * 0.5
    found = analyst.propose("BTC/USDT", candles(rising))
    assert found.action == "buy" and found.reason.startswith("market: strong trend; price above EMA200")
    assert found.confidence in (0.8, 0.9, 1.0) and found.candle == candles(rising)["date"].iloc[-1]
    assert set(found.evidence) == {
        "close", "ema200", "ema200_day_ago", "high168", "low48", "adx", "range_rank", "band_rank", "burst",
        "volume_day", "volume_week", "structure",
    }  # fmt: skip
    short = analyst.propose("BTC/USDT", candles(rising[: WINDOW - 1]))
    assert (short.action, short.reason) == ("hold", f"needs {WINDOW} candles")
    # No new high of the week: it waits, as the baseline does.
    paused = analyst.propose("BTC/USDT", candles(np.append(rising, rising[-1] - 2)))
    assert paused.action == "hold" and SlowTrendAnalyst().propose("BTC/USDT", candles(np.append(rising, rising[-1] - 2))).action == "hold"


def test_a_purchase_of_the_baseline_is_not_taken_in_a_market_that_is_no_trend():
    analyst, baseline = RegimeVolatilityAnalyst(), SlowTrendAnalyst()
    # A calm rise that ends in a day ten times as restless as its week, the last hour a new high.
    rising = 1000 + np.arange(500) * 0.5
    wild = rising.copy()
    wild[-24:] += np.tile([30.0, -30.0], 12)
    wild[-1] = wild.max() + 5
    prices = candles(wild)
    assert baseline.propose("BTC/USDT", prices).action == "buy"
    found = analyst.propose("BTC/USDT", prices)
    assert found.action == "hold" and found.reason.startswith("market: unstable") and found.evidence["burst"] > 2
    assert found.confidence < Limits.min_confidence  # and the gate would refuse it as well


def test_it_leaves_where_the_baseline_leaves_whatever_the_market_is_called():
    analyst, baseline = RegimeVolatilityAnalyst(), SlowTrendAnalyst()
    rising = 1000 + np.arange(500) * 0.5
    for fall in (rising[-49] - 1, 500.0):  # just under the two-day low, and a crash that makes the market unstable
        prices = candles(np.append(rising, fall))
        found = analyst.propose("BTC/USDT", prices)
        assert found.action == baseline.propose("BTC/USDT", prices).action == "sell" and found.confidence == 1.0
        assert found.reason.startswith("close below the lowest close of the last 48 hours; market: ")


def test_it_proposes_a_purchase_only_where_the_baseline_does_and_leaves_exactly_where_it_leaves():
    analyst, baseline, prices = RegimeVolatilityAnalyst(), SlowTrendAnalyst(), invented()
    bought = both = 0
    for end in range(WINDOW, len(prices) + 1, 3):
        seen = prices.iloc[end - WINDOW : end]
        mine, theirs = analyst.propose("BTC/USDT", seen).action, baseline.propose("BTC/USDT", seen).action
        assert (mine == "sell") == (theirs == "sell") and (mine != "buy" or theirs == "buy")
        bought, both = bought + (theirs == "buy"), both + (mine == "buy")
    assert bought >= both > 0  # never one more than the baseline; that it takes some away is shown above


def test_every_trade_passed_the_gate_with_a_confidence_that_differs(data, instruments):  # noqa: F811
    assert gated.ungated("RegimeVolatility") == []
    trades, rows = ran("RegimeVolatility", data, instruments)
    approved = [row for row in rows if row["approved"]]
    assert len(trades) == len(approved) > 0 and {row["analyst"] for row in rows} == {"regime-volatility-v1"}
    assert {row["confidence"] for row in approved} <= {0.8, 0.9, 1.0}
    assert all(row["reason"].startswith("market: ") and row["facts"] and row["decision_id"] for row in rows)
    assert set(trades["exit_reason"]) <= {"exit_signal", "stop_loss", "force_exit"}


def test_it_does_not_look_ahead(data, instruments):  # noqa: F811
    found = lookahead.check("RegimeVolatility", days=45, trades=4, data=data, instruments=instruments)
    assert found["enough"] and not found["looks_ahead"], found
    assert found["changed"] == {"entries": 0, "exits": 0, "columns": []}
