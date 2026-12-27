"""A proposal to buy that the engine never put to the gate still gets its line in the journal.

While every seat is taken, Freqtrade drops a signal to buy without asking the strategy. The gate
looks back once the hour is over, asks the risk layer as things stood, and records its refusal.
"""

import sqlite3
from datetime import timedelta
from types import SimpleNamespace

import pandas as pd
from freqtrade.persistence import Trade
from test_risk import BUY, NOW, incidents, strategy

from okx_agent import journal
from okx_agent.analyst import Proposal


HOUR = timedelta(hours=1)
ETH = SimpleNamespace(pair="ETH/USDT", stake_amount=30.0)
SHIB = SimpleNamespace(pair="SHIB/USDT", stake_amount=30.0)


def lines():
    db = sqlite3.connect(journal.JOURNAL)
    found = db.execute("SELECT pair, candle, approved, risk_reasons FROM decisions ORDER BY id").fetchall()
    db.close()
    return found


def agent_with(proposal, monkeypatch, holding):
    agent = strategy()
    agent.proposals["rules-v1"][proposal.pair, proposal.candle] = proposal
    agent.complete[proposal.pair, proposal.candle] = True
    agent.market[proposal.pair] = pd.DataFrame({"condition": "up, calm", "reach": 0.03}, index=[pd.Timestamp(proposal.candle)])
    monkeypatch.setattr(Trade, "get_trades_proxy", lambda is_open: list(holding) if is_open else [])
    return agent


def test_a_purchase_that_found_no_seat_is_recorded_as_refused_once_the_hour_is_over(monkeypatch):
    holding = [ETH, SHIB]
    agent = agent_with(BUY, monkeypatch, holding)
    agent.bot_loop_start(NOW)
    # The hour is not over: a seat may still come free, and then the engine would ask.
    agent.bot_loop_start(NOW + timedelta(minutes=30))
    assert lines() == []
    agent.bot_loop_start(NOW + HOUR)
    (pair, candle, approved, reasons), = lines()
    assert (pair, candle, approved) == ("BTC/USDT", BUY.candle.isoformat(), 0) and "too many open trades" in reasons.split("; ")
    # Looking again in the same hour, or in a later one, adds nothing.
    agent.bot_loop_start(NOW + HOUR + timedelta(seconds=5))
    agent.bot_loop_start(NOW + 2 * HOUR)
    assert len(lines()) == 1 and incidents() == []


def test_the_words_are_the_risk_layers_own_and_name_every_limit_in_the_way(monkeypatch):
    # Two full trades: no seat, no money left under the limit on all trades, and none beside coins that move together.
    holding = [SimpleNamespace(pair="ETH/USDT", stake_amount=50.0), SimpleNamespace(pair="SHIB/USDT", stake_amount=50.0)]
    agent = agent_with(BUY, monkeypatch, holding)
    agent.bot_loop_start(NOW)
    agent.bot_loop_start(NOW + HOUR)
    reasons = lines()[0][3].split("; ")
    assert {"too many open trades", "total exposure over the limit", "linked pairs together over the limit"} <= set(reasons)


def test_nothing_is_added_for_what_the_gate_was_asked_or_what_was_never_a_purchase(monkeypatch):
    holding = [ETH, SHIB]
    # The engine did ask, and the gate answered: that line is the record.
    agent = agent_with(BUY, monkeypatch, holding)
    agent.bot_loop_start(NOW)
    assert not agent.confirm_trade_entry(BUY.pair, "limit", 0.0002, 50_000, "GTC", NOW, "rules-v1", "long")
    agent.bot_loop_start(NOW + HOUR)
    assert len(lines()) == 1
    # The coin was already held when the hour began: the engine does not buy what it holds.
    mine = SimpleNamespace(pair="BTC/USDT", stake_amount=30.0)
    agent = agent_with(BUY, monkeypatch, [mine, ETH])
    agent.bot_loop_start(NOW)
    agent.bot_loop_start(NOW + HOUR)
    assert len(lines()) == 1
    # The analyst did not propose to buy.
    for action in ("hold", "sell"):
        agent = agent_with(Proposal(BUY.pair, BUY.candle, action, 0.9, "test"), monkeypatch, holding)
        agent.bot_loop_start(NOW)
        agent.bot_loop_start(NOW + HOUR)
        assert len(lines()) == 1
    # An older proposal is not this hour's.
    agent = agent_with(Proposal(BUY.pair, BUY.candle - HOUR, "buy", 0.9, "test"), monkeypatch, holding)
    agent.bot_loop_start(NOW)
    agent.bot_loop_start(NOW + HOUR)
    assert len(lines()) == 1 and incidents() == []


def test_a_purchase_that_no_limit_explains_is_reported_and_never_written_as_approved(monkeypatch):
    # A seat was free and the gate would have said yes, but the engine never asked.
    agent = agent_with(BUY, monkeypatch, [ETH])
    agent.bot_loop_start(NOW)
    agent.bot_loop_start(NOW + HOUR)
    assert lines() == []
    (source, what), = incidents()
    assert source == "journal" and "BTC/USDT" in what and "never put to the gate" in what


def test_a_failure_while_looking_back_does_not_reach_the_engine(monkeypatch):
    agent = agent_with(BUY, monkeypatch, [ETH, SHIB])
    agent.bot_loop_start(NOW)
    agent.complete.clear()  # whether the candles behind the proposal had a gap is no longer known
    agent.bot_loop_start(NOW + HOUR)
    # No line can be written without the risk layer's answer, so the hole is reported instead.
    assert lines() == []
    (source, what), = incidents()
    assert source == "journal" and "could not be asked" in what and "BTC/USDT" in what


def test_a_coin_that_was_held_when_the_hour_began_and_sold_in_it_is_not_a_missed_purchase(monkeypatch):
    # The stop loss took it out during the hour while its analyst still said buy. The engine does not
    # buy back in the hour it sells, so nothing was left out, and nothing is reported.
    holding = [SimpleNamespace(pair="BTC/USDT", stake_amount=30.0)]
    agent = agent_with(BUY, monkeypatch, holding)
    agent.bot_loop_start(NOW)
    holding.clear()
    agent.bot_loop_start(NOW + HOUR)
    assert lines() == [] and incidents() == []
    # In the next hour it is no longer held, and a new proposal with no seat is recorded as usual.
    later = Proposal(BUY.pair, BUY.candle + HOUR, "buy", 0.9, "test")
    agent.proposals["rules-v1"][later.pair, later.candle], agent.complete[later.pair, later.candle] = later, True
    agent.market[BUY.pair].loc[pd.Timestamp(later.candle)] = ["up, calm", 0.03]
    holding.extend([ETH, SHIB])
    agent.bot_loop_start(NOW + 2 * HOUR)
    assert [(pair, candle, approved) for pair, candle, approved, _ in lines()] == [("BTC/USDT", later.candle.isoformat(), 0)]


def test_the_risk_layer_is_asked_about_the_hour_of_the_purchase_not_the_moment_of_looking_back(monkeypatch):
    # Live, the look back happens some seconds or hours later. The proposal was fresh in its own hour,
    # so being late to write it down must not turn it into a stale one.
    for late in (timedelta(seconds=5), 7 * HOUR):
        agent = agent_with(BUY, monkeypatch, [ETH, SHIB])
        agent.bot_loop_start(NOW)
        agent.bot_loop_start(NOW + HOUR + late)
        assert lines()[-1][3] == "too many open trades"
    assert len(lines()) == 2 and incidents() == []  # one line for each of the two runs
