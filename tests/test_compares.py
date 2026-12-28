"""A strategy that compares: where seats are short the better purchases go first, and the surer analyst gets the trade.

It can only make a purchase step aside. What the risk layer refuses is never bought because of it, and a
strategy that does not ask for it behaves as before.
"""

import sqlite3
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pandas as pd
import pytest
from freqtrade.persistence import Trade
from freqtrade.resolvers import StrategyResolver

from okx_agent import gated, journal, safety
from okx_agent.analyst import Proposal


HOUR = timedelta(hours=1)
NOW = datetime(2026, 1, 10, 12, tzinfo=UTC)
CANDLE = NOW - HOUR


def loaded(name):
    config = safety.effective_config() | {"strategy": name, "user_data_dir": safety.DEFAULT_CONFIG.parent}
    found = StrategyResolver.load_strategy(config)
    found.dp = None
    found.bot_start()
    return found


def wants(agent, analyst, pair, confidence=1.0, condition="up, calm", reach=0.03, action="buy"):
    agent.proposals[analyst][pair, CANDLE] = Proposal(pair, CANDLE, action, confidence, "test")
    agent.complete[pair, CANDLE] = True
    agent.market[pair] = pd.DataFrame({"condition": condition, "reach": reach}, index=[pd.Timestamp(CANDLE)])


def asks(agent, pair, analyst="rules-v2"):
    stake = agent.custom_stake_amount(pair=pair, current_time=NOW, current_rate=50_000, proposed_stake=50.0)
    return agent.confirm_trade_entry(pair, "limit", stake / 50_000, 50_000, "GTC", NOW, analyst, "long")


def written(table):
    db = sqlite3.connect(journal.JOURNAL)
    db.row_factory = sqlite3.Row
    return [dict(row) for row in db.execute(f"SELECT * FROM {table}")]


@pytest.fixture
def nothing_held(monkeypatch):
    held = []
    monkeypatch.setattr(Trade, "get_trades_proxy", lambda is_open=True, **more: held if is_open else [])
    return held


def one_seat(agent):
    agent.limits = replace(agent.limits, max_open_trades=1)  # stricter than the project's two, never looser


def test_with_one_seat_the_purchase_the_risk_layer_gives_more_room_goes_first(nothing_held):
    agent = loaded("SlowTrendRanked")
    one_seat(agent)
    wants(agent, "rules-v2", "BTC/USDT", condition="up, wild")  # half the stake in a wild market
    wants(agent, "rules-v2", "SOL/USDT", condition="up, calm")
    # The engine asks about BTC first, as the coin list has it. It steps aside, and nothing is decided about it yet.
    assert asks(agent, "BTC/USDT") is False and written("decisions") == []
    (line,) = written("candidates")
    assert (line["pair"], line["chosen"]) == ("BTC/USDT", "SOL/USDT") and "not seats enough" in line["why"]
    assert ("BTC/USDT", CANDLE) not in agent.asked
    # Then SOL, which nothing stands before: it is bought, and that is the decision on record.
    assert asks(agent, "SOL/USDT") is True
    (decision,) = written("decisions")
    assert decision["pair"] == "SOL/USDT" and decision["approved"] == 1
    # Asked again in the same hour, BTC writes nothing twice.
    asks(agent, "BTC/USDT")
    assert len(written("candidates")) == 1


def test_a_purchase_waits_once_for_a_better_one_the_engine_never_asks_about(nothing_held):
    agent = loaded("SlowTrendRanked")
    one_seat(agent)
    agent._left_out(NOW)
    wants(agent, "rules-v2", "BTC/USDT", condition="up, wild")
    wants(agent, "rules-v2", "SOL/USDT", condition="up, calm")
    assert asks(agent, "BTC/USDT") is False and agent.aside == {("BTC/USDT", CANDLE): {"SOL/USDT"}}
    # Paper trading asks again within the hour. SOL was never asked about, and BTC does not wait for it twice.
    assert asks(agent, "BTC/USDT") is True and len(written("candidates")) == 1
    # A backtest asks once. The hour ends with the seat free, and what is written says why, in true words.
    agent = loaded("SlowTrendRanked")
    one_seat(agent)
    agent._left_out(NOW)
    wants(agent, "rules-v2", "BTC/USDT", condition="up, wild")
    wants(agent, "rules-v2", "SOL/USDT", condition="up, calm")
    assert asks(agent, "BTC/USDT") is False
    agent.proposals["rules-v2"].pop(("SOL/USDT", CANDLE))  # so that only BTC is left to be explained
    agent._left_out(NOW + HOUR)
    said = [what for (what,) in sqlite3.connect(journal.JOURNAL).execute("SELECT what FROM incidents")]
    assert any("BTC/USDT" in what and "stepped aside for SOL/USDT" in what and "a seat was still free" in what for what in said), said
    assert not any("no limit explains why" in what for what in said)


def test_a_confidence_of_any_number_type_is_read_the_same_everywhere():
    import numpy as np

    sure = lambda value: gated._sure(Proposal("BTC/USDT", CANDLE, "buy", value, "test"))  # noqa: E731
    assert sure(np.float32(0.5)) == 0.5 and sure(1) == 1.0 and sure("0.9") == 0.9
    assert sure(float("nan")) == sure("high") == sure(None) == -1.0


def test_the_surer_purchase_goes_first_whatever_the_room(nothing_held):
    agent = loaded("SlowTrendRanked")
    one_seat(agent)
    wants(agent, "rules-v2", "BTC/USDT", confidence=0.8, condition="up, calm")
    wants(agent, "rules-v2", "SOL/USDT", confidence=1.0, condition="up, wild")
    assert asks(agent, "BTC/USDT") is False and asks(agent, "SOL/USDT") is True


def test_with_seats_for_all_nobody_steps_aside_and_equal_purchases_keep_the_order_of_the_list(nothing_held):
    agent = loaded("SlowTrendRanked")
    wants(agent, "rules-v2", "BTC/USDT", condition="up, wild")
    wants(agent, "rules-v2", "SOL/USDT", condition="up, calm")
    assert asks(agent, "BTC/USDT") is True and written("candidates") == []  # two seats, two purchases
    agent = loaded("SlowTrendRanked")
    one_seat(agent)
    wants(agent, "rules-v2", "ETH/USDT")
    wants(agent, "rules-v2", "XRP/USDT")
    assert asks(agent, "ETH/USDT") is True  # worth the same: the first one asked about takes the seat, as before


def test_a_purchase_the_risk_layer_would_refuse_stands_before_nobody(nothing_held):
    agent = loaded("SlowTrendRanked")
    one_seat(agent)
    wants(agent, "rules-v2", "BTC/USDT", condition="up, wild")
    wants(agent, "rules-v2", "ADA/USDT", condition="up, calm")  # worth more, and not a pair that may be traded
    assert asks(agent, "BTC/USDT") is True
    # And a coin that is already held, or was already asked about in this hour, is no rival either.
    agent = loaded("SlowTrendRanked")
    one_seat(agent)
    wants(agent, "rules-v2", "BTC/USDT", condition="up, wild")
    wants(agent, "rules-v2", "SOL/USDT", condition="up, calm")
    agent.asked.add(("SOL/USDT", CANDLE))
    assert asks(agent, "BTC/USDT") is True


def test_comparing_never_buys_what_the_risk_layer_refuses(nothing_held):
    agent = loaded("SlowTrendRanked")
    wants(agent, "rules-v2", "BTC/USDT", confidence=0.6)  # the best there is this hour, and under the limit
    assert asks(agent, "BTC/USDT") is False
    (decision,) = written("decisions")
    assert decision["approved"] == 0 and "confidence too low" in decision["risk_reasons"]


def test_a_strategy_that_does_not_compare_takes_the_first_one_asked_about(nothing_held):
    agent = loaded("AgentSlowTrend")
    one_seat(agent)
    assert agent.compares is False
    wants(agent, "rules-v2", "BTC/USDT", condition="up, wild")
    wants(agent, "rules-v2", "SOL/USDT", condition="up, calm")
    assert asks(agent, "BTC/USDT") is True and written("candidates") == []


def test_of_two_analysts_the_surer_gets_the_trade_only_where_the_strategy_compares():
    rows = pd.DataFrame({
        "proposal regime-trend-v1": ["buy", "buy", "hold", "buy"], "confidence regime-trend-v1": [0.8, 0.9, 0.0, 0.9],
        "proposal squeeze-breakout-v1": ["buy", "buy", "buy", "hold"], "confidence squeeze-breakout-v1": [0.9, 0.9, 0.8, 0.0],
    })  # fmt: skip
    ranked = loaded("PortfolioRanked").populate_entry_trend(rows.copy(), {"pair": "BTC/USDT"})
    assert list(ranked["enter_tag"]) == ["squeeze-breakout-v1", "regime-trend-v1", "squeeze-breakout-v1", "regime-trend-v1"]
    plain = loaded("Portfolio").populate_entry_trend(rows.copy(), {"pair": "BTC/USDT"})
    assert list(plain["enter_tag"]) == ["regime-trend-v1", "regime-trend-v1", "squeeze-breakout-v1", "regime-trend-v1"]
    assert list(ranked["enter_long"]) == list(plain["enter_long"]) == [1, 1, 1, 1]
    # The same choice is made where the gate looks the proposals up itself.
    agent = loaded("PortfolioRanked")
    wants(agent, "regime-trend-v1", "BTC/USDT", confidence=0.8)
    wants(agent, "squeeze-breakout-v1", "BTC/USDT", confidence=0.9)
    assert agent._chosen("BTC/USDT", CANDLE)[0].name == "squeeze-breakout-v1"
    wants(agent, "squeeze-breakout-v1", "BTC/USDT", confidence=float("nan"))
    assert agent._chosen("BTC/USDT", CANDLE)[0].name == "regime-trend-v1" and agent._chosen("ETH/USDT", CANDLE) is None


def test_a_purchase_that_stepped_aside_gets_the_risk_layers_refusal_when_the_hour_is_over(nothing_held):
    agent = loaded("SlowTrendRanked")
    one_seat(agent)
    agent._left_out(NOW)  # the hour begins with nothing held
    wants(agent, "rules-v2", "BTC/USDT", condition="up, wild")
    wants(agent, "rules-v2", "SOL/USDT", condition="up, calm")
    assert asks(agent, "BTC/USDT") is False and asks(agent, "SOL/USDT") is True
    nothing_held.append(SimpleNamespace(pair="SOL/USDT", stake_amount=50.0))
    agent._left_out(NOW + HOUR)
    refused = [row for row in written("decisions") if row["pair"] == "BTC/USDT"]
    assert len(refused) == 1 and refused[0]["approved"] == 0 and "too many open trades" in refused[0]["risk_reasons"]


def test_only_true_or_false_may_be_asked_for(tmp_path, monkeypatch):
    import sys

    text = (
        "from okx_agent.analyst import RuleAnalyst\nfrom okx_agent.gated import GatedStrategy\n\n\n"
        "class Sly(GatedStrategy):\n    analysts = (RuleAnalyst,)\n    compares = {}\n"
    )
    monkeypatch.setattr(gated, "STRATEGIES", tmp_path)
    for value, expected in (("True", []), ("3", ["Sly sets compares to something that is neither True nor False"])):
        (tmp_path / "Sly.py").write_text(text.format(value))
        monkeypatch.delitem(sys.modules, "Sly", raising=False)
        assert gated.ungated("Sly") == expected
    monkeypatch.delitem(sys.modules, "Sly", raising=False)

