"""The second shape of the journal: a name and the facts for every decision, a line for every exit and every
candidate that lost its place, and the measures that read them. None of it decides anything."""

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from freqtrade.persistence import Trade
from test_agent import run_agent  # noqa: F401
from test_backtest import instruments  # noqa: F401
from test_safeguards import BUY, NOW, Feed, ask, strategy

from okx_agent import backtest, calibration, compare, evaluate, gated, journal, lookahead, market_data, overfit, redecide
from okx_agent.analyst import WINDOW, Proposal
from okx_agent.risk import ClosedTrade, Limits, Verdict, account, decide, read_back, review, written


HOUR = timedelta(hours=1)
YES, NO = Verdict(True, ()), Verdict(False, ("confidence too low",))
VERSION_1 = """
CREATE TABLE decisions (id INTEGER PRIMARY KEY, run TEXT NOT NULL, analyst TEXT NOT NULL, candle TEXT NOT NULL,
    pair TEXT NOT NULL, action TEXT NOT NULL, confidence REAL NOT NULL, reason TEXT NOT NULL, evidence TEXT NOT NULL,
    approved INTEGER NOT NULL, risk_reasons TEXT NOT NULL, exit_reason TEXT, profit_ratio REAL, profit_usdt REAL,
    closed TEXT, trade_id INTEGER, state TEXT);
CREATE TABLE runs (run TEXT PRIMARY KEY, first TEXT NOT NULL, last TEXT, strategy TEXT);
CREATE TABLE incidents (id INTEGER PRIMARY KEY, time TEXT NOT NULL, source TEXT NOT NULL, what TEXT NOT NULL);
INSERT INTO decisions VALUES (1,'trial 1','rules-v2','2026-01-01T00:00:00+00:00','BTC/USDT','buy',1.0,'r','{}',1,'','exit_signal',0.01,0.5,'2026-01-02T00:00:00+00:00',7,NULL);
INSERT INTO runs VALUES ('trial 1','2026-01-01T00:00:00+00:00','2026-02-01T00:00:00+00:00','AgentSlowTrend');
INSERT INTO incidents VALUES (1,'2026-01-01T00:00:00+00:00','safety','kept');
"""


# --- the journal ------------------------------------------------------------------------------------------


def test_a_journal_of_the_first_shape_is_added_to_and_loses_nothing(tmp_path):
    path = tmp_path / "old.sqlite"
    old = sqlite3.connect(path)
    old.executescript(VERSION_1)
    old.close()
    db = journal.connect(path)
    assert db.execute("PRAGMA user_version").fetchone()[0] == journal.VERSION == 2
    assert db.execute("SELECT run, profit_usdt, trade_id, decision_id, decided, facts FROM decisions").fetchall() == [
        ("trial 1", 0.5, 7, None, None, None)
    ]
    assert db.execute("SELECT run, strategy, marks FROM runs").fetchall() == [("trial 1", "AgentSlowTrend", None)]
    assert db.execute("SELECT what FROM incidents").fetchall() == [("kept",)]
    assert db.execute("SELECT count(*) FROM exits").fetchone()[0] == db.execute("SELECT count(*) FROM candidates").fetchone()[0] == 0
    db.close()
    # A program of before still writes into it, the way it always did: the new columns stay empty.
    again = sqlite3.connect(path)
    again.execute(
        "INSERT INTO decisions (run, analyst, candle, pair, action, confidence, reason, evidence, approved, risk_reasons)"
        " VALUES ('trial 1','a','c','BTC/USDT','buy',1,'r','{}',0,'x')"
    )
    again.commit()
    assert redecide.run("trial 1", path) == {"run": "trial 1", "decisions": 2, "same": 0, "differ": [], "without_facts": 2, "marks": {}}


def test_a_decision_is_named_by_what_it_was_about_and_every_answer_has_a_name_of_its_own(tmp_path):
    book = journal.Journal("backtest 1", "rules-v1", tmp_path / "j.sqlite")
    first = book.record(BUY, NO, {"stake": 50.0}, NOW)
    assert first == journal.name("backtest 1", "rules-v1", BUY.pair, BUY.candle.isoformat(), 0) and first.startswith("d-")
    assert book.record(BUY, NO, {"stake": 50.0}, NOW) == first  # asked again, answered the same: one decision
    second = book.record(BUY, YES, {"stake": 40.0}, NOW + timedelta(minutes=5))
    assert second != first
    rows = book.db.execute("SELECT decision_id, approved, decided, facts FROM decisions ORDER BY id").fetchall()
    assert rows == [(first, 0, NOW.isoformat(), '{"stake": 50.0}'), (second, 1, (NOW + timedelta(minutes=5)).isoformat(), '{"stake": 40.0}')]
    # The same run decided again names its decisions as before, and another run names them differently.
    other = journal.Journal("backtest 1", "rules-v1", tmp_path / "other.sqlite")
    assert other.record(BUY, NO) == first
    assert journal.Journal("backtest 2", "rules-v1", tmp_path / "other.sqlite").record(BUY, NO) != first


def test_an_exit_and_an_outranked_candidate_are_written_once(tmp_path):
    book = journal.Journal("dry_run X", "rules-v1", tmp_path / "j.sqlite")
    named = book.record(BUY, YES)
    book.opened(BUY.pair, BUY.candle, 5)
    for _ in range(2):  # the engine may say a fill twice
        book.left(BUY.pair, "exit_signal", 0.02, 1.0, NOW + 3 * HOUR, 5, said="price below EMA50", evidence={"close": 1.0}, rate=101.0, hours=3.0)
        book.outranked(BUY, "trend-v1", "another analyst stands earlier")
    assert book.db.execute("SELECT decision_id, trade_id, reason, said, evidence, rate, hours, profit_usdt FROM exits").fetchall() == [
        (named, 5, "exit_signal", "price below EMA50", '{"close": 1.0}', 101.0, 3.0, 1.0)
    ]
    assert book.db.execute("SELECT analyst, pair, chosen FROM candidates").fetchall() == [("rules-v1", BUY.pair, "trend-v1")]
    # A trade no decision carries still gets its line: leaving is written down whatever else is missing.
    book.left("ETH/USDT", "stop_loss", -0.05, -2.5, NOW, 9)
    assert book.db.execute("SELECT decision_id, reason FROM exits WHERE pair='ETH/USDT'").fetchall() == [(None, "stop_loss")]


def test_clearing_older_backtests_takes_their_exits_and_candidates_too(tmp_path):
    path = tmp_path / "j.sqlite"
    for run in ("backtest 1", "backtest 2", "dry_run X"):
        book = journal.Journal(run, "rules-v1", path, strategy="X")
        book.record(BUY, YES)
        book.left(BUY.pair, "exit_signal", 0.0, 0.0, NOW, None)
        book.outranked(BUY, "other", "why")
        book.db.close()
    journal.prune(1, True, path)
    db = sqlite3.connect(path)
    for table in ("decisions", "exits", "candidates"):
        assert sorted(run for (run,) in db.execute(f"SELECT run FROM {table}")) == ["backtest 2", "dry_run X"]


# --- the rules, asked again ---------------------------------------------------------------------------------


def test_the_rules_asked_with_the_facts_answer_as_the_review_does():
    closed = [
        ClosedTrade("BTC/USDT", NOW - 2 * HOUR, -4.0), ClosedTrade("ETH/USDT", NOW - 30 * HOUR, 60.0),
        ClosedTrade("ETH/USDT", NOW - 20 * HOUR, -55.0), ClosedTrade("SOL/USDT", NOW - HOUR, -7.0),
    ]  # fmt: skip
    seen = set()
    for pair in ("BTC/USDT", "ETH/USDT", "XRP/USDT", "LTC/USDT"):
        for confidence, stake, reach, condition in ((0.8, 50.0, 0.03, "up, calm"), (0.5, 60.0, 0.001, "up, wild"), (float("nan"), 0.0, float("nan"), "")):
            for trades in (closed, closed[:1], []):
                for halted, complete, open_pairs in ((False, True, []), (True, False, ["BTC/USDT", "ETH/USDT"])):
                    proposal = Proposal(pair, NOW - HOUR, "buy", confidence, "t")
                    asked = dict(exposure=40.0 * len(open_pairs), complete=complete, halted=halted, reach=reach, condition=condition, linked_exposure=40.0 * len(open_pairs))
                    day_loss, drawdown, recent = account(pair, NOW, trades)
                    again = decide(proposal, stake, NOW, open_pairs, day_loss=day_loss, drawdown=drawdown, recent_loss=recent, **asked)
                    assert again == review(proposal, stake, NOW, open_pairs, trades, **asked)
                    seen.update(again.reasons)
    assert len(seen) >= 14  # the sweep really reaches the rules, it does not agree on nothing


def test_the_limits_come_back_from_a_record_as_they_were():
    limits = Limits(pairs=("BTC/USDT",), max_stake=20.0, cooldown=timedelta(hours=30))
    assert read_back(json.loads(json.dumps(written(limits)))) == limits
    with pytest.raises(ValueError, match="a_limit_nobody_knows"):
        read_back({"max_stake": 20.0, "a_limit_nobody_knows": 1})


def test_a_backtest_names_every_decision_keeps_the_facts_and_decides_the_same_again(run_agent):  # noqa: F811
    trades, rows = run_agent()
    assert len(trades) > 0 and all(row["decision_id"] and row["facts"] and row["decided"] for row in rows)
    assert len({row["decision_id"] for row in rows}) == len(rows)
    facts = json.loads(rows[0]["facts"])
    assert set(facts) == {"stake", "now", "open_pairs", "exposure", "complete", "halted", "reach", "condition", "linked_exposure", "day_loss", "drawdown", "recent_loss"}
    found = redecide.run(path=journal.JOURNAL)
    assert found["decisions"] == len(rows) and found["same"] == len(rows) and not found["differ"] and not found["without_facts"]
    assert found["marks"]["journal"] == 2 and [len(start["code"]) for start in found["marks"]["starts"]] == [12]
    # Every trade that was left has a line of its own, tied to the purchase it came from, with the same result.
    db = sqlite3.connect(journal.JOURNAL)
    left = db.execute("SELECT decision_id, reason, profit_usdt, said, hours FROM exits ORDER BY id").fetchall()
    closed = {row["decision_id"]: row for row in rows if row["profit_usdt"] is not None}
    assert len(left) == len(closed) == len(trades)
    for named, reason, usdt, said, hours in left:
        assert closed[named]["exit_reason"] == reason and closed[named]["profit_usdt"] == pytest.approx(usdt) and hours > 0
        assert bool(said) == (reason in ("exit_signal", "gave_up"))
    # The story of one decision holds every link, and a changed record is noticed.
    told = redecide.story(left[0][0], journal.JOURNAL)
    assert told["gate"]["same"] is True and told["result"]["usdt"] == pytest.approx(left[0][2]) and len(told["exits"]) == 1
    db.execute("UPDATE decisions SET confidence=0.1 WHERE decision_id=?", (left[0][0],))
    db.commit()
    assert [one["decision"] for one in redecide.run(path=journal.JOURNAL)["differ"]] == [left[0][0]]
    assert redecide.story("d-nothing", journal.JOURNAL) is None


def test_the_second_analyst_that_proposed_the_same_purchase_is_written_down(monkeypatch):
    agent = strategy(Feed())
    second = SimpleNamespace(name="second-v1")
    agent.team.append(second)
    agent.proposals["second-v1"] = {(BUY.pair, BUY.candle): Proposal(BUY.pair, BUY.candle, "buy", 0.9, "also")}
    agent.journals["second-v1"] = journal.Journal(agent.journal.run, "second-v1")
    for _ in range(3):  # the engine asks every few seconds
        ask(agent, monkeypatch)
    db = sqlite3.connect(journal.JOURNAL)
    assert db.execute("SELECT analyst, pair, candle, confidence, chosen FROM candidates").fetchall() == [
        ("second-v1", BUY.pair, BUY.candle.isoformat(), 0.9, "rules-v1")
    ]
    assert db.execute("SELECT analyst FROM decisions").fetchall() == [("rules-v1",)]


def test_other_proposals_that_cannot_be_written_never_stand_in_the_way_of_the_purchase(monkeypatch):
    agent = strategy(Feed())
    agent.team.append(SimpleNamespace(name="second-v1"))
    agent.proposals["second-v1"] = {(BUY.pair, BUY.candle): Proposal(BUY.pair, BUY.candle, "buy", 0.9, "also", {"close": object()})}
    agent.journals["second-v1"] = journal.Journal(agent.journal.run, "second-v1")
    assert ask(agent, monkeypatch) is True  # its numbers cannot be written as JSON
    db = sqlite3.connect(journal.JOURNAL)
    assert db.execute("SELECT approved FROM decisions").fetchall() == [(1,)] and not db.execute("SELECT 1 FROM candidates").fetchall()
    assert [source for source, _ in db.execute("SELECT source, what FROM incidents")] == ["journal"]
    # Once it can be written, the next question writes it: the candle was not counted as done.
    agent.proposals["second-v1"][BUY.pair, BUY.candle] = Proposal(BUY.pair, BUY.candle, "buy", 0.9, "also")
    ask(agent, monkeypatch)
    assert db.execute("SELECT analyst FROM candidates").fetchall() == [("second-v1",)]


def test_a_purchase_refused_because_every_seat_was_taken_is_decided_the_same_again(monkeypatch):
    agent = strategy(Feed())
    monkeypatch.setattr(Trade, "get_trades_proxy", lambda **kwargs: [])
    agent.proposals["rules-v1"][BUY.pair, BUY.candle], agent.complete[BUY.pair, BUY.candle] = BUY, True
    agent.market[BUY.pair] = pd.DataFrame({"condition": "up, calm", "reach": 0.03}, index=[pd.Timestamp(BUY.candle)])
    # The hour began with both seats taken by other pairs, so the engine never asked. Both are free again now.
    agent.hour, agent.held, agent.asked = NOW.replace(minute=0), {"ETH/USDT", "SOL/USDT"}, set()
    agent._left_out(NOW + HOUR)
    db = sqlite3.connect(journal.JOURNAL)
    assert db.execute("SELECT approved, risk_reasons FROM decisions").fetchall() == [(0, "too many open trades")]
    found = redecide.run(path=journal.JOURNAL)
    assert found["same"] == 1 and not found["differ"]


def test_a_decision_is_read_with_the_limits_in_force_when_it_was_made(tmp_path):
    path, loose, strict = tmp_path / "j.sqlite", Limits(), Limits(max_stake=20.0)
    facts = dict(
        stake=50.0, now=NOW.isoformat(), open_pairs=[], exposure=0.0, complete=True, halted=False, reach=0.03,
        condition="up, calm", linked_exposure=0.0, day_loss=0.0, drawdown=0.0, recent_loss=False,
    )  # fmt: skip
    book = journal.Journal("dry_run X", "rules-v1", path, strategy="X")
    book.period(NOW - 10 * HOUR)
    book.mark(NOW - 10 * HOUR, code="one", limits=written(loose))
    book.record(BUY, YES, facts, NOW)
    # Restarted unchanged, and then with a stricter limit: only the start that differs is kept, and nothing before it changes.
    book.mark(NOW + HOUR, code="one", limits=written(loose))
    book.mark(NOW + 2 * HOUR, code="one", limits=written(strict))
    later = Proposal(BUY.pair, NOW + 2 * HOUR, "buy", 0.8, "test")
    book.record(later, Verdict(False, ("stake outside the limit", "stake above what this market allows")), facts | {"now": (NOW + 3 * HOUR).isoformat()}, NOW + 3 * HOUR)
    found = redecide.run("dry_run X", path)
    assert found["same"] == 2 and not found["differ"]
    assert [start["at"] for start in found["marks"]["starts"]] == [(NOW - 10 * HOUR).isoformat(), (NOW + 2 * HOUR).isoformat()]


def test_an_exit_that_cannot_be_written_is_an_incident_and_stops_nothing(monkeypatch):
    agent = strategy(Feed())
    assert ask(agent, monkeypatch) is True

    def broken(*_, **__):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(journal.Journal, "left", broken)
    trade = SimpleNamespace(
        enter_tag="rules-v1", id=3, exit_side="sell", exit_reason="stop_loss", open_date_utc=NOW,
        calculate_profit=lambda price: SimpleNamespace(profit_ratio=-0.05, profit_abs=-2.5),
    )
    agent.journal.opened(BUY.pair, BUY.candle, 3)
    agent.order_filled(BUY.pair, trade, SimpleNamespace(ft_order_side="sell", safe_price=47_500.0), NOW + HOUR)
    db = sqlite3.connect(journal.JOURNAL)
    assert db.execute("SELECT exit_reason, profit_usdt FROM decisions").fetchall() == [("stop_loss", -2.5)]
    assert [source for source, _ in db.execute("SELECT source, what FROM incidents")] == ["journal"]


# --- the look-ahead check and the kept-aside period ---------------------------------------------------------


def test_the_look_ahead_check_reads_nothing_of_the_kept_aside_period(tmp_path, monkeypatch):
    seen = {}

    def prepare(options, instruments):  # noqa: F811
        seen["range"] = options[options.index("--timerange") + 1]
        raise RuntimeError("far enough")

    dates = pd.date_range("2025-01-01", periods=24 * 200, freq="h", tz="UTC")
    frame = pd.DataFrame({"date": dates, "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0, "volume": 1.0})
    monkeypatch.setattr(market_data.LocalOkxCandles, "candles", lambda self, pair, timeframe: frame)
    monkeypatch.setattr(backtest, "prepare", prepare)
    evaluate.KEPT.write_text(json.dumps({"from": "2025-06-01"}), encoding="utf-8")
    with pytest.raises(RuntimeError, match="far enough"):
        lookahead.check("AgentSlowTrend", days=45)
    first, until = (pd.Timestamp(int(second), unit="s", tz="UTC") for second in seen["range"].split("-"))
    cut = pd.Timestamp("2025-06-01", tz="UTC")
    # Freqtrade reads up to the second it is given, that one included: the candle that opens at the line is not read.
    assert until == cut - pd.Timedelta(seconds=1) and first == cut - HOUR - pd.Timedelta(days=45)


# --- confidence against results ---------------------------------------------------------------------------


def trade(at: int, confidence: float, won: int, condition: str = "up, calm", pair: str = "BTC/USDT") -> dict:
    opened = datetime(2025, 1, 1, tzinfo=UTC) + at * 10 * HOUR
    return {"confidence": confidence, "won": won, "candle": opened.isoformat(), "closed": (opened + 5 * HOUR).isoformat(), "pair": pair, "condition": condition}


def test_a_confidence_that_never_changes_is_said_to_tell_nothing():
    found = calibration.measure([trade(at, 1.0, at % 3 == 0) for at in range(150)])
    assert found["kinds"] == 1 and found["can_be_calibrated"] is False and found["enough"] is True
    assert found["won"] == pytest.approx(1 / 3, abs=0.01) and found["calibration_error"] == pytest.approx(2 / 3, abs=0.01)
    # Saying "the share won so far" beats saying 100% every time, and a constant cannot be read any finer than that.
    assert found["brier_of_share_so_far"] < found["brier"] and found["scored"] == 150 - calibration.WARM_UP


def test_a_confidence_that_tells_winners_from_losers_scores_better_than_the_share_won():
    rows = [trade(at, 0.9 if at % 2 else 0.6, int(at % 2 or at % 10 == 0)) for at in range(400)]
    found = calibration.measure(rows)
    assert found["can_be_calibrated"] is False and found["kinds"] == 2  # two values are still too few to call it calibrated
    rows = [trade(at, (0.9, 0.8, 0.6)[at % 3], int(at % 3 == 0 or (at % 3 == 1 and at % 2))) for at in range(600)]
    found = calibration.measure(rows)
    assert found["can_be_calibrated"] and found["brier"] < found["brier_of_share_so_far"]
    assert found["brier_walk_forward"] <= found["brier"]
    assert [band["trades"] for band in found["reliability"]] == [200, 200, 200] and set(found["by_pair"]) == {"BTC/USDT"}


def test_a_confidence_that_is_always_right_scores_nothing_and_is_still_reported():
    found = calibration.measure([trade(at, 1.0, 1) for at in range(120)])
    assert found["brier"] == 0 and found["brier_of_share_so_far"] == 0
    assert "as stated 0.0000" in calibration.report({"run": "r", "analysts": {"a": found}})


def test_what_closed_later_is_never_used_for_an_earlier_trade():
    rows = [trade(at, 0.8, 1) for at in range(60)]
    late = [row | {"closed": "2030-01-01T00:00:00+00:00"} for row in rows]
    assert calibration.measure(late)["scored"] == 0  # nothing had closed yet when any of them was decided
    assert calibration.measure(rows)["scored"] == 30
    assert calibration.measure([]) == {"trades": 0, "enough": False, "kinds": 0, "can_be_calibrated": False}


def test_confidence_is_read_from_a_run_and_never_from_the_kept_aside_period(run_agent):  # noqa: F811
    trades, _ = run_agent()
    found = calibration.of_run(path=journal.JOURNAL)
    (name, one), = found["analysts"].items()
    assert name == "rules-v1" and one["trades"] == len(trades) and "not recorded" not in one["by_condition"]
    assert "rules-v1" in calibration.report(found)
    evaluate.KEPT.write_text(json.dumps({"from": "2020-01-01"}), encoding="utf-8")
    with pytest.raises(ValueError, match="kept-aside period"):
        calibration.of_run(path=journal.JOURNAL)
    with pytest.raises(ValueError, match="no closed trade"):
        calibration.of_run(strategy="Nobody", path=journal.JOURNAL)


# --- picked from several ----------------------------------------------------------------------------------


def test_training_always_ends_a_window_before_its_test_begins():
    first, last = pd.Timestamp("2024-01-17 08:00", tz="UTC"), pd.Timestamp("2026-05-18 23:00", tz="UTC")
    found = overfit.folds(first, last)
    assert len(found) == 3 and found[-1]["test"][1] == last
    for at, fold in enumerate(found):
        assert fold["train"][0] == first and fold["test"][0] - fold["train"][1] == pd.Timedelta(hours=WINDOW)
        assert fold["test"][0] <= fold["test"][1] and (at == 0 or fold["test"][0] > found[at - 1]["test"][1])
    with pytest.raises(ValueError, match="too short"):
        overfit.folds(first, first + pd.Timedelta(days=20))


def test_noise_is_found_to_be_overfitted_and_a_real_lead_is_not():
    weeks = 120
    # Strategies that are each good in one block and nothing elsewhere: the best of the past is never the best later.
    noise = {f"s{at}": [5.0 if week // 15 == at else -0.5 for week in range(weeks)] for at in range(8)}
    found = overfit.chosen_then_tested(noise)
    assert found["ways"] == 70 and found["overfitting"] > 0.5 and found["pick_made_when_studied"] > 0 > found["pick_made_afterwards"]
    real = {f"s{at}": [0.1 * at + (0.05 if (week + at) % 2 else -0.05) for week in range(weeks)] for at in range(8)}
    found = overfit.chosen_then_tested(real)
    assert found["overfitting"] == 0 and found["picked"] == {"s7": 1.0}
    # Pure chance reads about one half, also for an odd number of strategies, where a pick can land exactly in the middle.
    drawn = np.random.default_rng(7)
    by_chance = [overfit.chosen_then_tested({f"s{at}": drawn.normal(size=weeks).tolist() for at in range(5)})["overfitting"] for _ in range(60)]
    assert 0.42 < sum(by_chance) / len(by_chance) < 0.58
    with pytest.raises(ValueError, match="at least two"):
        overfit.chosen_then_tested({"one": [1.0] * weeks})
    with pytest.raises(ValueError, match="same weeks"):
        overfit.chosen_then_tested({"one": [1.0] * weeks, "two": [1.0] * (weeks - 1)})


def test_only_strategies_that_could_be_picked_are_picked_from(monkeypatch):
    weeks = [1.0, -0.5] * 40
    one = {"data": "p", "version": "v", "weeks": weeks, "train": {"trades": 9}}
    trials = {
        "AgentSlowTrend": one, "AgentStrategy": one | {"weeks": weeks[::-1]}, "RegimeTrend": one | {"weeks": [0.2] * 80},
        "Plain": one, "AdviserTrend": one | {"train": {"trades": 0}}, "SlowTrend4h": one | {"data": "other prices"},
    }  # fmt: skip
    asked = gated.ungated  # "Plain" stands for a strategy outside the gate: the project keeps none
    monkeypatch.setattr(gated, "ungated", lambda name: ["Plain is not built on GatedStrategy"] if name == "Plain" else asked(name))
    monkeypatch.setattr(compare, "current", lambda name: "v" if name != "RegimeTrend" else "newer")
    found = overfit.of_trials(trials)
    assert found["picking"]["strategies"] == ["AgentSlowTrend", "AgentStrategy", "RegimeTrend"]
    assert set(found["left_out"]) == {"Plain", "AdviserTrend", "SlowTrend4h"} and found["measured_on_older_code"] == ["RegimeTrend"]
    assert [part["part"] for part in found["walk_forward"]["AgentSlowTrend"]] == [2, 3, 4]
    assert "left out: Plain, it does not trade through the risk gate" in overfit.report(found)
    with pytest.raises(ValueError, match="no trial yet"):
        overfit.of_trials({})
