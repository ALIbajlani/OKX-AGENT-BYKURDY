"""The basis as a second source that is not the candles: what the analyst makes of it. Invented numbers."""

import dataclasses
import sqlite3
import sys
from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
import pytest
from freqtrade.data.history import get_datahandler
from freqtrade.enums import CandleType
from test_backtest import instruments  # noqa: F401
from test_funding import candles, gate
from test_new_generation import invented

from okx_agent import backtest, basis, journal, lookahead, safety
from okx_agent.analyst import WINDOW, Proposal
from okx_agent.risk import Limits


sys.path.append(str(safety.DEFAULT_CONFIG.parent / "strategies"))
from AgentSlowTrend import SlowTrendAnalyst  # noqa: E402
from BasisTrend import BasisTrendAnalyst, decide  # noqa: E402


NOW = datetime(2026, 3, 1, 12, tzinfo=UTC)
CANDLE = NOW - timedelta(hours=1)
BUY = Proposal("BTC/USDT", CANDLE, "buy", 1.0, "price above EMA200; a new week high", {"close": 100.0})
USUAL = [0.0002] * 696  # where the swap usually stands above the coin: a month but for its newest day


def hourly(values, last=pd.Timestamp(CANDLE)):
    """One basis an hour, the newest at `last`."""
    return pd.Series(np.asarray(values, dtype=float), index=pd.date_range(end=last, periods=len(values), freq="h", tz="UTC"))


def test_a_swap_far_above_the_coin_against_a_technical_buy_is_a_conflict_the_gate_refuses():
    found = decide(BUY, hourly([*USUAL, *[0.002] * 24]))
    assert (found.action, found.confidence, found.pair, found.candle) == ("buy", 0.5, "BTC/USDT", CANDLE)
    assert found.reason == "price above EMA200; a new week high; basis is known; basis: the bet on a rise is crowded"
    e = found.evidence
    assert e["close"] == 100.0 and e["basis_pct"] == pytest.approx(0.2) and e["basis_pct"] > e["basis_ceiling_pct"]
    assert e["basis_hours"] == 720.0 and all(type(value) is float for value in e.values())
    refused = gate(found)
    assert not refused.approved and refused.reasons == ("confidence too low",)
    # The technical proposal itself was fine, and stays as it was.
    assert gate(BUY).approved and BUY.confidence == 1.0 and BUY.evidence == {"close": 100.0}


def test_a_swap_below_the_coin_does_not_stand_in_the_way_and_is_named():
    found = decide(BUY, hourly([*USUAL, *[-0.001] * 24]))
    assert (found.action, found.confidence) == ("buy", 1.0) and gate(found).approved
    assert found.reason.endswith("basis is known; the swap is not dearer than usual; basis: the swap is cheaper than the coin")
    assert found.evidence["basis_pct"] == pytest.approx(-0.1)
    # A basis that has stood still all month is no crowd either.
    still = decide(BUY, hourly([0.0002] * 720))
    assert still.confidence == 1.0 and still.reason.endswith("basis is known; the swap is not dearer than usual")
    # Crowded is measured against this month: the same basis after a hotter month is nothing unusual.
    assert decide(BUY, hourly([0.005] * 480 + [0.0002] * 216 + [0.002] * 24)).confidence == 1.0
    # The line is drawn at the hottest fifth of the month's days: a third of them hotter than today is no crowd,
    # an eighth of them is.
    assert decide(BUY, hourly([0.001] * 240 + [0.0002] * 456 + [0.0006] * 24)).confidence == 1.0
    assert decide(BUY, hourly([0.001] * 90 + [0.0002] * 606 + [0.0006] * 24)).confidence == 0.5
    # The basis can only lower the confidence the technical analyst had.
    assert decide(dataclasses.replace(BUY, confidence=0.6), hourly([0.0002] * 720)).confidence == 0.6


def test_a_day_of_basis_is_weighed_not_one_hour():
    # One hot hour in a quiet day is no crowd: that day's mean is still under the ceiling of a month with hot days in it.
    quiet = [0.001] * 240 + [0.0002] * 456
    assert decide(BUY, hourly([*quiet, *[0.0002] * 23, 0.005])).confidence == 1.0
    # Twenty hot hours and four quiet ones are a hot day.
    assert decide(BUY, hourly([*USUAL, *[0.002] * 20, *[0.0002] * 4])).confidence == 0.5
    # Half a month of hours is enough.
    assert decide(BUY, hourly([0.0002] * 360)).confidence == 1.0


@pytest.mark.parametrize(
    "hours",
    [
        hourly([]),  # no swap candles at all
        hourly([0.0002] * 359),  # too little of the month
        hourly([0.0002] * 720, pd.Timestamp(CANDLE) - pd.Timedelta(hours=1)),  # the candle's own hour is missing
        hourly([0.0002] * 720, pd.Timestamp(CANDLE) + pd.Timedelta(days=40)),  # only hours that had not happened yet
        hourly([0.0002] * 720).drop(pd.Timestamp(CANDLE)),  # a hole exactly where the decision is
    ],
)
def test_where_the_basis_is_not_known_nothing_is_bought(hours):
    found = decide(BUY, hours)
    assert (found.action, found.confidence) == ("buy", 0.0) and found.reason.endswith("basis: not known for this hour")
    assert "basis_pct" not in found.evidence and not gate(found).approved


def test_the_basis_is_read_only_up_to_the_candle():
    hours = hourly([*USUAL, *[0.002] * 24])
    found = decide(BUY, hours)
    # Whatever comes later changes nothing, however extreme.
    later = hourly([0.5] * 100, pd.Timestamp(CANDLE) + pd.Timedelta(days=10))
    assert decide(BUY, pd.concat([hours, later])) == found
    # The hour after the candle is not known yet, even when it would turn the day hot.
    calm = hourly([0.0002] * 720)
    late = pd.Series([0.5], index=[pd.Timestamp(CANDLE) + pd.Timedelta(hours=1)])
    assert decide(BUY, pd.concat([calm, late])) == decide(BUY, calm)
    # The candle's own hour counts: its close is known when the decision is made.
    assert decide(BUY, pd.concat([calm.iloc[:-1], pd.Series([0.5], index=[pd.Timestamp(CANDLE)])])).confidence == 0.5
    # A month and no more is what today is compared with.
    old = hourly([0.5] * 200, calm.index[0] - pd.Timedelta(hours=1))
    assert decide(BUY, pd.concat([old, calm])) == decide(BUY, calm)


def test_the_basis_never_proposes_a_purchase_and_never_stops_a_sale(monkeypatch):
    rising = candles(1000 + np.arange(500) * 0.5)
    hot = hourly([*USUAL, *[0.002] * 24], rising["date"].iloc[-1])
    asked = []
    monkeypatch.setattr(basis, "load", lambda pair: asked.append(pair) or hot)
    analyst, technical = BasisTrendAnalyst(), SlowTrendAnalyst()
    assert analyst.name == "basis-trend-v1"
    # The technical analyst buys here; with a dear swap the same hour is proposed at half the confidence.
    assert technical.propose("BTC/USDT", rising).confidence == 1.0
    found = analyst.propose("BTC/USDT", rising)
    assert (found.action, found.confidence) == ("buy", 0.5) and "high168" in found.evidence and "basis_pct" in found.evidence
    assert [part.name for part in dataclasses.fields(found)] == ["pair", "candle", "action", "confidence", "reason", "evidence"]
    # Waiting and leaving are passed on untouched, and the basis is not even looked at.
    fallen = candles(np.append(rising["close"], rising["close"].iloc[-48] - 1))
    paused = candles(np.append(rising["close"], rising["close"].iloc[-1] - 2))
    short = rising.iloc[: WINDOW - 1]
    for frame in (fallen, paused, short):
        assert analyst.propose("ETH/USDT", frame) == technical.propose("ETH/USDT", frame)
    assert analyst.propose("ETH/USDT", fallen).action == "sell" and asked == ["BTC/USDT"]
    # The basis of a pair is read once.
    analyst.propose("BTC/USDT", rising)
    assert asked == ["BTC/USDT"]


@pytest.fixture
def data(tmp_path, monkeypatch):
    folder = tmp_path / "okx"
    folder.mkdir()
    prices = invented()
    # The swap follows the coin from a little above: mostly near, with a dear week every so often.
    hour = np.arange(len(prices))
    above = 0.0002 + np.where((hour // 168) % 3 == 2, 0.001, 0.0) + np.random.default_rng(5).normal(0, 0.00005, len(prices))
    swap = prices.assign(**{column: prices[column] * (1 + above) for column in ("open", "high", "low", "close")})
    handler = get_datahandler(folder, "feather")
    for pair in Limits.pairs:
        handler.ohlcv_store(pair, "1h", prices, CandleType.SPOT)
        handler.ohlcv_store(f"{pair}:USDT", "1h", swap, CandleType.FUTURES)
    monkeypatch.setattr(basis, "OKX_DATA", folder)
    return folder


def test_its_trades_pass_the_risk_gate_and_the_journal_says_what_the_basis_did(data, instruments):  # noqa: F811
    options = ["--strategy", "BasisTrend", "--datadir", str(data), "--export", "none", "--cache", "none"]
    trades = backtest.run(options, instruments).all_bt_content["BasisTrend"]["results"]
    db = sqlite3.connect(journal.JOURNAL)
    db.row_factory = sqlite3.Row
    rows = db.execute("SELECT * FROM decisions").fetchall()
    db.close()
    approved = [row for row in rows if row["approved"]]
    assert len(trades) == len(approved) > 0 and {row["analyst"] for row in rows} == {"basis-trend-v1"}
    assert set(trades["enter_tag"]) == {"basis-trend-v1"} and trades["stake_amount"].max() <= Limits.max_stake + 1e-9
    assert all(row["confidence"] == 1.0 and "the swap is not dearer than usual" in row["reason"] for row in approved)
    # What the basis took away is in the journal too, with its reason and its numbers.
    refused = [row for row in rows if row["reason"].endswith("basis: the bet on a rise is crowded")]
    assert refused and all(row["confidence"] == 0.5 and "confidence too low" in row["risk_reasons"] for row in refused)
    assert all('"basis_pct"' in row["evidence"] and '"high168"' in row["evidence"] for row in rows)


def test_it_does_not_look_ahead(data, instruments):  # noqa: F811
    found = lookahead.check("BasisTrend", days=45, trades=4, data=data, instruments=instruments)
    assert found["enough"] and not found["looks_ahead"], found
    assert found["changed"] == {"entries": 0, "exits": 0, "columns": []}
