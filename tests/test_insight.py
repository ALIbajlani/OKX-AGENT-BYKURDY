"""The six readings of the Insight section: read from the records as they are, and nothing past the line is shown."""

import sqlite3
from datetime import UTC, datetime, timedelta

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from freqtrade.data.history import get_datahandler
from freqtrade.enums import CandleType
from test_backtest import invented_candles

from okx_agent import adviser, basis, dashboard, evaluate, flow, funding, insight, journal
from okx_agent.analyst import Proposal
from okx_agent.risk import Limits, Verdict


PAIR, OTHER = "BTC/USDT", "ETH/USDT"
START = datetime(2026, 3, 1, tzinfo=UTC)


@pytest.fixture
def records(tmp_path, monkeypatch):
    """A journal, an experiments file, kept answers and source files of their own, so no test reads the real ones."""
    monkeypatch.setattr(journal, "JOURNAL", tmp_path / "decisions.sqlite")
    monkeypatch.setattr(journal, "EXPERIMENTS", tmp_path / "experiments.sqlite")
    monkeypatch.setattr(adviser, "ANSWERS", tmp_path / "advice.sqlite")
    monkeypatch.setattr(funding, "FUNDING", tmp_path / "funding")
    monkeypatch.setattr(flow, "FLOW", tmp_path / "flow")
    monkeypatch.setattr(basis, "OKX_DATA", tmp_path)
    monkeypatch.setattr(dashboard, "OKX_DATA", tmp_path)
    monkeypatch.setattr(insight, "_checked", {})
    return tmp_path


def at(hours: float) -> datetime:
    return START + timedelta(hours=hours)


def facts(condition="up, calm", exposure=0.0, held=(), now=None, **more) -> dict:
    return {"condition": condition, "exposure": exposure, "open_pairs": list(held), "now": (now or START).isoformat(), "stake": 20.0} | more


def trade(book, hour, profit, confidence=0.8, pair=PAIR, condition="up, calm"):
    book.record(Proposal(pair, at(hour), "buy", confidence, "a"), Verdict(True, ()), facts(condition, now=at(hour + 1)))
    book.close(pair, "exit_signal", profit / 20, profit, at(hour + 5))


def test_an_analysts_trades_are_summed_as_they_are_written(records):
    book = journal.Journal("backtest 1", "rules-v1")
    for hour, profit, state in ((0, 2.0, "up, calm"), (10, -1.0, "up, calm"), (20, -3.0, "up, wild"), (30, 4.0, "up, wild")):
        trade(book, hour, profit, condition=state)
    (found,) = insight.of("backtest 1", None, Limits(), {})["analysts"]
    assert (found["analyst"], found["trades"], found["won"], found["hidden"]) == ("rules-v1", 4, 2, 0)
    assert found["profit"] == pytest.approx(2.0) and found["expectancy"] == pytest.approx(0.5)
    assert found["profit_factor"] == pytest.approx(6 / 4)
    # The best total was 2 after the first trade, and the worst after it was -2: a drop of 4.
    assert found["drawdown"] == pytest.approx(4.0)
    assert found["by_state"] == [
        {"state": "up, calm", "trades": 2, "won": 1, "profit": pytest.approx(1.0)},
        {"state": "up, wild", "trades": 2, "won": 1, "profit": pytest.approx(1.0)},
    ]
    assert found["confidence"]["stated"] == 0.8 and found["confidence"]["won"] == 0.5


def test_an_analyst_that_never_lost_has_no_profit_factor(records):
    book = journal.Journal("backtest 1", "rules-v1")
    trade(book, 0, 1.0)
    (found,) = insight.of("backtest 1", None, Limits(), {})["analysts"]
    assert found["profit_factor"] is None and found["drawdown"] == 0.0


def test_trades_that_rest_on_kept_aside_prices_are_counted_as_hidden_and_never_summed(records):
    book = journal.Journal("backtest 1", "rules-v1")
    trade(book, 0, 2.0)
    trade(book, 40, 50.0)  # opened before the line and closed after it
    trade(book, 60, -70.0)  # opened after it
    line = pd.Timestamp(at(42))
    found = insight.of("backtest 1", line, Limits(), {})
    (analyst,) = found["analysts"]
    assert (analyst["trades"], analyst["hidden"]) == (1, 2) and analyst["profit"] == pytest.approx(2.0)
    assert analyst["by_state"] == [{"state": "up, calm", "trades": 1, "won": 1, "profit": pytest.approx(2.0)}]
    assert analyst["confidence"]["won"] == 1.0


def test_the_newest_hour_lists_who_was_bought_who_was_refused_and_who_stepped_aside(records):
    book = journal.Journal("backtest 1", "rules-v1")
    book.record(Proposal(PAIR, at(0), "buy", 0.9, "a"), Verdict(True, ()), facts())
    book.record(Proposal("SOL/USDT", at(5), "buy", 0.7, "a"), Verdict(False, ("confidence too low", "too many open trades")), facts())
    book.record(Proposal(PAIR, at(5), "buy", 0.9, "a"), Verdict(True, ()), facts())
    book.outranked(Proposal(OTHER, at(5), "buy", 0.85, "a"), PAIR, "a surer candidate of the same hour")
    found = insight.of("backtest 1", None, Limits(), {})["decision"]
    assert found["time"] == int(at(6).timestamp() * 1000)
    assert [(one["pair"], one["approved"], one["stepped"] is not None) for one in found["candidates"]] == [
        (PAIR, True, False), ("SOL/USDT", False, False), (OTHER, False, True),
    ]  # fmt: skip
    assert found["candidates"][1]["refusals"] == ["confidence too low", "too many open trades"]
    assert found["candidates"][2]["before"] == PAIR
    assert (found["proposed"], found["approved"], found["refused"], found["stepped_aside"]) == (4, 2, 1, 1)


def test_the_risk_reading_is_what_the_gate_was_last_asked_with(records):
    book = journal.Journal("backtest 1", "rules-v1")
    book.record(Proposal(PAIR, at(0), "buy", 0.9, "a"), Verdict(True, ()), facts(now=at(1)))
    asked = facts(exposure=60.0, held=[PAIR], now=at(6), day_loss=2.5, drawdown=7.0, linked_exposure=60.0)
    book.record(Proposal(OTHER, at(5), "buy", 0.9, "a"), Verdict(False, ("linked pairs together over the limit",)), asked)
    found = insight.of("backtest 1", None, Limits(), {})["risk"]
    limits = Limits()
    assert found["at"] == int(at(6).timestamp() * 1000) and found["exposure"] == 60.0
    assert found["room"] == limits.max_exposure - 60.0 and found["seats_free"] == limits.max_open_trades - 1
    assert (found["day_loss"], found["drawdown"], found["linked_exposure"], found["held"]) == (2.5, 7.0, 60.0, [PAIR])
    assert found["refusals"] == [{"reason": "linked pairs together over the limit", "times": 1}]
    assert [one["pair"] for one in found["open"]] == [PAIR]


def test_an_open_trade_past_the_line_is_not_shown(records):
    book = journal.Journal("backtest 1", "rules-v1")
    book.record(Proposal(PAIR, at(50), "buy", 0.9, "a"), Verdict(True, ()), facts(now=at(51)))
    assert insight.of("backtest 1", pd.Timestamp(at(42)), Limits(), {})["risk"]["open"] == []


def test_the_advisers_answers_are_listed_with_the_decision_that_hung_on_them(records):
    book = journal.Journal("backtest 1", "adviser-trend-v1")
    heard = {"heard": True, "objects": True, "answered": at(1).isoformat(), "model": "a-model"}
    book.record(Proposal(PAIR, at(0), "buy", 0.5, "a; adviser objects: the trend is tired"), Verdict(False, ("confidence too low",)), facts(advice=heard))
    book.record(Proposal(OTHER, at(3), "buy", 0.0, "a"), Verdict(False, ("confidence too low",)), facts(advice={"heard": None, "why": "no link"}))
    book.record(Proposal("SOL/USDT", at(4), "buy", 0.9, "a"), Verdict(True, ()), facts())
    found = insight.of("backtest 1", None, Limits(), {})["adviser"]
    assert (found["asked"], found["heard"], found["objected"]) == (2, 1, 1)
    newest, oldest = found["history"]
    assert newest["pair"] == OTHER and newest["heard"] is None and newest["words"] == ""
    assert oldest["objects"] is True and oldest["words"] == "the trend is tired" and not oldest["approved"]
    # The run names no strategy, so nothing sets it beside the baseline: the page is told why and given no number.
    assert found["worth"] is None and "does not name its strategy" in found["why"]


def test_a_run_without_an_adviser_says_so(records):
    book = journal.Journal("backtest 1", "rules-v1")
    trade(book, 0, 1.0)
    found = insight.of("backtest 1", None, Limits(), {})["adviser"]
    assert found["asked"] == 0 and found["history"] == [] and found["worth"] is None and found["kept"] == 0


def test_data_quality_tells_gaps_and_how_old_each_source_is(records):
    now = datetime(2026, 6, 1, tzinfo=UTC)
    newest = pd.Timestamp("2026-05-30", tz="UTC")
    coins = {PAIR: {"hours": 1000, "gaps": 3, "last": int(newest.timestamp() * 1000)}, OTHER: None}
    hours = pd.date_range(end=newest - pd.Timedelta(hours=1), periods=30, freq="1h", tz="UTC")
    spot = pd.DataFrame({"date": hours, "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0, "volume": 1.0})
    for market in (CandleType.SPOT, CandleType.FUTURES):
        pair = PAIR if market is CandleType.SPOT else f"{PAIR}:USDT"
        get_datahandler(records, "feather").ohlcv_store(pair, "1h", spot, market)
    (records / "flow").mkdir()
    pressed = pd.DataFrame({"instrument_name": "BTC-USDT", "date": hours[:10], "trades": 5, "usdt": 100.0, "bought": 60.0})
    pressed.to_feather(records / "flow" / "BTC-USDT-trades-2026-05.feather")
    found = insight.quality(coins, now)
    assert found[PAIR]["flow"]["last"] == int((hours[9] + pd.Timedelta(hours=1)).timestamp() * 1000)
    assert found[PAIR]["candles"] == {"hours": 1000, "gaps": 3, "last": int(newest.timestamp() * 1000), "behind_hours": 48.0}
    assert found[PAIR]["basis"] == {"last": int(newest.timestamp() * 1000), "behind_hours": 48.0}
    # No funding and no order-flow file is there: the source has no newest hour, and is never given an invented one.
    assert found[PAIR]["funding"]["last"] is None and found[OTHER]["flow"] == {"last": None, "behind_hours": None}
    assert found[OTHER]["candles"] is None and found[OTHER]["basis"]["last"] is None


def test_health_checks_the_files_and_counts_what_the_safeguards_wrote(records):
    book = journal.Journal("backtest 1", "rules-v1")
    trade(book, 0, 1.0)
    live = journal.Journal(f"{journal.LIVE} AgentSlowTrend", "rules-v2")
    live.record(Proposal(OTHER, at(2), "buy", 0.4, "a"), Verdict(False, ("confidence too low",)), facts(), decided=at(3))
    journal.incident("risk", "something tried to pass a limit")
    journal.incident("risk", "again")
    journal.incident("safety", "keys were found")
    (records / "experiments.sqlite").write_bytes(b"this is not a database at all, " * 200)
    found = insight.health(datetime.now(UTC))
    files = {one["file"]: one for one in found["files"]}
    assert files["decisions.sqlite"]["ok"] is True and files["decisions.sqlite"]["bytes"] > 0
    assert files["experiments.sqlite"]["exists"] and files["experiments.sqlite"]["ok"] is False
    assert files["advice.sqlite"] == {"file": "advice.sqlite", "exists": False, "ok": None, "bytes": 0, "said": None}
    assert found["last_paper"]["pair"] == OTHER and found["last_paper"]["time"] == int(at(3).timestamp() * 1000)
    assert found["last_decision"]["run"] == f"{journal.LIVE} AgentSlowTrend" and found["last_decision"]["approved"] is False
    assert found["incidents"]["all"] == 3 and found["incidents"]["day"] == 3
    assert found["incidents"]["by_source"][0] == {"source": "risk", "times": 2}


def test_reading_writes_nothing_to_the_journal(records):
    book = journal.Journal("backtest 1", "rules-v1")
    trade(book, 0, 1.0)
    journal.incident("risk", "one")

    def counts():
        with sqlite3.connect(journal.JOURNAL) as db:
            return [db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] for table in ("decisions", "runs", "incidents", "candidates")]

    before = counts()
    insight.of("backtest 1", None, Limits(), {PAIR: None})
    insight.of(None, None, Limits(), {})
    assert counts() == before


def test_nothing_recorded_gives_six_empty_readings(records):
    found = insight.of(None, None, Limits(), {})
    assert found["decision"]["time"] is None and found["analysts"] == [] and found["risk"]["at"] is None
    assert found["adviser"]["asked"] == 0 and found["quality"] == {} and found["health"]["last_decision"] is None


def test_the_page_is_given_the_readings_of_a_known_run_only(records):
    page = TestClient(dashboard.app, base_url="http://127.0.0.1:8090")
    candles = invented_candles()
    get_datahandler(records, "feather").ohlcv_store(PAIR, "1h", candles, CandleType.SPOT)
    book = journal.Journal("backtest 1", "rules-v1")
    opened = candles["date"].iloc[450].to_pydatetime()
    book.period(candles["date"].iloc[400], candles["date"].iloc[-1])
    book.record(Proposal(PAIR, opened, "buy", 0.8, "a"), Verdict(True, ()), facts(now=opened + timedelta(hours=1)))
    book.close(PAIR, "exit_signal", -0.02, -1.0, opened + timedelta(hours=9))
    evaluate.KEPT.write_text('{"from": "%s"}' % (candles["date"].iloc[-1] + timedelta(days=2)).date().isoformat())
    answer = page.get("/api/insight", params={"run": "backtest 1"})
    assert answer.status_code == 200
    found = answer.json()
    assert found["analysts"][0]["trades"] == 1 and found["analysts"][0]["hidden"] == 0
    # The kill switch is told as on the rest of the page: the reason it is on, or an empty text.
    assert found["halted"] == "" and found["paper"]["running"] is False and PAIR in found["quality"]
    assert page.get("/api/insight", params={"run": "no such run"}).status_code == 404
    assert page.get("/api/insight").json()["analysts"] == []
    # With the line before the trade, its result is hidden from this reading as from every other.
    evaluate.KEPT.write_text('{"from": "%s"}' % (opened - timedelta(days=2)).date().isoformat())
    hidden = page.get("/api/insight", params={"run": "backtest 1"}).json()["analysts"][0]
    assert (hidden["trades"], hidden["hidden"], hidden["profit"]) == (0, 1, 0.0)


def test_the_readings_are_refused_to_a_page_from_elsewhere(records):
    elsewhere = TestClient(dashboard.app, base_url="http://example.com")
    assert elsewhere.get("/api/insight").status_code == 400


def test_what_was_asked_past_the_line_is_not_shown(records):
    book = journal.Journal("backtest 1", "rules-v1")
    book.record(Proposal(PAIR, at(0), "buy", 0.9, "a"), Verdict(True, ()), facts(now=at(1), drawdown=1.0))
    late = facts(exposure=40.0, held=[PAIR], now=at(51), drawdown=33.0, day_loss=9.0, advice={"heard": True, "objects": True})
    book.record(Proposal(OTHER, at(50), "buy", 0.9, "a; adviser objects: late"), Verdict(False, ("drawdown limit reached",)), late)
    book.outranked(Proposal("SOL/USDT", at(50), "buy", 0.85, "a"), OTHER, "surer")
    found = insight.of("backtest 1", pd.Timestamp(at(42)), Limits(), {})
    # The hidden hour's losses, holdings, refusal, candidates and answer stay out of every reading.
    assert found["risk"]["at"] == int(at(1).timestamp() * 1000) and found["risk"]["drawdown"] == 1.0
    assert found["risk"]["refusals"] == [] and found["decision"]["time"] == int(at(1).timestamp() * 1000)
    assert (found["decision"]["proposed"], found["decision"]["stepped_aside"]) == (1, 0)
    assert found["adviser"]["asked"] == 0 and found["adviser"]["history"] == []


def test_a_run_that_reaches_the_kept_aside_period_gets_no_worth_for_its_adviser(records):
    book = journal.Journal("backtest 1", "adviser-trend-v1", strategy="AdviserTrend")
    book.period(at(0), at(100))
    book.record(Proposal(PAIR, at(0), "buy", 0.5, "a"), Verdict(False, ("confidence too low",)), facts(advice={"heard": True, "objects": True}))
    trade(book, 40, 5.0)  # held past the line
    found = insight.of("backtest 1", pd.Timestamp(at(42)), Limits(), {})["adviser"]
    assert found["asked"] == 1 and found["worth"] is None and "kept-aside" in found["why"]


def test_figures_a_run_did_not_write_stay_unknown(records):
    book = journal.Journal("backtest 1", "rules-v1")
    book.record(Proposal(PAIR, at(0), "buy", 0.9, "a"), Verdict(True, ()), {"now": at(1).isoformat()})
    found = insight.of("backtest 1", None, Limits(), {})["risk"]
    assert found["at"] is not None
    assert [found[key] for key in ("exposure", "room", "held", "seats_free", "day_loss", "drawdown", "linked_exposure")] == [None] * 7


def test_a_journal_that_cannot_be_read_is_not_shown_as_an_empty_one(records):
    journal.JOURNAL.write_bytes(b"this is not a database at all, " * 200)
    found = insight.of("backtest 1", None, Limits(), {})
    assert found["unread"] and found["health"]["unread"]
    assert found["health"]["incidents"] is None and found["health"]["last_decision"] is None
    assert found["health"]["files"][0]["ok"] is False


def test_a_busy_file_is_not_called_faulty_and_the_verdict_is_not_kept(records, monkeypatch):
    book = journal.Journal("backtest 1", "rules-v1")
    trade(book, 0, 1.0)
    real = sqlite3.connect

    def busy(*args, **kwargs):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(insight.sqlite3, "connect", busy)
    assert insight._sound(journal.JOURNAL)["ok"] is None
    monkeypatch.setattr(insight.sqlite3, "connect", real)
    assert insight._sound(journal.JOURNAL)["ok"] is True


def test_reading_leaves_every_file_as_it_was(records):
    book = journal.Journal("backtest 1", "rules-v1")
    book.period(at(0), at(100))
    trade(book, 0, 1.0)
    del book
    before = {path.name: path.read_bytes() for path in records.iterdir() if path.is_file()}
    page = TestClient(dashboard.app, base_url="http://127.0.0.1:8090")
    assert page.get("/api/insight", params={"run": "backtest 1"}).status_code == 200
    assert {path.name: path.read_bytes() for path in records.iterdir() if path.is_file()} == before
