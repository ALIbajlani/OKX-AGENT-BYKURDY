"""Paper trading beside a backtest of the same hours: one real offline backtest on invented prices, then its
decisions and trades stand in for the live run and, where a test does not need the engine again, for the simulation."""

import json
import sqlite3
import sys
from datetime import UTC, datetime

import pandas as pd
import pytest
from freqtrade.data.history import get_datahandler
from freqtrade.enums import CandleType
from freqtrade.persistence.base import ModelBase
from sqlalchemy import create_engine
from test_agent import noisy_candles

from okx_agent import backtest, evaluate, journal, market_data, paper, risk, versus
from okx_agent.analyst import WINDOW, Proposal
from okx_agent.risk import Limits, Verdict


NAME = "AgentStrategy"
LIVE = f"dry_run {NAME}"
BEGAN = pd.Timestamp("2026-02-05 00:20", tz="UTC")  # when the invented paper-trading run was started
FIRST = BEGAN.floor("h")
HOUR = pd.Timedelta(hours=1)
FORBIDDEN = ("profit", "exit_reason", "ratio")  # no word of how a trade ended may be in a report


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    """Invented candles on disk, and what one real backtest from the start of the live run decided on them."""
    folder = tmp_path_factory.mktemp("versus")
    data = folder / "okx"
    data.mkdir()
    lively = noisy_candles()
    # Wider hours than the shared invented prices have, so that a day's range covers the costs the gate asks for.
    lively["high"], lively["low"] = lively["high"] + 12, lively["low"] - 12
    for pair in Limits.pairs:
        get_datahandler(data, "feather").ohlcv_store(pair, "1h", lively, CandleType.SPOT)
    listed = [
        {
            "instId": f"{coin}-USDT", "instType": "SPOT", "baseCcy": coin, "quoteCcy": "USDT",
            "lotSz": "0.00000001", "minSz": "0.00001", "tickSz": "0.1", "state": "live",
        }
        for coin in ("BTC", "ETH")
    ]  # fmt: skip
    instruments = folder / "instruments.json"
    instruments.write_text(json.dumps({"code": "0", "data": listed}))
    last = lively["date"].iloc[-1]
    with pytest.MonkeyPatch.context() as patch:  # the files of conftest are those of one test, and this outlives a test
        patch.setattr(journal, "JOURNAL", folder / "decisions.sqlite")
        patch.setattr(risk, "LOCAL", folder / "risk.local.json")
        patch.setattr(risk, "STOP", folder / "STOP")
        trades = evaluate._trades(NAME, FIRST, last, data, instruments, label="backtest")
        db = sqlite3.connect(journal.JOURNAL)
        decisions = db.execute(
            "SELECT analyst, candle, pair, action, confidence, reason, approved, risk_reasons FROM decisions ORDER BY id"
        ).fetchall()
        db.close()
    assert len(trades) >= 2 and any(not row[6] for row in decisions), "the invented prices must give purchases and refusals"
    # What the simulation takes entering to cost: its fee on the stake, and its share of the price range of that hour.
    hours = lively.set_index("date")
    costs = {
        (trade.pair, trade.open_date): trade.amount * trade.open_rate * (0.0015 + 0.05 * (hours["high"] - hours["low"])[trade.open_date] / hours["open"][trade.open_date])
        for trade in trades.itertuples()
    }  # fmt: skip
    return {"data": data, "instruments": instruments, "trades": trades, "decisions": decisions, "last": last, "costs": costs}


def written(run, world, change=lambda row: row, numbers=None, began=BEGAN):
    """Writes the decisions of the first backtest into the journal as another run, each approval tied to its trade."""
    books = {}
    for row in map(change, world["decisions"]):
        if row is None:
            continue
        analyst, candle, pair, action, confidence, reason, approved, reasons = row
        if analyst not in books:
            books[analyst] = journal.Journal(run, analyst, strategy=NAME)
            books[analyst].period(began.to_pydatetime())
            books[analyst].db.execute("BEGIN")  # one writing to the disk for all of them, not one for each
        book = books[analyst]
        moment = pd.Timestamp(candle)
        book.record(Proposal(pair, moment, action, confidence, reason), Verdict(bool(approved), tuple(filter(None, reasons.split("; ")))))
        if approved and numbers and (pair, moment + HOUR) in numbers:
            book.opened(pair, moment, numbers[pair, moment + HOUR])
    for book in books.values():
        book.db.execute("COMMIT")
        book.db.close()


def paper_database(path, world, price=lambda rate: rate, fee=None):
    """A database with Freqtrade's own tables, holding the trades of the first backtest as paper trades.

    Each was charged what the simulation assumes, unless `fee` says which share of the stake it paid.
    """
    engine = create_engine(f"sqlite:///{path.as_posix()}")
    ModelBase.metadata.create_all(engine)
    engine.dispose()
    numbers, db = {}, sqlite3.connect(path)
    for number, trade in enumerate(world["trades"].itertuples(), 1):
        rate, numbers[trade.pair, trade.open_date] = price(trade.open_rate), number
        stake = trade.amount * rate
        db.execute(
            "INSERT INTO trades (id, exchange, pair, stake_currency, is_open, fee_open, fee_open_cost, fee_open_currency,"
            " fee_close, open_rate, stake_amount, amount, open_date, is_stop_loss_trailing, is_short, interest_rate,"
            " record_version, close_profit_abs, exit_reason) VALUES (?, 'okx', ?, 'USDT', 0, 0.0015, ?, 'USDT', 0.0015, ?, ?, ?, ?, 0, 0, 0, 2, 3.21, 'exit_signal')",
            (number, trade.pair, stake * fee if fee else world["costs"][trade.pair, trade.open_date], rate, stake, trade.amount, f"{trade.open_date:%F %T}"),
        )
        db.execute(
            "INSERT INTO orders (ft_trade_id, ft_order_side, ft_pair, ft_is_open, ft_amount, ft_price, order_id, status,"
            " average, filled, cost) VALUES (?, 'buy', ?, 0, ?, ?, ?, 'closed', ?, ?, ?)",
            (number, trade.pair, trade.amount, rate, f"dry_{number}", rate, trade.amount, stake),
        )
    db.commit()
    db.close()
    return numbers


def replayed(world, monkeypatch):
    """The engine is not run again: the simulation answers with what the first backtest decided and traded."""
    asked = []

    def trades(strategy, start, end, data, instruments, label="experiment"):
        asked.append((strategy, start, end, label))
        written(f"{label} {datetime.now(UTC):%F %T.%f}", world, began=start)
        return world["trades"]

    monkeypatch.setattr(evaluate, "_trades", trades)
    return asked


def compared(world, tmp_path, **changes):
    numbers = paper_database(tmp_path / "paper.sqlite", world, **{k: v for k, v in changes.items() if k != "change"})
    written(LIVE, world, numbers=numbers, **{k: v for k, v in changes.items() if k == "change"})
    return versus.run(NAME, data=world["data"], instruments=world["instruments"], database=tmp_path / "paper.sqlite")


def incidents():
    db = sqlite3.connect(journal.JOURNAL)
    found = db.execute("SELECT source, what FROM incidents").fetchall()
    db.close()
    return found


def test_a_real_backtest_of_the_same_hours_agrees_with_the_run_it_was_copied_from(world, tmp_path):
    said = []
    numbers = paper_database(tmp_path / "paper.sqlite", world)
    written(LIVE, world, numbers=numbers)
    where = {"data": world["data"], "instruments": world["instruments"], "database": tmp_path / "paper.sqlite"}
    found = versus.run(NAME, say=said.append, **where)

    assert said == ["journal", "simulate", "compare", "saved"] and journal.label is None
    assert (found["why"], found["why_prices"], found["note"]) == (None, None, None)
    assert (found["first"], found["last"]) == (FIRST.isoformat(), world["last"].isoformat())
    assert found["hours"] == int((world["last"] - FIRST) / HOUR) + 1 and found["assumed"] == {"fee": 0.0015, "slip": 0.05}
    rows = found["rows"]
    assert [row["differs"] for row in rows] == [[]] * len(rows)
    assert found["counts"] == {"rows": len(rows), "same": len(rows), "decision": 0, "reasons": 0, "price": 0, "cost": 0}
    assert [(row["candle"], row["pair"]) for row in rows] == sorted((row["candle"], row["pair"]) for row in rows)
    bought = [row for row in rows if row["test"]["approved"]]
    assert len(bought) == len(world["trades"]) and any(not row["test"]["approved"] and row["test"]["refusals"] for row in rows)
    for row in bought:
        assert row["live"]["trade"] and row["live"]["price"] == pytest.approx(row["test"]["price"])
        # The assumed cost is the fee on the stake and the buying half of the slippage, worked out here by hand.
        assert row["test"]["cost"] == pytest.approx(row["live"]["cost"], abs=1e-5) and row["test"]["cost"] > 0.0015 * 5
    # The backtest could decide from the first compared hour on: the earliest purchase of the copy is there again.
    assert rows[0]["test"] is not None and rows[0]["candle"] >= (FIRST - HOUR).isoformat()
    text = versus._file(NAME).read_text(encoding="utf-8")
    assert json.loads(text) == found == versus.load(NAME) and not [word for word in FORBIDDEN if word in text]
    # It is no experiment: the backtest is a run of its own kind in the journal, and nothing else was written.
    db = sqlite3.connect(journal.JOURNAL)
    kinds = sorted(run.split()[0] for (run,) in db.execute("SELECT run FROM runs"))
    db.close()
    assert kinds == ["dry_run", "versus"] and not journal.EXPERIMENTS.exists()


def test_a_live_refusal_where_the_backtest_bought_is_a_difference_in_the_decision(world, tmp_path, monkeypatch):
    replayed(world, monkeypatch)
    first = next(row for row in world["decisions"] if row[6])

    def refused(row):
        return (*row[:6], 0, "too many open trades") if row == first else row

    found = compared(world, tmp_path, change=refused)
    (row,) = [row for row in found["rows"] if row["differs"]]
    assert row["differs"] == ["decision"] and (row["pair"], row["candle"]) == (first[2], pd.Timestamp(first[1]).isoformat())
    assert row["live"] == {
        "approved": False, "state": None, "refusals": ["too many open trades"], "confidence": round(first[4], 4),
        "trade": None, "price": None, "cost": None,
    }  # fmt: skip
    assert row["test"]["approved"] and row["test"]["price"] and row["test"]["cost"]
    assert found["counts"]["decision"] == 1 and found["counts"]["same"] == found["counts"]["rows"] - 1


def test_a_purchase_only_one_side_knows_and_a_refusal_for_another_reason_are_marked(world, tmp_path, monkeypatch):
    replayed(world, monkeypatch)
    bought = next(row for row in world["decisions"] if row[6])
    turned = next(row for row in world["decisions"] if not row[6])

    def changed(row):
        return None if row == bought else (*row[:7], "daily loss limit reached") if row == turned else row

    found = compared(world, tmp_path, change=changed)
    marks = {(row["pair"], row["candle"]): row for row in found["rows"] if row["differs"]}
    missing = marks[bought[2], pd.Timestamp(bought[1]).isoformat()]
    assert missing["differs"] == ["decision"] and missing["live"] is None and missing["test"]["approved"]
    other = marks[turned[2], pd.Timestamp(turned[1]).isoformat()]
    assert other["differs"] == ["reasons"] and other["live"]["refusals"] == ["daily loss limit reached"]
    assert (found["counts"]["decision"], found["counts"]["reasons"], len(marks)) == (1, 1, 2)


def test_an_entry_price_and_a_cost_that_are_clearly_another_are_differences(world, tmp_path, monkeypatch):
    replayed(world, monkeypatch)
    found = compared(world, tmp_path, price=lambda rate: rate * 1.01)
    bought = [row for row in found["rows"] if row["test"]["approved"]]
    assert bought and all(row["differs"] == ["price"] for row in bought) and found["counts"]["price"] == len(bought)
    assert all(row["live"]["price"] == pytest.approx(row["test"]["price"] * 1.01) for row in bought)
    # Charged the fee alone, on these wide invented hours: the slippage the simulation adds is most of its cost.
    journal.JOURNAL.unlink()
    (tmp_path / "paper.sqlite").unlink()
    found = compared(world, tmp_path, fee=0.0015)
    bought = [row for row in found["rows"] if row["test"]["approved"]]
    assert all(row["differs"] == ["cost"] and row["live"]["cost"] < row["test"]["cost"] for row in bought)
    # A tenth of a percent is the distance between a fill and the open of its hour, and no finding.
    side = {"approved": True, "state": None, "refusals": [], "confidence": 0.8, "price": 100.0, "cost": 0.10}
    assert versus.differences(side, side | {"price": 100.1}) == []
    assert versus.differences(side, side | {"price": 100.3}) == ["price"]
    # A cost counts as another one only when it is a quarter away and more than a cent.
    assert versus.differences(side, side | {"cost": 0.12}) == []
    assert versus.differences(side, side | {"cost": 0.14}) == ["cost"]
    assert versus.differences(side | {"cost": 0.004}, side | {"cost": 0.012}) == []
    assert versus.differences(side | {"state": "unfilled", "price": None, "cost": None}, side) == ["decision"]
    assert versus.differences(None, side) == versus.differences(side, None) == ["decision"]


def test_no_word_of_how_a_trade_ended_reaches_the_report(world, tmp_path, monkeypatch, capsys):
    replayed(world, monkeypatch)
    # The paper database and the simulated trades both know results: none of them may come through.
    assert "profit_abs" in world["trades"] and "exit_reason" in world["trades"]
    found = compared(world, tmp_path)
    text = json.dumps(found) + versus._file(NAME).read_text(encoding="utf-8") + capsys.readouterr().out
    assert found["rows"] and not [word for word in FORBIDDEN if word in text]


def test_hours_after_the_kept_aside_line_are_written_down_once_and_hours_before_it_never(world, tmp_path, monkeypatch):
    asked = replayed(world, monkeypatch)
    evaluate.KEPT.write_text(json.dumps({"from": "2026-04-01"}), encoding="utf-8")
    before = compared(world, tmp_path)
    assert before["after_line"] == 0 and incidents() == []

    evaluate.KEPT.write_text(json.dumps({"from": "2026-03-01"}), encoding="utf-8")
    where = {"data": world["data"], "instruments": world["instruments"], "database": tmp_path / "paper.sqlite"}
    after = versus.run(NAME, **where)
    hours = int((world["last"] - pd.Timestamp("2026-03-01", tz="UTC")) / HOUR) + 1
    assert after["after_line"] == hours and after["rows"] == before["rows"]
    assert incidents() == [
        ("kept-aside line", f"{NAME}: the comparison with paper trading read {hours} hours after the line."
         " Decisions, prices and costs only: no result was shown")
    ]  # fmt: skip
    # The simulation was asked for exactly the hours of the live run, under its own name.
    assert asked == [(NAME, FIRST, world["last"], "versus")] * 2
    # A line nobody can name leaves no hour before it.
    evaluate.KEPT.write_text("{}", encoding="utf-8")
    assert versus.run(NAME, **where)["after_line"] == after["hours"] and len(incidents()) == 2


def test_without_a_paper_trading_run_the_report_says_so_and_has_no_rows(world, tmp_path, monkeypatch):
    asked = replayed(world, monkeypatch)
    where = {"data": world["data"], "instruments": world["instruments"], "database": tmp_path / "paper.sqlite"}
    found = versus.run(NAME, **where)
    assert found["why"] == f"{NAME} has no paper-trading run in the journal yet" and found["rows"] == []
    assert (found["first"], found["hours"], found["counts"]["rows"]) == (None, 0, 0) and versus.load(NAME) == found
    book = journal.Journal(LIVE, "rules-v1", strategy=NAME)
    book.period(BEGAN.to_pydatetime())
    book.db.close()
    found = versus.run(NAME, **where)
    assert "has not put a purchase to the gate yet" in found["why"] and found["rows"] == []
    assert asked == [] and incidents() == []
    with pytest.raises(ValueError, match="no strategy called"):
        versus.run("../Nothing", **where)


def test_stored_candles_that_end_before_the_run_began_ask_for_the_data_to_be_updated(world, tmp_path, monkeypatch):
    asked = replayed(world, monkeypatch)
    late = world["last"] + 5 * HOUR
    book = journal.Journal(LIVE, "rules-v1", strategy=NAME)
    book.period(late.to_pydatetime())
    book.record(Proposal("BTC/USDT", late, "buy", 0.8, "invented"), Verdict(True, ()))
    book.db.close()
    found = versus.run(NAME, data=world["data"], instruments=world["instruments"], database=tmp_path / "none.sqlite")
    assert "update the data first" in found["why"] and "2026-03-04 11:00" in found["why"]
    assert found["rows"] == [] and asked == [] and incidents() == []


def test_a_run_that_began_where_the_candles_hold_too_little_past_is_compared_from_where_the_backtest_could_decide(world, tmp_path):
    early = pd.Timestamp("2026-01-10 00:20", tz="UTC")  # nine days after the first stored candle, and the analyst needs more
    book = journal.Journal(LIVE, "rules-v1", strategy=NAME)
    book.period(early.to_pydatetime())
    book.record(Proposal("BTC/USDT", early.floor("h"), "buy", 0.8, "invented"), Verdict(True, ()))
    # The gate was still asked in the last stored hour: the run is known to have gone on until then.
    late = world["last"].isoformat()
    book.record(Proposal("BTC/USDT", world["last"], "buy", 0.1, "invented"), Verdict(False, ("confidence too low",)))
    book.db.close()
    found = versus.run(NAME, data=world["data"], instruments=world["instruments"], database=tmp_path / "none.sqlite")
    could = pd.Timestamp("2026-01-01", tz="UTC") + WINDOW * HOUR
    assert found["first"] == could.isoformat() and "could decide only from 2026-01-17 16:00" in found["note"]
    assert found["hours"] == int((world["last"] - could) / HOUR) + 1 and found["why"] is None
    # The live purchase of an hour the backtest could not decide in is left out, not called a difference.
    assert found["rows"] and all(row["candle"] >= (could - HOUR).isoformat() and (row["live"] is None or row["candle"] == late) for row in found["rows"])


def test_a_run_whose_gate_fell_silent_before_the_backtest_could_decide_says_so_instead_of_failing(world, tmp_path):
    early = pd.Timestamp("2026-01-10 00:20", tz="UTC")
    book = journal.Journal(LIVE, "rules-v1", strategy=NAME)
    book.period(early.to_pydatetime())
    book.record(Proposal("BTC/USDT", early.floor("h"), "buy", 0.8, "invented"), Verdict(True, ()))
    book.db.close()
    found = versus.run(NAME, data=world["data"], instruments=world["instruments"], database=tmp_path / "none.sqlite")
    assert "could not play these hours" in found["why"] and "two days after paper trading last" in found["why"]
    assert found["rows"] == [] and versus.load(NAME)["why"] == found["why"]


def test_without_the_paper_database_decisions_are_still_compared_and_prices_are_unknown(world, tmp_path, monkeypatch):
    replayed(world, monkeypatch)
    written(LIVE, world)
    found = versus.run(NAME, data=world["data"], instruments=world["instruments"], database=tmp_path / "none.sqlite")
    assert "no paper-trading database (none.sqlite)" in found["why_prices"] and found["why"] is None
    assert found["rows"] and all(row["live"]["price"] is None and row["live"]["cost"] is None for row in found["rows"])
    assert found["counts"]["same"] == found["counts"]["rows"]
    # A purchase that was approved and never filled is not the purchase the simulation made.
    db = sqlite3.connect(journal.JOURNAL)
    db.execute("UPDATE decisions SET state='unfilled' WHERE run=? AND approved=1", (LIVE,))
    db.commit()
    db.close()
    found = versus.run(NAME, data=world["data"], instruments=world["instruments"], database=tmp_path / "none.sqlite")
    assert found["counts"]["decision"] == len(world["trades"])
    assert {row["live"]["state"] for row in found["rows"] if row["differs"]} == {"unfilled"}


def test_the_command_prints_the_lines_the_dashboard_follows(world, tmp_path, monkeypatch, capsys):
    replayed(world, monkeypatch)
    monkeypatch.setattr(market_data, "OKX_DATA", world["data"])
    monkeypatch.setattr(backtest, "INSTRUMENTS", world["instruments"])
    monkeypatch.setattr(paper, "database", lambda strategy: tmp_path / f"paper-{strategy}.sqlite")
    monkeypatch.setattr(sys, "argv", ["versus", "--strategy", NAME])
    assert versus.main() == 1
    assert capsys.readouterr().out.splitlines() == [
        f"STAGE {NAME} journal", f"STAGE {NAME} saved", f"FAILED {NAME}: {NAME} has no paper-trading run in the journal yet"
    ]  # fmt: skip

    first = next(row for row in world["decisions"] if row[6])
    written(LIVE, world, change=lambda row: (*row[:6], 0, "too many open trades") if row == first else row)
    assert versus.main() == 0
    hours = int((world["last"] - FIRST) / HOUR) + 1
    assert capsys.readouterr().out.splitlines() == [
        f"STAGE {NAME} journal", f"STAGE {NAME} simulate", f"STAGE {NAME} compare", f"STAGE {NAME} saved",
        f"DONE {NAME}: {hours} hours, 1 differences",
    ]  # fmt: skip

    monkeypatch.setattr(sys, "argv", ["versus", "--strategy", "Nothing"])
    assert versus.main() == 1 and capsys.readouterr().out.startswith("FAILED Nothing: there is no strategy called")


def test_hours_long_after_the_last_question_to_the_live_gate_are_left_out_and_said(world, tmp_path, monkeypatch):
    asked = replayed(world, monkeypatch)
    # Paper trading stopped after ten days: the computer was off, and the stored candles go on for weeks.
    quiet = FIRST + 240 * HOUR
    found = compared(world, tmp_path, change=lambda row: row if pd.Timestamp(row[1]) <= quiet else None)
    last = max(pd.Timestamp(row[1]) for row in world["decisions"] if pd.Timestamp(row[1]) <= quiet) + versus.QUIET
    assert last < world["last"] and asked == [(NAME, FIRST, last, "versus")]
    assert found["last"] == last.isoformat() and "two days after paper trading last put a purchase" in found["note"]
    assert all(pd.Timestamp(row["candle"]) <= last for row in found["rows"])
