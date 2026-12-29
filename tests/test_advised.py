"""Each answer of the adviser is tied to the decision that hung on it, and its objections are followed to what came of them.

No test asks a real model: every answer here is invented.
"""

import hashlib
import json
import sqlite3
import sys
from contextlib import closing
from datetime import UTC, datetime, timedelta

import pytest
from freqtrade.data.history import get_datahandler
from freqtrade.enums import CandleType
from test_backtest import instruments  # noqa: F401
from test_new_generation import invented

from okx_agent import advised, adviser, backtest, journal, redecide, safety
from okx_agent.analyst import Proposal
from okx_agent.risk import Limits, Verdict


sys.path.append(str(safety.DEFAULT_CONFIG.parent / "strategies"))
import AdviserTrend  # noqa: E402


START = datetime(2026, 1, 1, tzinfo=UTC)
YES, NO = Verdict(True, ()), Verdict(False, ("confidence too low",))


def book(strategy, when=""):
    made = journal.Journal(f"experiment {strategy}{when}", "x-v1", strategy=strategy)
    made.period(START, START + timedelta(hours=500))
    return made


def decided(made, hour, profit=None, advice=None, pair="BTC/USDT"):
    """One purchase put to the gate. With a profit it was bought and has closed; `advice` is the link the gate writes."""
    candle = START + timedelta(hours=hour)
    made.record(Proposal(pair, candle, "buy", 1.0, "test"), YES if profit is not None else NO, {"advice": advice} if advice else {}, candle + timedelta(hours=1))
    if profit is not None:
        made.db.execute("UPDATE decisions SET profit_usdt=?, closed=? WHERE run=? AND pair=? AND candle=?", (profit, (candle + timedelta(hours=9)).isoformat(), made.run, pair, candle.isoformat()))
    made.db.commit()


def link(objects, answer="a1", heard=True):
    return {"heard": heard, "objects": objects if heard else None, "answer": answer if heard else None, "prompt": "p1", "shown": "s"}


def test_an_objection_is_followed_to_what_the_same_purchase_did_without_the_adviser():
    plain, with_adviser = book("AgentSlowTrend"), book("AdviserTrend")
    for hour, profit in ((1, -2.0), (2, 3.0), (3, -1.0), (4, 5.0), (6, 1.5), (8, 0.0)):
        decided(plain, hour, profit)
    decided(with_adviser, 1, advice=link(True, "a1"))  # it objected, and without it the trade lost 2: useful
    decided(with_adviser, 2, advice=link(True, "a2"))  # it objected, and without it the trade gained 3: a false warning
    decided(with_adviser, 3, advice=link(True, "a1"))  # useful again, and the same kept answer as the first
    decided(with_adviser, 4, profit=5.0, advice=link(False, "a3"))  # no objection, bought, gained
    decided(with_adviser, 5, advice=link(True, "a4"))  # it objected to a purchase the plain run never made: unknown
    decided(with_adviser, 6, advice=link(None, heard=False))  # not heard: nothing bought, and nothing counted for or against
    decided(with_adviser, 7)  # refused by the gate itself: the adviser was never asked
    decided(with_adviser, 8, advice=link(True, "a5"))  # it objected, and without it the trade ended exactly even: neither
    decided(with_adviser, 9, advice={"heard": None, "why": "the link could not be read"})  # counted apart, as what it is
    found = advised.of()
    assert (found["asked"], found["heard"], found["not_heard"], found["unreadable"], found["answers"]) == (8, 6, 1, 1, 5)
    assert (found["agreed"], found["objected"], found["objections_known"], found["objections_unknown"]) == (1, 5, 4, 1)
    assert (found["useful"], found["false"], found["even"], found["avoided_losses"], found["missed_gains"]) == (2, 1, 1, 3.0, 3.0)
    assert found["useful_rate"] == 0.5 and found["false_rate"] == 0.25 and found["enough"] is False
    assert found["with"] == {"trades": 1, "won": 1, "profit": 5.0} and found["without"] == {"trades": 6, "won": 3, "profit": 6.5}
    said = advised.report(found)
    assert "useful warnings (the trade lost): 2 (50%), 3.00 USDT of losses avoided" in said
    assert "false warnings (the trade gained): 1 (25%), 3.00 USDT of gains missed" in said
    assert "neither (the trade ended exactly even): 1" in said and "for 1 the link to its answer could not be read" in said
    assert "TOO FEW" in said and "difference -1.50 USDT" in said and "of those nothing is known" in said
    assert "runs: experiment AdviserTrend  and  experiment AgentSlowTrend, both 2026-01-01" in said


def test_a_run_whose_decisions_name_no_answer_measures_nothing_and_says_so(capsys, monkeypatch):
    plain, with_adviser = book("AgentSlowTrend"), book("AdviserTrend")
    decided(plain, 1, -2.0)
    decided(with_adviser, 1)
    assert "NOTHING TO MEASURE" in advised.report(advised.of())
    monkeypatch.setattr(sys, "argv", ["advised", "--strategy", "Nowhere"])
    assert advised.main() == 1 and capsys.readouterr().out.startswith("NOT MEASURED: the journal holds no study run of Nowhere")


def test_two_versions_of_the_question_in_one_run_are_named():
    plain, with_adviser = book("AgentSlowTrend"), book("AdviserTrend")
    decided(plain, 1, 1.0)
    decided(with_adviser, 1, advice=link(True))
    decided(with_adviser, 2, advice=link(True) | {"prompt": "p2"})
    assert "2 versions of the question are mixed" in advised.report(advised.of())


def test_the_kept_aside_period_is_not_measured_in_either_run(monkeypatch):
    plain, with_adviser = book("AgentSlowTrend"), book("AdviserTrend")
    decided(plain, 1, 1.0)
    decided(plain, 20, 1.0)  # only the run without an adviser reaches past the line
    decided(with_adviser, 1, advice=link(True))
    monkeypatch.setattr(backtest, "line", lambda *_: __import__("pandas").Timestamp(START + timedelta(hours=10)))
    with pytest.raises(ValueError, match="experiment AgentSlowTrend holds 1 decisions of the kept-aside period"):
        advised.of()


def test_a_purchase_held_past_the_line_counts_as_one_whose_outcome_is_not_known(monkeypatch):
    plain, with_adviser = book("AgentSlowTrend"), book("AdviserTrend")
    decided(plain, 1, -2.0)  # closes at hour 10
    decided(plain, 5, -7.0)  # bought before the line, and closes at hour 14: past it
    decided(with_adviser, 1, advice=link(True))
    decided(with_adviser, 5, advice=link(True, "a2"))
    monkeypatch.setattr(backtest, "line", lambda *_: __import__("pandas").Timestamp(START + timedelta(hours=12)))
    found = advised.of()
    assert (found["objected"], found["objections_known"], found["objections_unknown"]) == (2, 1, 1)
    assert found["avoided_losses"] == 2.0 and found["without"]["trades"] == 1


def test_two_runs_of_different_periods_or_limits_are_not_set_side_by_side():
    plain, with_adviser = book("AgentSlowTrend"), book("AdviserTrend")
    decided(plain, 1, 1.0)
    decided(with_adviser, 1, advice=link(True))
    whole = plain.db.execute("SELECT last FROM runs WHERE run=?", (plain.run,)).fetchone()[0]
    plain.db.execute("UPDATE runs SET last=? WHERE run=?", ((START + timedelta(hours=90)).isoformat(), plain.run))  # a short comparison run
    plain.db.commit()
    with pytest.raises(ValueError, match="cover different periods"):
        advised.of()
    plain.db.execute("UPDATE runs SET last=? WHERE run=?", (whole, plain.run))
    plain.mark(START, limits={"max_stake": 50})
    with_adviser.mark(START, limits={"max_stake": 40})
    plain.db.commit(), with_adviser.db.commit()
    with pytest.raises(ValueError, match="different limits"):
        advised.of()


@pytest.fixture
def data(tmp_path, monkeypatch):
    folder = tmp_path / "okx"
    folder.mkdir()
    for pair in Limits.pairs:
        get_datahandler(folder, "feather").ohlcv_store(pair, "1h", invented(), CandleType.SPOT)

    def send(model, system, text):
        objects = hashlib.sha256(text.encode()).digest()[0] % 2 == 0
        return {"objects": objects, "reason": "An invented reason.", "reason_ar": "سبب مخترع.", "input_tokens": 1, "output_tokens": 1}

    monkeypatch.setattr(adviser, "send", send)
    return folder


def test_the_gate_writes_beside_each_decision_which_kept_answer_it_hung_on(data, instruments):  # noqa: F811
    for strategy in ("AgentSlowTrend", "AdviserTrend"):
        backtest.run(["--strategy", strategy, "--datadir", str(data), "--export", "none", "--cache", "none"], instruments)
    with closing(sqlite3.connect(journal.JOURNAL)) as db:
        db.row_factory = sqlite3.Row
        rows = [dict(row) for row in db.execute("SELECT * FROM decisions WHERE analyst='adviser-trend-v1'")]
    with closing(sqlite3.connect(adviser.ANSWERS)) as kept:
        answers = {key: (asked, bool(objects), question) for key, asked, objects, question in kept.execute("SELECT key, asked, objects, question FROM answers")}
    asked = [row for row in rows if not row["reason"].endswith("; adviser: not asked")]
    assert asked
    for row in rows:
        facts = json.loads(row["facts"])
        if row not in asked:
            assert "advice" not in facts  # the gate refused it by itself: no question, no link
            continue
        given = facts["advice"]
        # The link names an answer that is kept, says the same as it, and was made from this coin's hour.
        answered, objects, question = answers[given["answer"]]
        assert given["heard"] is True and given["objects"] == objects == (row["confidence"] == 0.5) and given["answered"] == answered
        assert given["prompt"] == AdviserTrend.PROMPT and given["shown"] == hashlib.sha256(question.encode()).hexdigest()[:16]
        assert given["model"] == AdviserTrend.MODEL and row["pair"] not in question and row["candle"][:10] not in question
    # The decisions still come out the same when the rules are asked again from the record.
    again = redecide.run(rows[0]["run"])
    assert again["decisions"] == again["same"] == len(rows) and again["differ"] == []
    found = advised.of()
    assert found["asked"] == found["heard"] == len(asked) and found["objected"] + found["agreed"] == len(asked)
    assert found["objected"] == sum(row["confidence"] == 0.5 for row in asked) and found["prompts"] == [AdviserTrend.PROMPT]


def test_an_answer_to_another_question_is_not_used_and_counts_as_not_heard(monkeypatch):
    analyst = AdviserTrend.AdviserTrendAnalyst()
    technical = Proposal("BTC/USDT", START, "buy", 1.0, "a new week high", {"close": 100.0})
    analyst.waiting["BTC/USDT", START] = (technical, {"rsi14": 60.0}, "the question of this hour")
    monkeypatch.setattr(adviser, "ask", lambda *_: adviser.Advice(False, "fine", "حسن", key="the name of another question", answered="2026-01-01T00:00:00+00:00", model="m"))
    said = analyst.second_opinion(technical)
    assert said.confidence == 0.0 and said.reason.endswith("adviser: not heard")
    given = analyst.advice_given("BTC/USDT", START)
    assert given["heard"] is False and given["answer"] is None and given["prompt"] == AdviserTrend.PROMPT
    with closing(journal.connect(journal.JOURNAL)) as db:
        assert "belongs to another question" in db.execute("SELECT what FROM incidents").fetchone()[0]
    assert analyst.advice_given("ETH/USDT", START) is None


def test_the_name_an_answer_is_kept_under_is_what_it_always_was(monkeypatch):
    # Another formula would leave every answer that was paid for unfound, in silence.
    monkeypatch.setattr(adviser, "by_plan", lambda: False)
    assert adviser.named("m", "s", "q") == (hashlib.sha256(b"m\nmedium\ns\nq").hexdigest(), "m")
    monkeypatch.setattr(adviser, "by_plan", lambda: True)
    assert adviser.named("m", "s", "q") == (hashlib.sha256(b"m through the plan\nmedium\ns\nq").hexdigest(), "m through the plan")


def gate(monkeypatch):
    """The adviser's strategy with one purchase waiting for its second opinion, and nothing held."""
    import pandas as pd
    from freqtrade.persistence import Trade
    from freqtrade.resolvers import StrategyResolver

    config = safety.effective_config() | {"strategy": "AdviserTrend", "user_data_dir": safety.DEFAULT_CONFIG.parent}
    agent = StrategyResolver.load_strategy(config)
    agent.dp = None
    agent.bot_start()
    monkeypatch.setattr(Trade, "get_trades_proxy", lambda **kwargs: [])
    technical = Proposal("BTC/USDT", START, "buy", 1.0, "a new week high", {"close": 100.0})
    analyst = agent.team[0]
    agent.proposals[analyst.name]["BTC/USDT", START], agent.complete["BTC/USDT", START] = technical, True
    agent.market["BTC/USDT"] = pd.DataFrame({"condition": "up, calm", "reach": 0.03}, index=[pd.Timestamp(START)])
    analyst.waiting["BTC/USDT", START] = (technical, {"rsi14": 60.0}, "the question of this hour")
    asks = lambda: agent.confirm_trade_entry("BTC/USDT", "limit", 0.001, 50_000, "GTC", START + timedelta(hours=1), analyst.name, "long")  # noqa: E731
    return analyst, asks


def answer(objects):
    key, name = adviser.named(AdviserTrend.MODEL, AdviserTrend.SYSTEM, "the question of this hour")
    return adviser.Advice(objects, "a reason", "سبب", key=key, answered="2026-01-01T00:30:00+00:00", model=name)


def lines():
    with closing(sqlite3.connect(journal.JOURNAL)) as db:
        return [(approved, confidence, json.loads(facts)["advice"]) for approved, confidence, facts in db.execute("SELECT approved, confidence, facts FROM decisions ORDER BY id")]


def test_a_link_that_cannot_be_read_changes_nothing_of_the_decision_and_is_written_as_what_it_is(monkeypatch):
    analyst, asks = gate(monkeypatch)
    monkeypatch.setattr(adviser, "ask", lambda *_: answer(False))

    def broken(pair, candle):
        raise RuntimeError("the link is gone")

    monkeypatch.setattr(analyst, "advice_given", broken)
    assert asks() is True  # the adviser did not object, so the purchase stands as it would have
    ((approved, confidence, advice),) = lines()
    assert (approved, confidence, advice["heard"]) == (1, 1.0, None) and "could not be read" in advice["why"]


def test_an_adviser_first_not_heard_and_then_objecting_leaves_two_decisions_each_with_its_own_link(monkeypatch):
    analyst, asks = gate(monkeypatch)
    monkeypatch.setattr(adviser, "ask", lambda *_: None)
    assert asks() is False and asks() is False  # asked twice in the hour while the service is down: written once
    monkeypatch.setattr(adviser, "ask", lambda *_: answer(True))
    assert asks() is False  # refused in the same words, "confidence too low", and still another decision
    first, second = lines()
    assert (first[0], first[1], first[2]["heard"], first[2]["answer"]) == (0, 0.0, False, None)
    assert (second[0], second[1], second[2]["heard"], second[2]["objects"]) == (0, 0.5, True, True)
    assert second[2]["answer"] == answer(True).key and second[2]["answered"] == "2026-01-01T00:30:00+00:00"
