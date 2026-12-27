"""Runs the real Freqtrade engine on invented prices. Proves the plumbing, not the strategy."""

import json
import sys

import numpy as np
import pandas as pd
import pytest
from freqtrade.data.history import get_datahandler
from freqtrade.enums import CandleType

from okx_agent import backtest, safety
from okx_agent.risk import Limits


sys.path.append(str(safety.DEFAULT_CONFIG.parent / "strategies"))
from EmaCrossDemo import EmaCrossDemo  # noqa: E402


def invented_candles(hours=1500):
    # Waves on a line rising enough for crosses to happen above the 200-hour average.
    hour = np.arange(hours)
    close = 1000 + hour * 0.4 + 40 * np.sin(hour / 40)
    opened = np.concatenate([[close[0]], close[:-1]])
    return pd.DataFrame(
        {
            "date": pd.date_range("2026-01-01", periods=hours, freq="h", tz="UTC"),
            "open": opened,
            "high": np.maximum(opened, close) + 1,
            "low": np.minimum(opened, close) - 1,
            "close": close,
            "volume": 10.0,
        }
    )


@pytest.fixture
def instruments(tmp_path):
    listed = [
        {
            "instId": f"{coin}-USDT", "instType": "SPOT", "baseCcy": coin, "quoteCcy": "USDT",
            "lotSz": "0.00000001", "minSz": "0.00001", "tickSz": "0.1", "state": "live",
        }
        for coin in ("BTC", "ETH")
    ]  # fmt: skip
    path = tmp_path / "instruments.json"
    path.write_text(json.dumps({"code": "0", "data": listed}))
    return path


def test_backtest_runs_offline_and_charges_costs(tmp_path, instruments, monkeypatch):
    def no_network(*args, **kwargs):
        raise AssertionError("the backtest tried to use the network")

    monkeypatch.setattr("socket.getaddrinfo", no_network)
    data = tmp_path / "okx"
    data.mkdir()
    for pair in Limits.pairs:
        get_datahandler(data, "feather").ohlcv_store(pair, "1h", invented_candles(), CandleType.SPOT)

    options = ["--strategy", "EmaCrossDemo", "--datadir", str(data), "--export", "none", "--cache", "none"]
    done = backtest.run(options, instruments)
    trades = done.all_bt_content["EmaCrossDemo"]["results"]

    assert len(trades) > 0 and not trades["is_short"].any()
    cost = float(backtest.COST)
    expected = trades["close_rate"] * (1 - cost) / (trades["open_rate"] * (1 + cost)) - 1
    assert trades["profit_ratio"].to_numpy() == pytest.approx(expected.to_numpy(), abs=1e-4)


def test_missing_instruments_file_says_what_to_do(tmp_path):
    with pytest.raises(FileNotFoundError, match="instType=SPOT"):
        backtest.run(["--strategy", "EmaCrossDemo"], tmp_path / "none.json")


def test_strategy_never_uses_future_candles():
    strategy, full = EmaCrossDemo({}), invented_candles()

    def signals(frame):
        frame = strategy.populate_indicators(frame.copy(), {})
        return strategy.populate_exit_trend(strategy.populate_entry_trend(frame, {}), {})

    whole = signals(full)
    assert whole["enter_long"].sum() > 0 and whole["exit_long"].sum() > 0
    for end in range(600, 1500, 90):
        cut = signals(full[:end])
        columns = [c for c in ("ema20", "ema50", "ema200", "enter_long", "exit_long") if c in cut]
        pd.testing.assert_frame_equal(cut[columns], whole[columns][:end])


def test_a_saved_result_is_never_handed_back_in_place_of_a_run(instruments):
    # Freqtrade's saved results do not know the gate or the risk limits, so they would outlive a change to them.
    config, _ = backtest.prepare(["--strategy", "EmaCrossDemo"], instruments)
    assert config["backtest_cache"] == "none"
