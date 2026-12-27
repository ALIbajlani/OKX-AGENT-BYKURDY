import sqlite3

import numpy as np
import pandas as pd
import pytest
from freqtrade.data.history import get_datahandler
from freqtrade.enums import CandleType
from test_agent import noisy_candles
from test_backtest import instruments, invented_candles  # noqa: F401

from okx_agent import evaluate, journal, memory, regime
from okx_agent.analyst import WINDOW


def drifting(move, hours=1200):
    random = np.random.default_rng(3)
    close = 1000 * np.exp(np.cumsum(move + random.normal(0, 0.004, hours)))
    return pd.DataFrame({"date": pd.date_range("2026-01-01", periods=hours, freq="h", tz="UTC"), "close": close})


def test_conditions_follow_the_market_and_never_use_the_future():
    rising, falling = regime.label(drifting(0.002)), regime.label(drifting(-0.002))
    assert (rising.iloc[:224] == "unknown").all() and rising.iloc[500] != "unknown"
    assert rising.iloc[500:].str.startswith("up").mean() > 0.9
    assert falling.iloc[500:].str.startswith("down").mean() > 0.9
    assert set(rising.iloc[500:].str.split(", ").str[1]) == {"calm", "wild"}
    whole = regime.label(drifting(0.0))
    for end in (300, 700, 1100):
        # EMA is computed from the start either way, so the past must come out the same.
        assert regime.label(drifting(0.0).iloc[:end]).equals(whole.iloc[:end])


def test_the_test_period_is_the_last_part_and_starts_at_midnight():
    candles = {"BTC/USDT": invented_candles()}
    first, cut, last = evaluate.periods(candles)
    assert first == candles["BTC/USDT"]["date"].iloc[WINDOW] and last == candles["BTC/USDT"]["date"].iloc[-1]
    assert cut == pd.Timestamp("2026-02-18", tz="UTC") and 0.29 < (last - cut) / (last - first) < 0.33
    holed = invented_candles(3000).drop(index=range(1000, 1200)).reset_index(drop=True)
    first, _, last = evaluate.periods({"BTC/USDT": invented_candles(3000), "ETH/USDT": holed})
    # Only what follows the hole is used, after the hours the analyst needs as its past.
    assert first == holed["date"].iloc[1000 + WINDOW] and last == holed["date"].iloc[-1]
    assert evaluate.unused({"BTC/USDT": invented_candles(3000)}) == []
    assert evaluate.unused({"ETH/USDT": holed}) == [
        "Candles before 2026-02-20 00:00 were not used, because of missing hours:",
        "ETH/USDT has no candles from 2026-02-11 16:00 to 2026-02-19 23:00",
    ]
    with pytest.raises(ValueError, match="too little"):
        evaluate.periods({"BTC/USDT": invented_candles(WINDOW + 40 * 24)})


def test_results_are_measured_beside_the_market():
    candles = {"BTC/USDT": invented_candles()}
    dates = candles["BTC/USDT"]["date"]
    trades = pd.DataFrame(
        {
            "pair": "BTC/USDT",
            "open_date": [dates[600], dates[700], dates[800]],
            "close_date": [dates[610], dates[710], dates[810]],
            "profit_abs": [4.0, -6.0, 1.0],
        }
    )
    found = evaluate.measure(trades, candles, dates[500], dates[900], stake=50)
    assert (found["trades"], found["wins"], found["profit"], found["drawdown"]) == (3, 2, -1.0, 6.0)
    window = candles["BTC/USDT"].iloc[500:901]
    assert found["hold"] == pytest.approx(50 * (window["close"].iloc[-1] / window["open"].iloc[0] - 1), abs=1e-4)
    assert sum(found["market"].values()) == pytest.approx(1, abs=1e-3)
    assert sum(part["trades"] for part in found["by_condition"].values()) == 3
    assert set(found["by_condition"]) <= set(found["market"])
    empty = evaluate.measure(trades.iloc[:0], candles, dates[500], dates[900], stake=50)
    assert (empty["trades"], empty["profit"], empty["drawdown"], empty["by_condition"]) == (0, 0.0, 0.0, {})


@pytest.mark.parametrize(
    ("train", "test", "trades", "expected"),
    [
        (5, 5, 30, "candidate"),
        (5, 5, 29, "too_few_trades"),
        (5, -1, 30, "good_only_on_seen"),
        (5, 0, 30, "good_only_on_seen"),
        (-5, -1, 30, "fails"),
        (-5, 5, 30, "inconsistent"),
    ],
)
def test_the_verdict_needs_enough_trades_and_a_gain_on_both_periods(train, test, trades, expected):
    assert evaluate.verdict({"profit": train}, {"profit": test, "trades": trades}) == expected


def part(first="2026-01-01", profit=1.0):
    return {"first": first, "last": "2026-02-01", "profit": profit, "trades": 40}


def test_memory_counts_how_often_a_test_period_was_used():
    one = memory.record("S", "v1", "first idea", part(), part(), "candidate")
    two = memory.record("S", "v2", "second idea", part(), part(), "fails", parent=one["id"])
    other = memory.record("S", "v2", "new data", part(), part("2026-03-01"), "fails")
    assert (one["test_uses"], two["test_uses"], other["test_uses"]) == (0, 1, 0)
    assert list(memory.experiments()) == [1, 2, 3] and memory.experiments()[2]["parent"] == 1
    assert memory.experiments()[1]["test"]["profit"] == 1.0


def test_a_real_run_keeps_the_periods_apart_and_is_remembered(tmp_path, instruments):  # noqa: F811
    data = tmp_path / "okx"
    data.mkdir()
    for pair in ("BTC/USDT", "ETH/USDT"):
        get_datahandler(data, "feather").ohlcv_store(pair, "1h", noisy_candles(), CandleType.SPOT)
    with pytest.raises(ValueError, match="no experiment 7"):
        evaluate.run("AgentStrategy", "x", 7, data=data, instruments=instruments)

    found = evaluate.run("AgentStrategy", "first look", data=data, instruments=instruments)
    assert found == memory.experiments()[1] and journal.label is None
    train, test = found["train"], found["test"]
    assert train["trades"] > 0 and test["trades"] > 0 and train["last"] < test["first"]
    assert found["verdict"] == "too_few_trades" and "NOT ENOUGH EVIDENCE" in evaluate.report(found)

    db = sqlite3.connect(journal.JOURNAL)
    runs = db.execute("SELECT run, min(candle), max(candle), sum(approved) FROM decisions GROUP BY run").fetchall()
    assert [name.split()[0] for name, *_ in runs] == ["experiment", "experiment"]
    (_, _, last_seen, bought), (_, first_kept, _, kept) = sorted(runs, key=lambda row: row[1])
    # Nothing in the first run was decided on a candle of the period kept aside, and the reverse.
    assert last_seen < test["first"] <= first_kept
    assert (bought, kept) == (train["trades"], test["trades"])

    again = evaluate.run("AgentStrategy", "same again", found["id"], data=data, instruments=instruments)
    assert again["test_uses"] == 1 and again["version"] == found["version"]
    assert again["test"] == test and "Against experiment 1" in evaluate.report(again, found)
