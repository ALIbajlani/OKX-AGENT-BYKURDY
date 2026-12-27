"""Funding rates as a source that is not the candles: reading the files, and what the analyst makes of them. Invented numbers."""

import dataclasses
import sqlite3
import sys
import zipfile
from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
import pytest
from freqtrade.data.history import get_datahandler
from freqtrade.enums import CandleType
from test_backtest import instruments  # noqa: F401
from test_new_generation import invented

from okx_agent import backtest, funding, journal, lookahead, safety
from okx_agent.analyst import WINDOW, Proposal
from okx_agent.risk import Limits, review


sys.path.append(str(safety.DEFAULT_CONFIG.parent / "strategies"))
from AgentSlowTrend import SlowTrendAnalyst  # noqa: E402
from FundingTrend import FundingTrendAnalyst, decide  # noqa: E402


NOW = datetime(2026, 3, 1, 12, tzinfo=UTC)
CANDLE = NOW - timedelta(hours=1)
EIGHT = pd.Timedelta(hours=8)
START = 1_782_864_000_000  # 2026-07-01 00:00 UTC, in milliseconds


def write(raw, name, rows):
    raw.mkdir(exist_ok=True)
    # The way OKX writes them: every swap in one file, and Windows line ends.
    (raw / name).write_bytes(("instrument_name,funding_rate,funding_time\r\n" + "".join(f"{row}\r\n" for row in rows)).encode())


def test_the_files_are_boiled_down_once_and_each_pair_gets_its_own_swap(tmp_path):
    raw, kept = tmp_path / "raw", tmp_path / "funding"
    hour = 3_600_000
    write(raw, "allswap-fundingrates-2026-07-01.csv", [
        f"BTC-USDT-SWAP,0.0001,{START}", f"BTC-USDT-SWAP,0.0002,{START + 8 * hour}", f"ETH-USDT-SWAP,-0.0003,{START}",
        f"BTC-USD-SWAP,0.0009,{START}", f"BTC-USDT-SWAP,broken,{START + 16 * hour}", f"BTC-USDT-SWAP,5,{START + 16 * hour}",
    ])  # fmt: skip
    write(raw, "BTC-USDT-candlesticks-2026-07.csv", [])
    assert funding.build(raw, kept) == 1 and funding.build(raw, kept) == 0
    found = funding.load("BTC/USDT", kept)
    assert found.index.tolist() == [pd.Timestamp("2026-07-01 00:00", tz="UTC"), pd.Timestamp("2026-07-01 08:00", tz="UTC")]
    assert found.tolist() == [0.0001, 0.0002] and funding.load("ETH/USDT", kept).tolist() == [-0.0003]
    assert funding.load("SOL/USDT", kept).empty and funding.load("BTC/USDT", tmp_path / "nothing").empty
    # A new file is read with the old ones, zipped or not, and where two files name one settlement, the later file stands.
    write(tmp_path, "allswap-fundingrates-2026-07-02.csv", [f"BTC-USDT-SWAP,0.0004,{START + 8 * hour}", f"BTC-USDT-SWAP,0.0005,{START + 24 * hour}"])
    with zipfile.ZipFile(raw / "allswap-fundingrates-2026-07-02.zip", "w") as archive:
        archive.write(tmp_path / "allswap-fundingrates-2026-07-02.csv", "allswap-fundingrates-2026-07-02.csv")
    # The new file is noticed although it is no younger than what was kept, as a file taken out of an archive is not.
    assert (raw / "allswap-fundingrates-2026-07-02.zip").stat().st_size and funding.build(raw, kept) == 2
    assert funding.build(raw, kept) == 0
    again = funding.load("BTC/USDT", kept)
    assert again.tolist() == [0.0001, 0.0004, 0.0005]
    # What they cover, and a fingerprint that follows every rate.
    first = pd.Timestamp("2026-07-01", tz="UTC")
    assert funding.covered(again, first, first + pd.Timedelta(days=3)) == 0.5
    assert funding.covered(funding.load("SOL/USDT", kept), first, first) == 0.0
    assert funding.fingerprint({"BTC/USDT": again}) != funding.fingerprint({"BTC/USDT": found})
    assert funding.fingerprint({"BTC/USDT": again}) == funding.fingerprint({"BTC/USDT": again.copy()})
    assert funding.swap("ETH/USDT") == "ETH-USDT-SWAP"


def settled(rates, last=pd.Timestamp(CANDLE)):
    """Settlements every eight hours, the newest at `last`."""
    return pd.Series(np.asarray(rates, dtype=float), index=pd.date_range(end=last, periods=len(rates), freq=EIGHT, tz="UTC"))


BUY = Proposal("BTC/USDT", CANDLE, "buy", 1.0, "price above EMA200; a new week high", {"close": 100.0})
RESTING = [0.0001] * 87  # the level funding rests at when nobody is in a hurry


def gate(proposal):
    return review(
        proposal, 25.0, NOW, [], [], exposure=0.0, complete=True, halted=False,
        reach=0.03, condition="up, calm", linked_exposure=0.0,
    )  # fmt: skip


def test_strongly_positive_funding_against_a_technical_buy_is_a_conflict_the_gate_refuses():
    found = decide(BUY, settled([*RESTING, 0.0006, 0.0007, 0.0008]))
    assert (found.action, found.confidence, found.pair, found.candle) == ("buy", 0.5, "BTC/USDT", CANDLE)
    assert found.reason == "price above EMA200; a new week high; funding is known; funding: the bet on a rise is crowded"
    e = found.evidence
    assert e["close"] == 100.0 and e["funding_pct"] == pytest.approx(0.07) and e["funding_pct"] > e["funding_ceiling_pct"]
    assert e["funding_settlements"] == 90.0 and all(type(value) is float for value in e.values())
    refused = gate(found)
    assert not refused.approved and refused.reasons == ("confidence too low",)
    # The technical proposal itself was fine, and stays as it was.
    assert gate(BUY).approved and BUY.confidence == 1.0 and BUY.evidence == {"close": 100.0}


def test_strongly_negative_funding_does_not_stand_in_the_way_and_is_named():
    found = decide(BUY, settled([*RESTING, -0.0004, -0.0005, -0.0006]))
    assert (found.action, found.confidence) == ("buy", 1.0) and gate(found).approved
    assert found.reason.endswith("funding is known; the bet on a rise is not crowded; funding: those betting on a fall are paying")
    assert found.evidence["funding_pct"] == pytest.approx(-0.05)
    # Funding that has sat at its resting level all month is no crowd either.
    resting = decide(BUY, settled([0.0001] * 90))
    assert resting.confidence == 1.0 and resting.reason.endswith("funding is known; the bet on a rise is not crowded")
    # Crowded is measured against this month: the same rate after a hotter month is nothing unusual.
    assert decide(BUY, settled([0.001] * 60 + [0.0001] * 27 + [0.0006, 0.0007, 0.0008])).confidence == 1.0
    # The line is drawn at the hottest fifth of the month's days: a third of them hotter than today is no crowd,
    # an eighth of them is.
    assert decide(BUY, settled([0.0005] * 30 + [0.0001] * 57 + [0.0003] * 3)).confidence == 1.0
    assert decide(BUY, settled([0.0005] * 12 + [0.0001] * 75 + [0.0003] * 3)).confidence == 0.5
    # Funding can only lower the confidence the technical analyst had.
    assert decide(dataclasses.replace(BUY, confidence=0.6), settled([0.0001] * 90)).confidence == 0.6


def test_a_day_of_funding_is_weighed_not_one_settlement():
    # Two hot settlements and a quiet one are still a hot day.
    assert decide(BUY, settled([*RESTING, 0.0008, 0.0008, 0.0001])).confidence == 0.5
    # One month of sixty settlements is enough, and a newest one eight hours old is still fresh.
    assert decide(BUY, settled([0.0001] * 60)).confidence == 1.0
    assert decide(BUY, settled([0.0001] * 90, pd.Timestamp(CANDLE) - pd.Timedelta(hours=8))).confidence == 1.0


@pytest.mark.parametrize(
    "rates",
    [
        settled([]),  # no funding files at all
        settled([0.0001] * 59),  # too little of the month
        settled([0.0001] * 90, pd.Timestamp(CANDLE) - pd.Timedelta(hours=9)),  # the newest one is too old
        settled([0.0001] * 90, pd.Timestamp(CANDLE) + pd.Timedelta(days=40)),  # only settlements that had not happened yet
    ],
)
def test_where_funding_is_not_known_nothing_is_bought(rates):
    found = decide(BUY, rates)
    assert (found.action, found.confidence) == ("buy", 0.0) and found.reason.endswith("funding: not known for this hour")
    assert "funding_pct" not in found.evidence and not gate(found).approved


def test_funding_is_read_only_up_to_the_candle():
    rates = settled([*RESTING, 0.0006, 0.0007, 0.0008])
    found = decide(BUY, rates)
    # Whatever is settled later changes nothing, however extreme.
    later = settled([0.05] * 30, pd.Timestamp(CANDLE) + pd.Timedelta(days=10))
    assert decide(BUY, pd.concat([rates, later])) == found
    # A settlement at the hour the candle opened counts. The same one an hour later is not known yet.
    calm = settled([0.0001] * 90)
    spike = pd.Series([0.01], index=[pd.Timestamp(CANDLE)])
    assert decide(BUY, pd.concat([calm.iloc[:-1], spike])).confidence == 0.5
    late = pd.Series([0.01], index=[pd.Timestamp(CANDLE) + pd.Timedelta(hours=1)])
    assert decide(BUY, pd.concat([calm, late])).confidence == 1.0
    # A month and no more is what today is compared with.
    old = settled([0.01] * 30, calm.index[0] - EIGHT)
    assert decide(BUY, pd.concat([old, calm])) == decide(BUY, calm)


def candles(close):
    close = np.asarray(close, dtype=float)
    opened = np.concatenate([[close[0]], close[:-1]])
    dates = pd.date_range("2026-01-01", periods=len(close), freq="h", tz="UTC")
    return pd.DataFrame({"date": dates, "open": opened, "high": close + 1, "low": close - 1, "close": close, "volume": 10.0})


def test_funding_never_proposes_a_purchase_and_never_stops_a_sale(monkeypatch):
    rising = candles(1000 + np.arange(500) * 0.5)
    hot = settled([*RESTING, 0.0006, 0.0007, 0.0008], rising["date"].iloc[-1])
    asked = []
    monkeypatch.setattr(funding, "load", lambda pair: asked.append(pair) or hot)
    analyst, technical = FundingTrendAnalyst(), SlowTrendAnalyst()
    assert analyst.name == "funding-trend-v1"
    # The technical analyst buys here; with crowded funding the same hour is proposed at half the confidence.
    assert technical.propose("BTC/USDT", rising).confidence == 1.0
    found = analyst.propose("BTC/USDT", rising)
    assert (found.action, found.confidence) == ("buy", 0.5) and "high168" in found.evidence and "funding_pct" in found.evidence
    assert [part.name for part in dataclasses.fields(found)] == ["pair", "candle", "action", "confidence", "reason", "evidence"]
    # Waiting and leaving are passed on untouched, and funding is not even looked at.
    fallen = candles(np.append(rising["close"], rising["close"].iloc[-48] - 1))
    paused = candles(np.append(rising["close"], rising["close"].iloc[-1] - 2))
    short = rising.iloc[: WINDOW - 1]
    for frame in (fallen, paused, short):
        assert analyst.propose("ETH/USDT", frame) == technical.propose("ETH/USDT", frame)
    assert analyst.propose("ETH/USDT", fallen).action == "sell" and asked == ["BTC/USDT"]
    # The rates of a pair are read once.
    analyst.propose("BTC/USDT", rising)
    assert asked == ["BTC/USDT"]


@pytest.fixture
def data(tmp_path, monkeypatch):
    folder, kept = tmp_path / "okx", tmp_path / "funding"
    folder.mkdir()
    kept.mkdir()
    prices = invented()
    for pair in ("BTC/USDT", "ETH/USDT"):
        get_datahandler(folder, "feather").ohlcv_store(pair, "1h", prices, CandleType.SPOT)
    # Funding from a month before the prices begin: mostly resting, with a hot week every so often.
    dates = pd.date_range(prices["date"].iloc[0] - pd.Timedelta(days=31), prices["date"].iloc[-1], freq=EIGHT)
    rate = 0.0001 + np.where((np.arange(len(dates)) // 21) % 3 == 2, 0.0005, 0.0) + np.random.default_rng(5).normal(0, 0.00002, len(dates))
    rows = pd.concat([pd.DataFrame({"instrument_name": funding.swap(pair), "date": dates, "rate": rate}) for pair in ("BTC/USDT", "ETH/USDT")])
    rows.reset_index(drop=True).to_feather(kept / funding.KEPT)
    monkeypatch.setattr(funding, "FUNDING", kept)
    return folder


def test_its_trades_pass_the_risk_gate_and_the_journal_says_what_funding_did(data, instruments):  # noqa: F811
    options = ["--strategy", "FundingTrend", "--datadir", str(data), "--export", "none", "--cache", "none"]
    trades = backtest.run(options, instruments).all_bt_content["FundingTrend"]["results"]
    db = sqlite3.connect(journal.JOURNAL)
    db.row_factory = sqlite3.Row
    rows = db.execute("SELECT * FROM decisions").fetchall()
    db.close()
    approved = [row for row in rows if row["approved"]]
    assert len(trades) == len(approved) > 0 and {row["analyst"] for row in rows} == {"funding-trend-v1"}
    assert set(trades["enter_tag"]) == {"funding-trend-v1"} and trades["stake_amount"].max() <= Limits.max_stake + 1e-9
    assert all(row["confidence"] == 1.0 and "the bet on a rise is not crowded" in row["reason"] for row in approved)
    # What funding took away is in the journal too, with its reason and its numbers.
    refused = [row for row in rows if row["reason"].endswith("funding: the bet on a rise is crowded")]
    assert refused and all(row["confidence"] == 0.5 and "confidence too low" in row["risk_reasons"] for row in refused)
    assert all('"funding_pct"' in row["evidence"] and '"high168"' in row["evidence"] for row in rows)


def test_it_does_not_look_ahead(data, instruments):  # noqa: F811
    found = lookahead.check("FundingTrend", days=45, trades=4, data=data, instruments=instruments)
    assert found["enough"] and not found["looks_ahead"], found
    assert found["changed"] == {"entries": 0, "exits": 0, "columns": []}
