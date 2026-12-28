"""How much two analysts propose the same purchases, read from the journal and from nothing after the kept-aside line."""

import sys
from datetime import UTC, datetime, timedelta

import pytest

from okx_agent import backtest, journal, overlap
from okx_agent.analyst import Proposal
from okx_agent.risk import Verdict


START = datetime(2026, 1, 1, tzinfo=UTC)
YES, NO = Verdict(True, ()), Verdict(False, ("too many open trades",))


def run(strategy, analyst, hours, bought=(), kind="experiment", stepped=(), when=""):
    book = journal.Journal(f"{kind} {strategy}{when}", analyst, strategy=strategy)
    book.period(START, START + timedelta(hours=100))
    for hour in hours:
        book.record(Proposal("BTC/USDT", START + timedelta(hours=hour), "buy", 1.0, "test"), YES if hour in bought else NO)
    for hour in stepped:
        book.outranked(Proposal("BTC/USDT", START + timedelta(hours=hour), "buy", 1.0, "test"), "another", "went first")
    book.db.commit()
    return book


def test_two_analysts_are_set_side_by_side_by_the_hours_they_proposed_and_bought():
    run("One", "a-v1", [1, 2, 3, 4], bought=[1, 2])
    run("Two", "b-v1", [3, 4, 5], bought=[5], stepped=[6])  # a proposal that stepped aside is still a proposal
    found = overlap.of()
    assert found["analysts"] == [
        {"strategy": "One", "analyst": "a-v1", "proposed": 4, "bought": 2},
        {"strategy": "Two", "analyst": "b-v1", "proposed": 4, "bought": 1},
    ]
    (pair,) = found["pairs"]
    assert pair["proposed"] == {"both": 2, "either": 6, "share": pytest.approx(2 / 6)}
    assert pair["bought"] == {"both": 0, "either": 3, "share": 0.0}
    said = overlap.report(found)
    assert "One/a-v1  and  Two/b-v1: proposed 2 of 6 the same (33%); bought 0 of 3 the same (0%)" in said
    assert "ONE OPINION HEARD TWICE" not in said and "does not say which of them is right" in said


def test_analysts_that_propose_the_same_hours_are_called_one_opinion_and_the_newest_run_is_the_one_read():
    run("One", "a-v1", [1, 2, 3, 4], bought=[1])
    run("Two", "b-v1", [50, 60])  # an older run of Two, replaced by the next
    run("Two", "b-v1", [1, 2, 3], bought=[1], when=" later")
    found = overlap.of(["One", "Two"])
    assert found["pairs"][0]["proposed"]["share"] == 0.75 and found["pairs"][0]["bought"]["share"] == 1.0
    assert "ONE OPINION HEARD TWICE" in overlap.report(found)


def test_paper_trading_and_the_kept_aside_period_are_not_read(monkeypatch, capsys):
    run("One", "a-v1", [1, 2])
    run("Live", "c-v1", [1, 2], kind=journal.LIVE.strip())
    assert [one["strategy"] for one in overlap.of()["analysts"]] == ["One"]
    with pytest.raises(ValueError, match="no study run of Live, Nowhere"):
        overlap.of(["One", "Live", "Nowhere"])
    monkeypatch.setattr(backtest, "line", lambda *_: __import__("pandas").Timestamp(START + timedelta(hours=2)))
    with pytest.raises(ValueError, match="1 proposals of the kept-aside period"):
        overlap.of(["One"])
    monkeypatch.setattr(sys, "argv", ["overlap", "--strategies", "One"])
    assert overlap.main() == 1 and capsys.readouterr().out.startswith("NOT MEASURED: ")
