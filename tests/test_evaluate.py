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
            "amount": 0.5, "open_rate": 100.0, "close_rate": [108.3, 88.3, 102.3],
            "fee_open": 0.0015, "fee_close": 0.0015,
        }
    )  # fmt: skip
    found = evaluate.measure(trades, candles, dates[500], dates[900], stake=50)
    assert (found["trades"], found["wins"], found["profit"], found["drawdown"]) == (3, 2, -1.0, 6.0)
    window = candles["BTC/USDT"].iloc[500:901]
    assert found["hold"] == pytest.approx(50 * (window["close"].iloc[-1] / window["open"].iloc[0] - 1), abs=1e-4)
    assert sum(found["market"].values()) == pytest.approx(1, abs=1e-3)
    assert sum(part["trades"] for part in found["by_condition"].values()) == 3
    assert set(found["by_condition"]) <= set(found["market"])
    assert found["interval"] is None  # three trades say nothing about an average
    # Each trade paid 0.15% of what it bought and of what it sold.
    paid = 0.5 * 0.0015 * (100 + 108.3 + 100 + 88.3 + 100 + 102.3)
    assert found["costs"] == pytest.approx(paid, abs=1e-4)
    # Before costs the three trades lost 1 - 0.449 USDT, so no cost at all would have made them gain.
    assert found["breakeven"] == pytest.approx((-1.0 + paid) / (0.5 * 598.9), abs=1e-6) and found["breakeven"] < 0
    assert found["without_best"] is None  # too few trades to speak of its best ones
    empty = evaluate.measure(trades.iloc[:0], candles, dates[500], dates[900], stake=50)
    assert (empty["trades"], empty["profit"], empty["drawdown"], empty["by_condition"]) == (0, 0.0, 0.0, {})
    assert empty["interval"] is None


def test_the_range_of_an_average_trade_is_only_given_for_enough_trades():
    random = np.random.default_rng(5)
    clear, noisy = pd.Series(random.normal(1.0, 0.5, 60)), pd.Series(random.normal(0.2, 3.0, 60))
    low, high = evaluate.interval(clear)
    spread = 1.96 * clear.std() / np.sqrt(len(clear))  # what the textbook gives for trades that stand alone
    assert low == pytest.approx(clear.mean() - spread, abs=0.02) and high == pytest.approx(clear.mean() + spread, abs=0.02)
    assert low > 0
    low, high = evaluate.interval(noisy)
    assert low < 0 < high  # a gain like this one can come from chance alone
    assert evaluate.interval(clear) == evaluate.interval(clear)  # the same trades, the same answer
    assert evaluate.interval(clear.iloc[: evaluate.MIN_TRADES - 1]) is None
    assert evaluate.interval(pd.Series([2.0] * 40)) == [2.0, 2.0]


def many(profits):
    dates = pd.date_range("2026-01-20", periods=len(profits), freq="5h", tz="UTC")
    return pd.DataFrame(
        {
            "pair": "BTC/USDT", "open_date": dates, "close_date": dates + pd.Timedelta(hours=3),
            "profit_abs": profits, "amount": 1.0, "open_rate": 50.0,
            "close_rate": [50 + p + 0.15 for p in profits], "fee_open": 0.0015, "fee_close": 0.0015,
        }
    )  # fmt: skip


def test_costs_and_the_best_trades_show_how_thin_a_gain_is():
    candles = {"BTC/USDT": invented_candles()}
    dates = candles["BTC/USDT"]["date"]
    # Forty trades of 50 USDT: three large gains and many small losses.
    found = evaluate.measure(many([9.0, 8.0, 7.0] + [-0.5] * 37), candles, dates[400], dates.iloc[-1], stake=50)
    assert found["profit"] == 5.5 and found["without_best"] == pytest.approx(5.5 - 24.0)
    turnover = 40 * 50.0 + sum(50 + p + 0.15 for p in [9.0, 8.0, 7.0] + [-0.5] * 37)
    assert found["costs"] == pytest.approx(0.0015 * turnover, abs=1e-3)
    assert found["breakeven"] == pytest.approx((5.5 + 0.0015 * turnover) / turnover, abs=1e-6)
    # At that cost a side the same trades end at nothing; at twice the assumed cost they lose.
    assert 5.5 + found["costs"] - found["breakeven"] * turnover == pytest.approx(0, abs=1e-3)
    assert 0.0015 < found["breakeven"] < 0.003
    told = evaluate.report(
        {"id": 1, "strategy": "S", "version": "v", "data": "d", "change": "c", "test_uses": 0, "parent": None,
         "train": found, "test": found, "verdict": "may_be_chance"}
    )  # fmt: skip
    assert "without its 3 best trades: -18.50 USDT" in told
    assert f"costs paid {found['costs']:.2f} USDT; the result is zero at {found['breakeven']:.2%} a side" in told
    assert "at twice the assumed cost it loses" in told
    steady = evaluate.measure(many([1.0] * 40), candles, dates[400], dates.iloc[-1], stake=50)
    assert steady["without_best"] == 37.0 and steady["breakeven"] > 0.01
    lines = evaluate.report({"id": 2, "strategy": "S", "version": "v", "data": "d", "change": "c", "test_uses": 0,
                             "parent": None, "train": steady, "test": steady, "verdict": "candidate"})  # fmt: skip
    assert "at twice the assumed cost it loses" not in lines and "without its 3 best trades: +37.00" in lines


def test_prices_have_a_fingerprint_that_any_changed_number_changes():
    candles = {"BTC/USDT": invented_candles(), "ETH/USDT": invented_candles()}
    mark = evaluate.fingerprint(candles)
    assert len(mark) == 12 and mark == evaluate.fingerprint(dict(reversed(candles.items())))
    changed = {**candles, "ETH/USDT": candles["ETH/USDT"].copy()}
    changed["ETH/USDT"].loc[700, "close"] += 0.01
    assert evaluate.fingerprint(changed) != mark
    assert evaluate.fingerprint({**candles, "ETH/USDT": candles["ETH/USDT"].iloc[:-1]}) != mark
    assert evaluate.fingerprint({"BTC/USDT": candles["BTC/USDT"]}) != mark


@pytest.mark.parametrize(
    ("train", "test", "trades", "low", "expected"),
    [
        (5, 5, 30, 0.01, "candidate"),
        (5, 5, 30, 0.0, "may_be_chance"),
        (5, 5, 30, -0.2, "may_be_chance"),
        (5, 5, 29, None, "too_few_trades"),
        (5, -1, 30, -0.3, "good_only_on_seen"),
        (5, 0, 30, -0.1, "good_only_on_seen"),
        (-5, -1, 30, -0.3, "fails"),
        (-5, 5, 30, 0.01, "inconsistent"),
    ],
)
def test_the_verdict_needs_enough_trades_and_a_gain_beyond_chance(train, test, trades, low, expected):
    kept = {"profit": test, "trades": trades, "interval": None if low is None else [low, low + 1]}
    assert evaluate.verdict({"profit": train}, kept) == expected


def part(first="2026-01-01", profit=1.0):
    return {"first": first, "last": "2026-02-01", "profit": profit, "trades": 40}


def test_memory_counts_how_many_other_versions_a_test_period_has_judged():
    one = memory.record("S", "v1", "d1", "first idea", part(), part(), "candidate")
    two = memory.record("S", "v2", "d1", "second idea", part(), part(), "fails", parent=one["id"])
    other = memory.record("S", "v2", "d2", "new data", part(), part("2026-03-01"), "fails")
    again = memory.record("S", "v2", "d1", "the second idea once more", part(), part(), "fails")
    third = memory.record("S", "v3", "d1", "third idea", part(), part(), "fails")
    # Measuring the same code twice is not a second look; a new idea is.
    assert [e["test_uses"] for e in (one, two, other, again, third)] == [0, 1, 0, 1, 2]
    assert list(memory.experiments()) == [1, 2, 3, 4, 5] and memory.experiments()[2]["parent"] == 1
    assert memory.experiments()[1]["test"]["profit"] == 1.0 and (one["data"], other["data"]) == ("d1", "d2")


def test_a_journal_from_before_fingerprints_still_opens():
    db = sqlite3.connect(journal.JOURNAL)
    db.execute(
        "CREATE TABLE experiments (id INTEGER PRIMARY KEY, created TEXT NOT NULL, strategy TEXT NOT NULL,"
        " version TEXT NOT NULL, parent INTEGER, change TEXT NOT NULL, train TEXT NOT NULL, test TEXT NOT NULL,"
        " test_uses INTEGER NOT NULL, verdict TEXT NOT NULL)"
    )
    db.execute("INSERT INTO experiments VALUES (1,'t','S','v0',NULL,'old','{\"profit\": 1}','{\"profit\": 2}',0,'fails')")
    db.commit()
    db.close()
    old = memory.experiments()[1]
    new = memory.record("S", "v1", "d1", "new", part(), part(), "fails", parent=1)
    assert old["data"] is None and new["data"] == "d1"
    told = evaluate.report(new | {"train": full(), "test": full()}, old)
    assert "cannot be compared" in told and "Against experiment" not in told


def full(profit=1.0, trades=40, interval=(-0.2, 0.4)):
    return {
        "first": "2026-01-01T00:00:00+00:00", "last": "2026-02-01T00:00:00+00:00", "trades": trades, "wins": 9,
        "profit": profit, "drawdown": 2.0, "hold": 3.0, "market": {}, "by_condition": {},
        "interval": interval and list(interval), "costs": 6.0, "breakeven": 0.0019, "without_best": -3.0,
    }  # fmt: skip


def test_the_report_gives_the_range_and_compares_only_on_the_same_prices():
    base = {"id": 2, "strategy": "S", "version": "v", "change": "c", "test_uses": 0, "parent": 1, "data": "abc"}
    found = base | {"train": full(), "test": full(trades=12, interval=None), "verdict": "too_few_trades"}
    told = evaluate.report(found, found | {"id": 1, "test": full(profit=0.25)})
    assert "prices abc" in told and "between -0.20 and +0.40 USDT" in told
    assert "too few trades to give a range" in told
    assert "Against experiment 1 on the test period: +0.75 USDT, -28 trades" in told
    elsewhere = evaluate.report(found, found | {"id": 1, "data": "other"})
    assert "Experiment 1 was measured on other prices" in elsewhere and "Against" not in elsewhere
    assert "MAY BE CHANCE" in evaluate.report(found | {"verdict": "may_be_chance"})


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
    assert again["test_uses"] == 0 and again["version"] == found["version"]
    assert again["test"] == test and "Against experiment 1" in evaluate.report(again, found)
    assert len(found["data"]) == 12 and again["data"] == found["data"]

    # One changed price in the files is another set of prices, and is not compared with the old result.
    handler = get_datahandler(data, "feather")
    moved = handler.ohlcv_load("ETH/USDT", "1h", CandleType.SPOT)
    moved.loc[len(moved) - 5, "volume"] += 1.0
    handler.ohlcv_store("ETH/USDT", "1h", moved, CandleType.SPOT)
    later = evaluate.run("AgentStrategy", "after a correction", found["id"], data=data, instruments=instruments)
    assert later["data"] != found["data"] and "cannot be compared" in evaluate.report(later, found)
