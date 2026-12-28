"""Analyst 3 of phase 2. Invented prices: this proves the rules and the plumbing, not a gain."""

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
import SlowTrendML as ml  # noqa: E402
from AgentSlowTrend import SlowTrendAnalyst  # noqa: E402


@pytest.fixture
def data(tmp_path):
    folder = tmp_path / "okx"
    folder.mkdir()
    for pair in Limits.pairs:
        get_datahandler(folder, "feather").ohlcv_store(pair, "1h", invented(), CandleType.SPOT)
    return folder


def test_the_model_proposes_nothing_of_its_own_and_can_only_lower_the_confidence_of_a_purchase():
    prices, analyst, baseline = invented(), ml.SlowTrendMLAnalyst(), SlowTrendAnalyst()
    bought = objected = 0
    for end in range(WINDOW, 1500, 3):
        seen = prices.iloc[end - WINDOW : end]
        mine, theirs = analyst.propose("BTC/USDT", seen), baseline.propose("BTC/USDT", seen)
        assert mine.action == theirs.action  # buying, holding and leaving are the baseline's, hour for hour
        if mine.action != "buy":
            assert mine == theirs
            continue
        likely = mine.evidence["gain_likely"]
        assert 0 <= likely <= 1 and mine.confidence == pytest.approx(0.6 + 0.4 * likely) and mine.confidence <= theirs.confidence == 1.0
        assert (mine.confidence >= 0.8) == (likely >= 0.5)  # the gate's bar is the model's one half
        assert theirs.evidence.items() <= mine.evidence.items() and mine.reason.startswith(theirs.reason)
        bought, objected = bought + 1, objected + (mine.confidence < 0.8)
    assert bought > objected > 0


def test_the_same_400_hours_give_the_same_forecast_whatever_came_before_them():
    prices, analyst = invented(), ml.SlowTrendMLAnalyst()
    end = next(end for end in range(WINDOW, 1500) if analyst.propose("BTC/USDT", prices.iloc[end - WINDOW : end]).action == "buy")
    alone = analyst.propose("BTC/USDT", prices.iloc[end - WINDOW : end])
    assert ml.SlowTrendMLAnalyst().propose("BTC/USDT", prices.iloc[:end]) == alone  # earlier hours are not read
    assert analyst.propose("BTC/USDT", prices.iloc[end - WINDOW : end]) == alone  # and it remembers nothing between questions


def test_an_example_is_an_hour_whose_outcome_a_day_later_is_inside_the_window_and_its_numbers_read_only_its_past():
    prices = invented()
    close, volume = (prices[name].to_numpy(dtype=float)[:WINDOW] for name in ("close", "volume"))
    likely, examples, share = ml.forecast(close, volume)
    # The newest example is the hour a day before the last one, marked by the last close: the hour being decided
    # is never an example itself, and its close is known when the gate decides.
    assert examples == WINDOW - ml.PAST - ml.AHEAD and 0 < likely < 1
    gained = close[ml.PAST + ml.AHEAD :] > close[ml.PAST : -ml.AHEAD] * (1 + ml.COST)
    assert share == pytest.approx(gained.mean())
    # The numbers of an hour are the same whatever the prices after it.
    whole, cut = ml.numbers(close, volume), 300
    later = close.copy()
    later[cut:] *= 3
    assert np.array_equal(ml.numbers(later, volume)[:cut], whole[:cut], equal_nan=True)
    assert not np.array_equal(ml.numbers(later, volume)[cut:], whole[cut:], equal_nan=True)


def test_a_model_with_nothing_to_learn_from_says_nothing_and_the_purchase_stands():
    hour = np.arange(WINDOW)
    rising, volume = 1000 * 1.002**hour, np.full(WINDOW, 10.0)  # every example gained: nothing tells one from another
    assert ml.forecast(rising, volume) == (None, WINDOW - ml.PAST - ml.AHEAD, 1.0)
    assert ml.forecast(rising[:150], volume[:150])[0] is None  # too few examples
    prices = pd.DataFrame({
        "date": pd.date_range("2026-01-01", periods=WINDOW, freq="h", tz="UTC"), "open": rising, "high": rising + 1,
        "low": rising - 1, "close": rising, "volume": volume,
    })  # fmt: skip
    said = ml.SlowTrendMLAnalyst().propose("BTC/USDT", prices)
    assert said.action == "buy" and said.confidence == 0.8 and "the model has nothing to say" in said.reason


def test_a_window_with_a_missing_price_or_volume_teaches_nothing():
    prices = invented()
    close, volume = (prices[name].to_numpy(dtype=float)[:WINDOW] for name in ("close", "volume"))
    assert ml.forecast(close, volume)[0] is not None  # a window the model does speak about, with both kinds of example
    for at, value in ((200, np.nan), (-1, np.nan), (200, 0.0), (200, np.inf), (200, -5.0)):
        broken = close.copy()
        broken[at] = value
        assert ml.forecast(broken, volume) == (None, 0, 0.5), (at, value)
    silent = volume.copy()
    silent[200] = np.nan
    assert ml.forecast(close, silent) == (None, 0, 0.5)


def test_every_trade_passed_the_gate_and_objections_are_refusals_on_record(data, instruments):  # noqa: F811
    assert gated.ungated("SlowTrendML") == []
    trades, rows = ran("SlowTrendML", data, instruments)
    approved = [row for row in rows if row["approved"]]
    assert len(trades) == len(approved) > 0 and {row["analyst"] for row in rows} == {"slow-trend-ml-v1"}
    assert all(row["confidence"] >= 0.8 for row in approved)
    objected = [row for row in rows if row["confidence"] < 0.8]
    assert objected and all(not row["approved"] and "confidence too low" in row["risk_reasons"] for row in objected)
    assert all(row["facts"] and row["decision_id"] and "gain_likely" in row["evidence"] for row in rows)


def test_it_does_not_look_ahead(data, instruments):  # noqa: F811
    found = lookahead.check("SlowTrendML", days=45, trades=4, data=data, instruments=instruments)
    assert found["enough"] and not found["looks_ahead"], found
    assert found["changed"] == {"entries": 0, "exits": 0, "columns": []}
