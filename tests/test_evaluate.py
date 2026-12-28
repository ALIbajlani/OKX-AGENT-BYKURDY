import sqlite3

import numpy as np
import pandas as pd
import pytest
from freqtrade.data.history import get_datahandler
from freqtrade.enums import CandleType
from test_agent import noisy_candles
from test_backtest import instruments, invented_candles  # noqa: F401

from okx_agent import backtest, evaluate, journal, memory, regime
from okx_agent.analyst import WINDOW
from okx_agent.risk import Limits


@pytest.fixture
def no_slip(monkeypatch):
    """For the tests that check other sums to the cent."""
    monkeypatch.setattr(backtest, "SLIP", 0.0)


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


@pytest.mark.usefixtures("no_slip")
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
    # The 401 hours in four equal stretches: one trade opened in each of the first three.
    assert [(piece["trades"], piece["profit"]) for piece in found["parts"]] == [(1, 4.0), (1, -6.0), (1, 1.0), (0, 0.0)]
    assert [piece["first"] for piece in found["parts"]] == [dates[at].isoformat() for at in (500, 600, 700, 800)]
    empty = evaluate.measure(trades.iloc[:0], candles, dates[500], dates[900], stake=50)
    assert (empty["trades"], empty["profit"], empty["drawdown"], empty["by_condition"]) == (0, 0.0, 0.0, {})
    assert empty["interval"] is None and [piece["trades"] for piece in empty["parts"]] == [0, 0, 0, 0]


@pytest.mark.usefixtures("no_slip")
def test_a_gain_from_one_stretch_of_time_is_said_to_be_so():
    candles = {"BTC/USDT": invented_candles()}
    dates = candles["BTC/USDT"]["date"]
    # Forty trades from hour 456 on, five hours apart: the first ten gain much, the rest lose a little.
    lumpy = evaluate.measure(many([5.0] * 10 + [-0.5] * 30), candles, dates[456], dates[456 + 799], stake=50)
    assert [(piece["trades"], piece["profit"]) for piece in lumpy["parts"]] == [(40, 35.0), (0, 0.0), (0, 0.0), (0, 0.0)]
    spread = many([5.0] * 10 + [-0.5] * 30)
    spread["open_date"] = pd.date_range(dates[456], periods=40, freq="20h")
    lumpy = evaluate.measure(spread, candles, dates[456], dates[456 + 799], stake=50)
    assert [(piece["trades"], piece["profit"]) for piece in lumpy["parts"]] == [(10, 50.0), (10, -5.0), (10, -5.0), (10, -5.0)]
    assert sum(piece["profit"] for piece in lumpy["parts"]) == lumpy["profit"] == 35.0
    base = {"id": 1, "strategy": "S", "version": "v", "data": "d", "change": "c", "test_uses": 0, "parent": None}
    told = evaluate.report(base | {"train": lumpy, "test": {"first": "2026-03-01", "last": "2026-04-01"}, "verdict": "may_look"})
    assert "in 4 equal stretches of time: +50.00 (10 trades), -5.00 (10 trades), -5.00 (10 trades), -5.00 (10 trades)" in told
    assert "It gained in 1 of 4, so the gain came from only a part of the period." in told
    steady = many([1.0] * 40)
    steady["open_date"] = pd.date_range(dates[456], periods=40, freq="20h")
    steady = evaluate.measure(steady, candles, dates[456], dates[456 + 799], stake=50)
    told = evaluate.report(base | {"train": steady, "test": steady, "verdict": "candidate"})
    assert told.count("It gained in 4 of 4.") == 2 and "only a part" not in told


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


def test_every_further_look_leaves_luck_less_room():
    # The first look has the usual room; all the looks there could ever be share what is allowed.
    assert memory.chance(1) == memory.ALLOWED / 2
    assert memory.ALLOWED * 0.999 < sum(memory.chance(look) for look in range(1, 5000)) <= memory.ALLOWED
    random = np.random.default_rng(5)
    noisy = pd.Series(random.normal(0.3, 1.0, 60))
    bars = [evaluate.bar(noisy, look) for look in (1, 2, 3, 10)]
    assert bars[0] == evaluate.interval(noisy)[0] and bars == sorted(bars, reverse=True) and bars[0] > bars[3]
    # What the textbook gives when luck gets 5% / (10 x 11) of room: 3.32 standard errors below the mean.
    assert bars[3] == pytest.approx(noisy.mean() - 3.32 * noisy.std() / np.sqrt(60), abs=0.04)
    assert evaluate.bar(noisy.iloc[:29], 1) is None


def many(profits):
    dates = pd.date_range("2026-01-20", periods=len(profits), freq="5h", tz="UTC")
    return pd.DataFrame(
        {
            "pair": "BTC/USDT", "open_date": dates, "close_date": dates + pd.Timedelta(hours=3),
            "profit_abs": profits, "amount": 1.0, "open_rate": 50.0,
            "close_rate": [50 + p + 0.15 for p in profits], "fee_open": 0.0015, "fee_close": 0.0015,
        }
    )  # fmt: skip


@pytest.mark.usefixtures("no_slip")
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
    assert f"costs paid {found['costs']:.2f} USDT, 0.00 of them to slippage; the result is zero at" in told
    assert f"at {found['breakeven']:.2%} a side (it paid 0.15%); at twice that cost it loses" in told
    # Forty trades: 5.5 USDT in all, and 24 gained against 18.5 lost.
    assert found["expectancy"] == pytest.approx(5.5 / 40) and found["profit_factor"] == pytest.approx(24 / 18.5, abs=1e-3)
    assert "a trade is worth +0.14 USDT on average; it gained 1.30 USDT for every USDT it lost" in told
    steady = evaluate.measure(many([1.0] * 40), candles, dates[400], dates.iloc[-1], stake=50)
    assert steady["without_best"] == 37.0 and steady["breakeven"] > 0.01
    lines = evaluate.report({"id": 2, "strategy": "S", "version": "v", "data": "d", "change": "c", "test_uses": 0,
                             "parent": None, "train": steady, "test": steady, "verdict": "candidate"})  # fmt: skip
    assert "at twice that cost it loses" not in lines and "without its 3 best trades: +37.00" in lines
    assert steady["profit_factor"] is None and "a trade is worth +1.00 USDT on average; it never lost" in lines


def test_every_fill_loses_a_share_of_the_price_range_of_its_hour():
    frame = invented_candles()
    dates = frame["date"]
    # A quiet hour to buy in (a range of 1% of its opening price) and a violent one to sell in (6%).
    frame.loc[600, ["open", "high", "low"]] = (100.0, 100.5, 99.5)
    frame.loc[610, ["open", "high", "low"]] = (100.0, 104.0, 98.0)
    trades = pd.DataFrame(
        {
            "pair": "BTC/USDT", "open_date": [dates[600]], "close_date": [dates[610] + pd.Timedelta(minutes=20)],
            "profit_abs": [4.0], "amount": 0.5, "open_rate": 100.0, "close_rate": 108.3,
            "fee_open": 0.0015, "fee_close": 0.0015,
        }
    )  # fmt: skip
    lost = backtest.slippage(trades, {"BTC/USDT": frame})
    assert lost.tolist() == pytest.approx([0.05 * 0.5 * (100.0 * 0.01 + 108.3 * 0.06)])  # 0.19 USDT, most of it on the sale
    found = evaluate.measure(trades, {"BTC/USDT": frame}, dates[500], dates[900], stake=50)
    fees = 0.5 * 0.0015 * (100 + 108.3)
    assert found["slippage"] == pytest.approx(lost[0], abs=1e-4) and found["profit"] == pytest.approx(4.0 - lost[0], abs=1e-4)
    assert found["costs"] == pytest.approx(fees + lost[0], abs=1e-4)
    assert found["paid"] == pytest.approx((fees + lost[0]) / (0.5 * 208.3), abs=1e-6) and found["paid"] > 0.0015
    # An hour that is not among the candles is taken to be a usual one, and no trades lose nothing.
    elsewhere = trades.assign(open_date=dates[600] - pd.Timedelta(days=900), close_date=dates[600] - pd.Timedelta(days=899))
    usual = float(((frame["high"] - frame["low"]) / frame["open"]).median())
    assert backtest.slippage(elsewhere, {"BTC/USDT": frame}).tolist() == pytest.approx([0.05 * 0.5 * 208.3 * usual])
    assert backtest.slippage(trades.iloc[:0], {"BTC/USDT": frame}).empty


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
    ("train", "test", "trades", "bar", "expected"),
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
def test_the_verdict_needs_enough_trades_and_a_gain_beyond_chance(train, test, trades, bar, expected):
    assert evaluate.verdict({"profit": train}, {"profit": test, "trades": trades, "bar": bar}) == expected


@pytest.mark.parametrize(
    ("profit", "trades", "expected"),
    [(5, 30, "may_look"), (5, 29, "few_studied"), (0, 30, "fails_studied"), (-5, 300, "fails_studied")],
)
def test_only_a_gain_on_enough_studied_trades_earns_a_look(profit, trades, expected):
    assert evaluate.studied({"profit": profit, "trades": trades}) == expected


def part(first="2026-01-01", profit=1.0, last="2026-02-01"):
    return {"first": first, "last": last, "profit": profit, "trades": 40}


def test_memory_counts_the_other_versions_a_kept_aside_period_has_judged():
    def tried(version, first="2026-03-01", last="2026-04-01", judged=True):
        made = memory.record("S", version, "d1", "an idea", part(), {"first": first, "last": last}, "may_look")
        return memory.judge(made["id"], part(first, last=last), "fails") if judged else made

    one, two, again = tried("v1"), tried("v2"), tried("v2")
    closed = tried("v9", judged=False)
    partly, elsewhere = tried("v3", "2026-03-20", "2026-05-01"), tried("v4", "2026-06-01", "2026-07-01")
    # The same code again is not a second look. A period that shares days with this one was a look at it.
    assert [e["test_uses"] for e in (one, two, again, partly, elsewhere)] == [0, 1, 1, 2, 0]
    assert closed["test"] == {"first": "2026-03-01", "last": "2026-04-01"} and not memory.judged(closed)
    assert memory.looks("2026-03-01", "2026-04-01") == 3 and memory.looks("2026-03-01", "2026-04-01", "v3") == 2
    assert list(memory.experiments()) == [1, 2, 3, 4, 5, 6] and memory.experiments()[1]["test"]["profit"] == 1.0
    with pytest.raises(ValueError, match="already been judged"):
        memory.judge(one["id"], part(profit=99.0), "candidate")
    assert memory.experiments()[1]["verdict"] == "fails" and memory.experiments()[1]["test"]["profit"] == 1.0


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


def stored(folder):
    folder.mkdir()
    # Wider hours than the shared invented prices have, so that a day's range covers the costs the gate asks for.
    lively = noisy_candles()
    lively["high"], lively["low"] = lively["high"] + 12, lively["low"] - 12
    for pair in Limits.pairs:
        get_datahandler(folder, "feather").ohlcv_store(pair, "1h", lively, CandleType.SPOT)
    return folder


def allow(number):
    """Lets an idea through the gate by hand, where a test needs the step after it."""
    db = sqlite3.connect(journal.EXPERIMENTS)
    db.execute("UPDATE experiments SET verdict='may_look' WHERE id=?", (number,))
    db.commit()
    db.close()


def test_a_real_run_keeps_the_periods_apart_and_is_remembered(tmp_path, instruments):  # noqa: F811
    where = {"data": stored(tmp_path / "okx"), "instruments": instruments}
    with pytest.raises(ValueError, match="no experiment 7"):
        evaluate.run("AgentStrategy", "x", 7, **where)

    found = evaluate.run("AgentStrategy", "first look", **where)
    assert found == memory.experiments()[1] and journal.label is None
    train, kept = found["train"], found["test"]
    assert train["trades"] > 0 and set(kept) == {"first", "last"} and train["last"] < kept["first"]
    assert found["verdict"] == "few_studied" and "kept aside and still closed" in evaluate.report(found)
    with pytest.raises(ValueError, match="has not earned a look"):
        evaluate.judge(1, **where)

    def runs():
        db = sqlite3.connect(journal.JOURNAL)
        rows = db.execute("SELECT run, min(candle), max(candle), sum(approved) FROM decisions GROUP BY run").fetchall()
        db.close()
        return sorted(rows, key=lambda row: row[1])

    # Studying decided nothing on a candle of the period kept aside.
    ((name, _, last_seen, bought),) = runs()
    assert name.split()[0] == "experiment" and last_seen < kept["first"] and bought == train["trades"]

    again = evaluate.run("AgentStrategy", "same again", 1, **where)
    assert (again["version"], again["data"], again["train"]) == (found["version"], found["data"], train)
    assert len(found["data"]) == 12 and "Against experiment 1 on the train period: +0.00 USDT, +0 trades" in (
        evaluate.report(again, found)
    )

    allow(1)
    judged = evaluate.judge(1, **where)
    test = judged["test"]
    assert judged == memory.experiments()[1] and journal.label is None and judged["train"] == train
    assert test["trades"] > 0 and (test["first"], test["last"]) == (kept["first"], kept["last"])
    assert judged["verdict"] == "too_few_trades" and (test["bar"], test["chance"], judged["test_uses"]) == (None, 0.025, 0)
    assert "This was look number 1 at the kept-aside period" in evaluate.report(judged)
    # Nothing in the judging run was decided on a candle of the studied period.
    first_kept, kept_trades = runs()[-1][1], runs()[-1][3]
    assert len(runs()) == 3 and train["last"] < kept["first"] <= first_kept and kept_trades == test["trades"]
    with pytest.raises(ValueError, match="experiment 1 has already been judged"):
        evaluate.judge(1, **where)
    allow(2)
    with pytest.raises(ValueError, match="experiment 1 already judged this same code on these same prices"):
        evaluate.judge(2, **where)
    assert len(runs()) == 3 and memory.experiments()[1] == judged

    # One changed price in the files is another set of prices, and is not compared with the old result.
    handler = get_datahandler(where["data"], "feather")
    moved = handler.ohlcv_load("ETH/USDT", "1h", CandleType.SPOT)
    moved.loc[len(moved) - 5, "volume"] += 1.0
    handler.ohlcv_store("ETH/USDT", "1h", moved, CandleType.SPOT)
    later = evaluate.run("AgentStrategy", "after a correction", 1, **where)
    assert later["data"] != found["data"] and "cannot be compared" in evaluate.report(later, judged)


@pytest.fixture
def desk(tmp_path, instruments, monkeypatch):  # noqa: F811
    """Real candles and a real journal. The slow simulation is replaced by trades the test hands in."""
    plan = {"trades": [], "asked": [], "version": "v1", "enough": [True], "looks_ahead": False, "checked": []}

    def trades(strategy, start, end, *_):
        plan["asked"].append((start.isoformat(), end.isoformat()))
        return many(plan["trades"].pop(0))

    def check(strategy, days, **_):
        plan["checked"].append(days)
        return {"enough": plan["enough"].pop(0), "looks_ahead": plan["looks_ahead"]}

    monkeypatch.setattr(backtest, "SLIP", 0.0)  # these tests are about who may be judged, to the cent
    monkeypatch.setattr(evaluate, "_trades", trades)
    monkeypatch.setattr(evaluate, "version", lambda _: plan["version"])
    monkeypatch.setattr(evaluate.lookahead, "check", check)
    return plan, {"data": stored(tmp_path / "okx"), "instruments": instruments}


GAIN, LOSS = [1.0] * 40, [-1.0] * 40


def test_the_kept_aside_period_stays_closed_until_an_idea_earns_it(desk):
    plan, where = desk
    for trades, enough, ahead, expected in (
        (LOSS, [], False, "fails_studied"),
        ([5.0] * 10, [], False, "few_studied"),
        (GAIN, [True], True, "looks_ahead"),
        (GAIN, [False, False], False, "unchecked"),
        (GAIN, [True], False, "may_look"),
    ):
        plan |= {"trades": [trades], "enough": list(enough), "looks_ahead": ahead, "asked": [], "checked": []}
        found = evaluate.run("AgentStrategy", "an idea", **where)
        assert found["verdict"] == expected and set(found["test"]) == {"first", "last"}
        # One simulation, on the studied period, and the look-ahead check only for an idea that gained.
        assert plan["asked"] == [(found["train"]["first"], found["train"]["last"])]
        assert len(plan["checked"]) == len(enough)
        if expected == "unchecked":
            # Too few trades in the newest days: the whole kept-aside period is tried before giving up.
            kept = pd.Timestamp(found["test"]["last"]) - pd.Timestamp(found["test"]["first"])
            assert plan["checked"] == [evaluate.lookahead.DAYS, kept.days]
        if expected != "may_look":
            with pytest.raises(ValueError, match="has not earned a look"):
                evaluate.judge(found["id"], **where)
    assert "MAY BE JUDGED" in evaluate.report(found)
    told = evaluate.ahead(found)
    assert "evaluate.ps1 --judge 5" in told and "look number 1 at that period, with 2.50% of room" in told


def test_an_idea_is_judged_once_on_the_code_and_prices_it_was_studied_on(desk):
    plan, where = desk
    plan["trades"] = [GAIN, GAIN]
    found = evaluate.run("AgentStrategy", "an idea", **where)
    judged = evaluate.judge(found["id"], **where)
    assert judged["verdict"] == "candidate" and (judged["test_uses"], judged["test"]["bar"]) == (0, 1.0)
    assert plan["asked"][1] == (found["test"]["first"], found["test"]["last"])
    assert judged["train"] == found["train"] and "CANDIDATE for paper trading" in evaluate.report(judged)

    # After the study the code changes: what would be judged is no longer what was studied.
    plan |= {"version": "v2", "trades": [GAIN], "enough": [True]}
    studied = evaluate.run("AgentStrategy", "a change", found["id"], **where)
    plan["version"] = "v3"
    with pytest.raises(ValueError, match="changed after experiment 2 studied them"):
        evaluate.judge(studied["id"], **where)
    # After the study a price changes.
    plan["version"] = "v2"
    handler = get_datahandler(where["data"], "feather")
    moved = handler.ohlcv_load("BTC/USDT", "1h", CandleType.SPOT)
    moved.loc[len(moved) - 5, "close"] += 0.5
    handler.ohlcv_store("BTC/USDT", "1h", moved, CandleType.SPOT)
    with pytest.raises(ValueError, match="the prices changed after experiment 2"):
        evaluate.judge(studied["id"], **where)
    with pytest.raises(ValueError, match="no experiment 9"):
        evaluate.judge(9, **where)
    # None of the refusals simulated anything or wrote anything.
    assert len(plan["asked"]) == 3 and memory.experiments()[2] == studied and plan["trades"] == []


def test_the_same_result_counts_for_less_after_other_ideas_were_judged(desk):
    plan, where = desk
    random = np.random.default_rng(11)
    thin = random.normal(0, 1.0, 60)
    thin = list(thin - thin.mean() + 0.31)  # a gain that clears the usual range by little
    judged = []
    for number in range(1, 6):
        plan |= {"version": f"v{number}", "trades": [GAIN, thin], "enough": [True]}
        found = evaluate.run("AgentStrategy", f"idea {number}", **where)
        judged.append(evaluate.judge(found["id"], **where))
    first, fifth = judged[0], judged[4]
    assert [found["test_uses"] for found in judged] == [0, 1, 2, 3, 4]
    assert {key: first["test"][key] for key in ("trades", "profit", "interval")} == {
        key: fifth["test"][key] for key in ("trades", "profit", "interval")
    }
    # The same trades: a candidate at the first look, no more than chance at the fifth.
    assert (first["verdict"], fifth["verdict"]) == ("candidate", "may_be_chance")
    assert first["test"]["bar"] == first["test"]["interval"][0] > 0 > fifth["test"]["bar"]
    assert fifth["test"]["chance"] == pytest.approx(0.05 / 30)
    told = evaluate.report(fifth)
    assert "This was look number 5 at the kept-aside period: luck was given 0.17% of room" in told
    assert f"worth at least {fifth['test']['bar']:+.2f} USDT" in told and "MAY BE CHANCE" in told
    # A sixth idea is told what its look would cost before it is opened.
    plan |= {"version": "v6", "trades": [GAIN], "enough": [True]}
    assert "look number 6 at that period, with 0.12% of room" in evaluate.ahead(evaluate.run("AgentStrategy", "idea 6", **where))
