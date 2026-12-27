"""The committee: who sits, what each member says, how the argument ends, and what it remembers. Invented numbers throughout."""

import ast
import dataclasses
import json
import sqlite3
import sys
from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
import pytest
from freqtrade.data.history import get_datahandler
from freqtrade.enums import CandleType
from test_backtest import instruments  # noqa: F401
from test_new_generation import invented

from okx_agent import backtest, journal, lookahead, safety
from okx_agent.analyst import WINDOW, Proposal
from okx_agent.risk import Limits, review


sys.path.append(str(safety.DEFAULT_CONFIG.parent / "strategies"))
import AgentCommittee as committee  # noqa: E402
from AgentCommittee import CommitteeAnalyst, Memory, decide  # noqa: E402


NOW = datetime(2026, 3, 1, 12, tzinfo=UTC)
HOUR = timedelta(hours=1)


def seen(**changed):
    """The numbers of an hour in which everything agrees: a rising, calm market at a new week high on heavy trading."""
    clean = {
        "condition": "up, calm", "trend": "up", "close": 110.0, "high": 110.5, "low": 108.0, "close24": 105.0,
        "high168": 109.0, "low48": 100.0, "ema50": 106.0, "ema200": 102.0, "reach": 0.03, "cmf24": 0.2,
        "volume": 20.0, "volume24": 10.0, "turnover24": 2e6, "turnover_usual": 1e6,
    }  # fmt: skip
    return clean | changed


def said(memory=None, **changed):
    return decide("BTC/USDT", NOW - HOUR, seen(**changed), memory or Memory())


def gate(proposal, condition="up, calm"):
    return review(
        proposal, 25.0, NOW, [], [], exposure=0.0, complete=True, halted=False,
        reach=0.03, condition=condition, linked_exposure=0.0,
    )  # fmt: skip


def test_the_proposal_keeps_its_shape_and_the_file_reaches_no_model_and_no_network():
    assert [part.name for part in dataclasses.fields(Proposal)] == ["pair", "candle", "action", "confidence", "reason", "evidence"]
    found = said()
    assert isinstance(found, Proposal) and type(found.confidence) is float
    assert all(type(value) is float for value in found.evidence.values())
    imported = set()
    for node in ast.walk(ast.parse((safety.DEFAULT_CONFIG.parent / "strategies" / "AgentCommittee.py").read_text())):
        if isinstance(node, ast.Import):
            imported |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add((node.module or "").split(".")[0])
    assert imported == {"collections", "dataclasses", "datetime", "numpy", "talib", "pandas", "okx_agent"}


def test_the_meta_agent_seats_a_team_for_the_market_and_only_a_rising_market_is_bought():
    assert committee.team("up, calm") is committee.TREND and committee.team("up, wild") is committee.CAUTIOUS
    for other in ("flat, calm", "flat, wild", "down, calm", "down, wild", "unknown"):
        assert committee.team(other) is committee.STANDBY
    for sitting in (committee.TREND, committee.CAUTIOUS):
        assert sum(sitting.weights.values()) == pytest.approx(1) and set(sitting.weights) == set(committee.SPECIALISTS)
    # In a wild market trading has to confirm the price, so its specialist counts for more.
    assert committee.CAUTIOUS.weights["flow"] > committee.TREND.weights["flow"]


def test_when_everything_agrees_the_committee_buys_and_the_gate_accepts():
    found = said()
    assert (found.action, found.confidence) == ("buy", 1.0) and gate(found).approved
    assert found.reason == (
        "team trend; new week high; 50-hour average above the 200-hour; higher than a day ago; market rising;"
        " buyers closed the hours high; volume above its 24-hour mean; a day's trading at least the usual"
    )
    e = found.evidence
    assert (e["technical"], e["regime"], e["flow"], e["bull"], e["bear"], e["critic"]) == (1.0, 1.0, 1.0, 1.0, 0.0, 0.0)
    assert (e["close"], e["high168"], e["low48"]) == (110.0, 109.0, 100.0)
    # Without a new week high nothing is on the table, however good the rest looks.
    waiting = said(high168=111.0)
    assert waiting.action == "hold" and "new week high" not in waiting.reason


def test_in_a_range_the_committee_stands_aside():
    for condition in ("flat, calm", "flat, wild"):
        found = said(condition=condition, trend="flat")
        assert (found.action, found.confidence, found.reason) == ("hold", 0.0, "team standby")
    # It still leaves what it holds: a two-day low is a reason in any market.
    low = said(condition="flat, calm", trend="flat", close=99.0, low=98.5, high=100.0)
    assert (low.action, low.reason) == ("sell", "close below the lowest close of the last 48 hours")
    falling = said(condition="down, wild", trend="down")
    assert (falling.action, falling.reason) == ("sell", "the market turned down")


def test_in_a_wild_market_the_same_weak_confirmation_is_no_longer_enough():
    weak = {"cmf24": -0.1, "volume": 5.0}  # only one of the flow specialist's three checks passes
    calm, wild = said(**weak), said(condition="up, wild", **weak)
    assert (calm.action, calm.confidence) == ("buy", 0.8) and gate(calm).approved
    assert (wild.action, wild.confidence) == ("buy", 0.7333) and "team cautious trend" in wild.reason
    refused = gate(wild, "up, wild")
    assert not refused.approved and refused.reasons == ("confidence too low",)
    # With trading behind it, a wild market is bought too. The gate then halves the stake by itself.
    assert said(condition="up, wild").confidence == 1.0 and gate(said(condition="up, wild"), "up, wild").approved


def test_when_the_signals_disagree_the_bear_is_heard_and_the_gate_refuses():
    # A new week high in a rising market, but the hour gave most of it back and trading did not follow.
    found = said(high=114.0, low=109.0, cmf24=-0.3, volume=4.0)
    assert found.action == "buy" and found.confidence == pytest.approx(0.8 - 0.1)
    assert found.reason.endswith("bear: the hour closed in the lower half of its range")
    assert (found.evidence["technical"], found.evidence["flow"], found.evidence["bear"]) == (1.0, 0.333333, 0.1)
    assert gate(found).reasons == ("confidence too low",)
    # Bought too late: three usual days' ranges above the long average.
    late = said(ema200=99.0)
    assert late.confidence == 0.9 and "bear: stretched far above its long average" in late.reason
    # Each objection counts by itself, and the confidence never leaves the range the gate understands.
    both = said(ema200=99.0, high=114.0, low=109.0)
    assert both.confidence == 0.8 and both.evidence["bear"] == 0.2
    assert said(ema50=101.0, close24=120.0, cmf24=-1, volume=1, turnover24=1, ema200=99.0, high=114.0, low=109.0).confidence >= 0


def entry(memory, price, when, confidence=1.0):
    memory.learn(Proposal("BTC/USDT", when, "buy", confidence, "", {"close": price}))


def leave(memory, price, when):
    memory.learn(Proposal("BTC/USDT", when, "sell", 1.0, "", {"close": price}))


def test_the_committee_remembers_its_own_entries_and_how_they_ended():
    memory = Memory()
    leave(memory, 100.0, NOW - 90 * HOUR)  # nothing was open: nothing to remember
    entry(memory, 100.0, NOW - 80 * HOUR, confidence=0.7)  # it did not believe in this one itself
    assert memory.entered is None and not memory.ended
    entry(memory, 100.0, NOW - 60 * HOUR)
    entry(memory, 105.0, NOW - 59 * HOUR)  # already in: the first price stands
    assert memory.entered == 100.0
    leave(memory, 99.0, NOW - 50 * HOUR)
    when, result = memory.ended[-1]
    assert when == NOW - 50 * HOUR and result == pytest.approx(99 / 100 - 1 - committee.COST) and memory.entered is None
    # Short memory: a failure counts for three days, a gain never.
    assert memory.failed(NOW) == 1 and memory.failed(NOW + 23 * HOUR) == 0
    entry(memory, 100.0, NOW - 40 * HOUR)
    leave(memory, 103.0, NOW - 30 * HOUR)
    assert memory.failed(NOW) == 1 and len(memory.ended) == 2 and memory.lesson() is None  # too few to say anything


def test_after_a_failed_entry_the_critic_asks_for_more():
    memory = Memory()
    entry(memory, 100.0, NOW - 30 * HOUR)
    leave(memory, 98.0, NOW - 20 * HOUR)
    once = said(memory)
    assert once.confidence == 0.9 and once.reason.endswith("critic: an entry failed in the last three days")
    assert (once.evidence["failed72"], once.evidence["critic"], once.evidence["remembered"]) == (1.0, 0.1, 1.0)
    # After a whipsaw, a setup that would just have passed does not: that is the guard against buying it again.
    assert said(cmf24=-0.1, volume=5.0).confidence == 0.8 and said(memory, cmf24=-0.1, volume=5.0).confidence == 0.7
    for hours in (18, 12, 6):
        entry(memory, 100.0, NOW - hours * HOUR)
        leave(memory, 98.0, NOW - (hours - 2) * HOUR)
    often = said(memory)
    assert often.evidence["failed72"] == 4.0 and often.confidence == 0.8  # no more than two such objections
    assert often.reason.count("critic: an entry failed in the last three days") == 2
    # Deciding does not change what is remembered.
    assert len(memory.ended) == 4 and memory.entered is None


def test_the_critic_reflects_on_its_last_entries_once_there_are_enough():
    def after(results):
        memory = Memory()
        for number, result in enumerate(results):
            start = NOW - (2000 - 100 * number) * HOUR  # all of it long ago, so short memory is silent
            entry(memory, 100.0, start)
            leave(memory, 100.0 * (1 + result + committee.COST), start + 10 * HOUR)
        return memory, said(memory)

    memory, found = after([-0.01] * 4)
    assert memory.lesson() is None and found.confidence == 1.0
    memory, found = after([-0.01] * 5)
    assert memory.lesson() == pytest.approx(-0.01) and found.confidence == 0.9
    assert found.reason.endswith("critic: its recent entries on this coin lost on average")
    assert (found.evidence["remembered"], found.evidence["remembered_mean"]) == (5.0, -0.01)
    # One large gain outweighs several small losses, as it does for whoever follows a trend.
    memory, found = after([-0.01] * 4 + [0.08])
    assert memory.lesson() > 0 and found.confidence == 1.0
    # Only the last ten entries are reflected on.
    memory, found = after([-0.05] * 6 + [0.01] * 10)
    assert len(memory.ended) == 10 and memory.lesson() == pytest.approx(0.01) and found.confidence == 1.0


def candles(close, high=None, low=None, volume=10.0):
    close = np.asarray(close, dtype=float)
    opened = np.concatenate([[close[0]], close[:-1]])
    return pd.DataFrame(
        {
            "date": pd.date_range("2026-01-01", periods=len(close), freq="h", tz="UTC"),
            "open": opened,
            "high": np.maximum(opened, close) + 1 if high is None else high,
            "low": np.minimum(opened, close) - 1 if low is None else low,
            "close": close,
            "volume": volume,
        }
    )


def test_the_numbers_come_from_the_window_and_from_nothing_after_it():
    rising = 1000 + np.arange(WINDOW) * 0.5
    frame = candles(rising, high=rising, low=rising - 2, volume=np.linspace(5, 15, WINDOW))
    f = committee.facts(frame)
    assert (f["close"], f["close24"], f["high168"], f["low48"]) == (rising[-1], rising[-25], rising[-2], rising[-49])
    assert f["trend"] == "up" and f["cmf24"] == pytest.approx(1.0)  # every hour closed at its top
    assert f["volume"] == 15.0 and f["volume24"] == pytest.approx(frame["volume"].iloc[-25:-1].mean())
    assert f["turnover24"] == pytest.approx((frame["close"] * frame["volume"]).iloc[-24:].sum())
    assert f["turnover24"] > f["turnover_usual"]
    assert committee.facts(candles(rising, high=rising + 2, low=rising))["cmf24"] == pytest.approx(-1.0)
    assert committee.facts(candles(rising, high=rising, low=rising))["cmf24"] == 0.0  # hours without a range say nothing
    # The analyst reads nothing older than its window.
    longer = pd.concat([candles(np.full(300, 5000.0)), frame], ignore_index=True)
    longer["date"] = pd.date_range("2025-12-01", periods=len(longer), freq="h", tz="UTC")
    assert CommitteeAnalyst().propose("BTC/USDT", longer) == CommitteeAnalyst().propose("BTC/USDT", longer.iloc[-WINDOW:])
    short = CommitteeAnalyst().propose("BTC/USDT", frame.iloc[1:])
    assert (short.action, short.reason) == ("hold", f"needs {WINDOW} candles")


def asked(analyst, pair, frame, hours):
    return [analyst.propose(pair, frame.iloc[end - WINDOW : end]) for end in hours]


def test_the_same_hours_always_give_the_same_proposals_and_one_coin_teaches_nothing_about_another():
    frame, other = invented(), invented()
    other["close"] = other["close"] * 2 + 30 * np.cos(np.arange(len(other)) / 11)
    other["high"], other["low"] = other["close"] + 20, other["close"] - 20
    hours = range(WINDOW, 1100)
    first = CommitteeAnalyst()
    told = asked(first, "BTC/USDT", frame, hours)
    assert {"buy", "sell", "hold"} == {found.action for found in told}
    assert any("critic: " in found.reason for found in told) and len(first.memory["BTC/USDT"].ended) > 2
    remembered = list(first.memory["BTC/USDT"].ended)
    # Asked again about hours it has answered, it says the same and learns nothing twice.
    assert asked(first, "BTC/USDT", frame, hours) == told and list(first.memory["BTC/USDT"].ended) == remembered
    # An hour before the ones it still knows is answered, and teaches nothing either.
    first.said["BTC/USDT"].pop(next(iter(first.said["BTC/USDT"])))
    assert first.propose("BTC/USDT", frame.iloc[:WINDOW]).candle == told[0].candle
    assert list(first.memory["BTC/USDT"].ended) == remembered
    # Another committee, given the same hours, says exactly the same.
    assert asked(CommitteeAnalyst(), "BTC/USDT", frame, hours) == told
    # What it learned on one coin changes nothing of what it says about another.
    alone = asked(CommitteeAnalyst(), "ETH/USDT", other, hours)
    assert asked(first, "ETH/USDT", other, hours) == alone and set(first.memory) == {"BTC/USDT", "ETH/USDT"}
    # Later hours change nothing of what was said: the future cannot reach back.
    later = frame.copy()
    later.loc[900:, ["open", "high", "low", "close"]] *= 1.5
    assert asked(CommitteeAnalyst(), "BTC/USDT", later, range(WINDOW, 900)) == told[: 900 - WINDOW]


@pytest.fixture
def data(tmp_path):
    folder = tmp_path / "okx"
    folder.mkdir()
    for pair in ("BTC/USDT", "ETH/USDT"):
        get_datahandler(folder, "feather").ohlcv_store(pair, "1h", invented(), CandleType.SPOT)
    return folder


def test_its_trades_pass_the_risk_gate_and_the_journal_keeps_the_whole_argument(data, instruments):  # noqa: F811
    options = ["--strategy", "AgentCommittee", "--datadir", str(data), "--export", "none", "--cache", "none"]
    trades = backtest.run(options, instruments).all_bt_content["AgentCommittee"]["results"]
    db = sqlite3.connect(journal.JOURNAL)
    db.row_factory = sqlite3.Row
    rows = db.execute("SELECT * FROM decisions").fetchall()
    db.close()
    approved = [row for row in rows if row["approved"]]
    assert len(trades) == len(approved) > 0 and {row["analyst"] for row in rows} == {"committee-v1"}
    assert set(trades["enter_tag"]) == {"committee-v1"} and trades["stake_amount"].max() <= Limits.max_stake + 1e-9
    assert set(trades["exit_reason"]) <= {"exit_signal", "stop_loss", "force_exit"}
    assert all(row["confidence"] >= Limits.min_confidence for row in approved)
    # Every entry it considered is there with its argument, also the ones it talked itself out of.
    assert all(row["reason"].startswith("team ") and "new week high" in row["reason"] for row in rows)
    assert all({"technical", "regime", "flow", "bull", "bear", "critic", "failed72"} <= set(json.loads(row["evidence"])) for row in rows)
    weak = [row for row in rows if row["confidence"] < Limits.min_confidence]
    assert weak and all("confidence too low" in row["risk_reasons"] for row in weak)


def test_it_does_not_look_ahead(data, instruments):  # noqa: F811
    found = lookahead.check("AgentCommittee", days=45, trades=4, data=data, instruments=instruments)
    assert found["enough"] and not found["looks_ahead"], found
    assert found["changed"] == {"entries": 0, "exits": 0, "columns": []}
