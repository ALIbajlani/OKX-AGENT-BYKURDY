import ast
import sqlite3
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest
from freqtrade.data.history import get_datahandler
from freqtrade.enums import CandleType
from freqtrade.resolvers import StrategyResolver
from test_backtest import instruments, invented_candles  # noqa: F401

from okx_agent import backtest, journal, safety
from okx_agent.analyst import WINDOW, Proposal, RuleAnalyst
from okx_agent.risk import ClosedTrade, Limits, Verdict, review, room, sized


NOW = datetime(2026, 1, 10, 12, tzinfo=UTC)
BUY = Proposal("BTC/USDT", NOW - timedelta(hours=1), "buy", 0.8, "test")


def judge(
    proposal=BUY, stake=50.0, open_pairs=(), closed=(), exposure=0.0, complete=True, halted=False,
    reach=0.03, condition="up, calm", linked_exposure=0.0,
):  # fmt: skip
    return review(
        proposal, stake, NOW, list(open_pairs), list(closed),
        exposure=exposure, complete=complete, halted=halted,
        reach=reach, condition=condition, linked_exposure=linked_exposure,
    )  # fmt: skip


def loss(profit, hours_ago, pair="ETH/USDT"):
    return ClosedTrade(pair, NOW - timedelta(hours=hours_ago), profit)


def test_a_normal_purchase_is_approved():
    assert judge().approved
    assert judge(closed=[loss(-9.9, 1), loss(-1, 13, "BTC/USDT")]).approved
    assert judge(exposure=50.0, open_pairs=["ETH/USDT"]).approved
    # A second coin that moves with the first gets what is left of 75 USDT, and no more.
    assert judge(stake=25.0, exposure=50.0, open_pairs=["ETH/USDT"], linked_exposure=50.0).approved
    # A day's range of 6% halves the stake, and a wild market halves it again.
    assert judge(stake=25.0, reach=0.06).approved and judge(stake=12.5, reach=0.06, condition="up, wild").approved
    assert judge(reach=0.02).approved  # exactly five times the cost of 0.4%


@pytest.mark.parametrize(
    ("case", "reason"),
    [
        ({"proposal": replace(BUY, action="hold")}, "not a buy proposal"),
        ({"proposal": replace(BUY, pair="XRP/USDT")}, "pair not allowed"),
        ({"proposal": replace(BUY, confidence=0.6)}, "confidence too low"),
        ({"proposal": replace(BUY, confidence=float("nan"))}, "confidence too low"),
        ({"proposal": replace(BUY, confidence=99)}, "confidence too low"),
        ({"proposal": replace(BUY, candle=NOW - timedelta(hours=3))}, "proposal is stale"),
        ({"proposal": replace(BUY, candle=NOW)}, "from the future"),
        ({"open_pairs": ["BTC/USDT"]}, "already holding"),
        ({"open_pairs": ["ETH/USDT", "XRP/USDT"]}, "too many open trades"),
        ({"closed": [loss(-6, 1), loss(-4, 2)]}, "daily loss"),
        ({"closed": [loss(20, 90), loss(-50, 80)]}, "drawdown"),
        ({"closed": [loss(-1, 11, "BTC/USDT")]}, "cooling down"),
        ({"halted": True}, "switched off"),
        ({"halted": None}, "switched off"),
        ({"complete": False}, "gaps"),
        ({"complete": None}, "gaps"),
        ({"exposure": 50.2}, "exposure"),
        ({"exposure": float("nan")}, "exposure"),
        ({"exposure": -1}, "exposure"),
        ({"reach": 0.019}, "too little to cover costs"),
        ({"stake": 25.1, "reach": 0.06}, "stake above what this market allows"),
        ({"stake": 25.1, "condition": "up, wild"}, "stake above what this market allows"),
        ({"stake": 25.1, "condition": "unknown"}, "stake above what this market allows"),
        ({"stake": 25.1, "exposure": 50.0, "open_pairs": ["ETH/USDT"], "linked_exposure": 50.0}, "linked pairs"),
        ({"stake": 10.0, "linked_exposure": float("nan")}, "linked pairs"),
        ({"stake": 10.0, "linked_exposure": -1}, "linked pairs"),
    ],
)
def test_each_rule_refuses(case, reason):
    verdict = judge(**case)
    assert not verdict.approved and len(verdict.reasons) == 1 and reason in verdict.reasons[0]


def test_the_size_of_a_trade_follows_the_market_and_the_linked_pairs():
    limits = Limits()
    assert sized(limits, 0.02, "up, calm") == sized(limits, 0.03, "flat, calm") == 50
    assert sized(limits, 0.06, "up, calm") == 25 and sized(limits, 0.06, "down, wild") == 12.5
    # A market that is not known yet is treated as a wild one, and an unknown range allows nothing.
    assert sized(limits, 0.03, "unknown") == 25
    assert sized(limits, float("nan"), "up, calm") == sized(limits, 0, "up, calm") == 0
    assert room(limits, 0.03, "up, calm", 0) == 50 and room(limits, 0.03, "up, calm", 50) == 25
    assert room(limits, 0.06, "up, wild", 50) == 12.5
    assert room(limits, 0.03, "up, calm", 80) == room(limits, 0.03, "up, calm", float("nan")) == 0
    unknown = judge(reach=float("nan"))
    assert not unknown.approved and len(unknown.reasons) == 2  # no range known: too little to cover costs, and no size
    # The cost the gate reckons with is never below what the backtest charges.
    assert limits.round_trip_cost >= 2 * float(backtest.COST)


@pytest.mark.parametrize("stake", [51.0, float("nan"), 0, -5])
def test_a_stake_over_the_limit_or_no_stake_at_all_is_refused(stake):
    verdict = judge(stake=stake)
    assert not verdict.approved and "stake outside the limit" in verdict.reasons


def test_analyst_waits_for_enough_history():
    assert RuleAnalyst().propose("BTC/USDT", invented_candles(WINDOW - 1)).action == "hold"


def test_analyst_cannot_reach_orders_the_account_or_the_network():
    tree = ast.parse((Path(journal.__file__).parent / "analyst.py").read_text())
    names = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    names |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert names == {"dataclasses", "datetime", "typing", "talib", "pandas"}


def noisy_candles():
    # Smooth prices never pass enough of the analyst's checks, so add repeatable noise.
    frame, random = invented_candles(), np.random.default_rng(7)
    frame["close"] += random.normal(0, 4, len(frame))
    frame["high"] = frame[["open", "close"]].max(axis=1) + 1
    frame["low"] = frame[["open", "close"]].min(axis=1) - 1
    frame["volume"] = random.uniform(5, 15, len(frame))
    return frame


@pytest.fixture
def run_agent(tmp_path, instruments, monkeypatch):  # noqa: F811
    data = tmp_path / "okx"
    data.mkdir()
    for pair in ("BTC/USDT", "ETH/USDT"):
        get_datahandler(data, "feather").ohlcv_store(pair, "1h", noisy_candles(), CandleType.SPOT)
    options = ["--strategy", "AgentStrategy", "--datadir", str(data), "--export", "none", "--cache", "none"]

    def run():
        done = backtest.run(options, instruments)
        db = sqlite3.connect(journal.JOURNAL)
        db.row_factory = sqlite3.Row
        return done.all_bt_content["AgentStrategy"]["results"], db.execute("SELECT * FROM decisions").fetchall()

    return run


def test_every_trade_has_an_approved_decision_with_its_result(run_agent):
    trades, rows = run_agent()
    approved = [r for r in rows if r["approved"]]
    assert len(trades) == len(approved) > 0 and any(not r["approved"] for r in rows)
    assert all(r["confidence"] >= Limits.min_confidence for r in approved)
    expected = {(t.pair, (t.open_date - timedelta(hours=1)).isoformat()): t for t in trades.itertuples()}
    for row in approved:
        trade = expected[row["pair"], row["candle"]]
        assert row["profit_ratio"] == pytest.approx(trade.profit_ratio, abs=1e-6)
        assert row["profit_usdt"] == pytest.approx(trade.profit_abs, abs=1e-4)
        assert row["exit_reason"] == trade.exit_reason and "ema200" in row["evidence"]


@pytest.mark.parametrize("broken", ["risk", "journal"])
def test_no_trade_happens_when_the_gate_or_the_journal_fails(run_agent, monkeypatch, broken):
    assert len(run_agent()[0]) > 0  # the same run does trade while everything works

    def explode(*args, **kwargs):
        raise RuntimeError("broken on purpose")

    if broken == "journal":
        monkeypatch.setattr(journal.Journal, "record", explode)
    else:
        monkeypatch.setattr(ClosedTrade, "__init__", explode)
        monkeypatch.setattr("okx_agent.risk.timedelta", explode)
    assert len(run_agent()[0]) == 0


def test_configuration_cannot_weaken_the_stop_loss(monkeypatch):
    monkeypatch.setenv("FREQTRADE__STOPLOSS", "-0.9")
    config = safety.effective_config()
    config |= {"strategy": "AgentStrategy", "user_data_dir": safety.DEFAULT_CONFIG.parent}
    assert StrategyResolver.load_strategy(config).stoploss == -Limits.stop_loss


def test_repeated_answers_for_one_candle_are_recorded_once(tmp_path):
    # Live trading asks again every few seconds until the hour ends.
    book = journal.Journal("dry_run", "test", tmp_path / "j.sqlite")
    refused, approved = Verdict(False, ("cooling down after a loss",)), Verdict(True, ())
    for verdict in (refused, refused, approved, approved):
        book.record(BUY, verdict)
    book.record(replace(BUY, pair="ETH/USDT"), refused)
    assert book.db.execute("SELECT pair, approved FROM decisions").fetchall() == [
        ("BTC/USDT", 0),
        ("BTC/USDT", 1),
        ("ETH/USDT", 0),
    ]
