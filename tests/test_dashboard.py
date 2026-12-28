import socket
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from freqtrade.data.history import get_datahandler
from freqtrade.enums import CandleType
from test_backtest import invented_candles

from okx_agent import dashboard, journal, memory, risk
from okx_agent.analyst import Proposal
from okx_agent.risk import Limits, Verdict


PAIR = "BTC/USDT"


@pytest.fixture
def page(tmp_path, monkeypatch):
    monkeypatch.setattr(journal, "JOURNAL", tmp_path / "decisions.sqlite")
    monkeypatch.setattr(dashboard, "OKX_DATA", tmp_path)
    return TestClient(dashboard.app, base_url="http://127.0.0.1:8090")


@pytest.fixture
def filled(page, tmp_path):
    candles = invented_candles()
    get_datahandler(tmp_path, "feather").ohlcv_store(PAIR, "1h", candles, CandleType.SPOT)
    book = journal.Journal("backtest 1", "rules-v1")
    book.period(candles["date"].iloc[400], candles["date"].iloc[-1])
    for place in (450, 520, 600):
        opened = candles["date"].iloc[place].to_pydatetime()
        book.record(Proposal(PAIR, opened, "buy", 0.8, "a; b", {"close": 1.0}), Verdict(True, ()))
        book.close(PAIR, "exit_signal", -0.02, -1.0, opened + timedelta(hours=9))
    book.record(Proposal(PAIR, opened, "buy", 0.6, "a"), Verdict(False, ("x", "y")))
    return page, candles


def test_an_empty_project_still_answers(page):
    answer = page.get("/api/state").json()
    assert answer["decisions"] == [] and answer["available"] == {"backtest": False, "dry_run": False}


def test_state_shows_decisions_results_and_prices(filled):
    page, candles = filled
    answer = page.get("/api/state").json()
    first, *_, refused = answer["decisions"]
    assert first["approved"] and first["profit"] == -1.0
    assert first["closed"] - first["time"] == 8 * 3_600_000
    assert first["passed"] == ["a", "b"] and first["analyst"] == "rules-v1"
    assert not refused["approved"] and refused["refusals"] == ["x", "y"]
    prices = answer["prices"][PAIR]
    assert prices["hours"] == len(candles) - 400
    assert prices["time"][0] == answer["start"]
    assert prices["close"][0] == candles["open"].iloc[400]
    assert prices["close"][-1] == candles["close"].iloc[-1]
    assert answer["start"] == int(candles["date"].iloc[400].timestamp() * 1000)


def test_replay_uses_only_what_was_known(filled, tmp_path):
    page, candles = filled
    ids = [d["id"] for d in page.get("/api/state").json()["decisions"]]
    assert page.get("/api/replay", params={"id": ids[0]}).json()["detail"] == "too_early"
    before = page.get("/api/replay", params={"id": ids[2], "hours": 72}).json()
    # Entry 520 needs candles to 592 and entry 600 decides at 600, so both older ones are known.
    assert before["history"]["count"] == 2 and before["actual"]["count"] == 1

    candles.loc[601:, ["open", "high", "low", "close"]] *= 3
    get_datahandler(tmp_path, "feather").ohlcv_store(PAIR, "1h", candles, CandleType.SPOT)
    dashboard._read_candles.cache_clear()
    after = page.get("/api/replay", params={"id": ids[2], "hours": 72}).json()
    assert after["simulated"] == before["simulated"] and after["history"] == before["history"]
    assert after["actual"] != before["actual"]


@pytest.mark.parametrize("bad", [{"id": 999}, {"id": 1, "target": 0.5}, {"id": 1, "hours": 10**9}])
def test_replay_refuses_unknown_questions(filled, bad):
    assert filled[0].get("/api/replay", params=bad).status_code in (404, 422)


def test_the_page_answers_this_computer_only_and_acts_for_its_own_page_only(filled):
    page, _ = filled
    assert dashboard.HOST == "127.0.0.1"
    assert page.get("/api/state", headers={"host": "evil.example"}).status_code == 400
    # Three keys do something, and the question to OKX. Everything else only reads.
    acting = {
        route.path for route in dashboard.app.routes if not set(getattr(route, "methods", None) or {"GET"}) <= {"GET", "HEAD"}
    }
    assert acting == {"/api/test", "/api/paper", "/api/okx"}
    for path in sorted(acting):
        # A page of another website, a form, and a request that is no JSON are all turned away before anything runs.
        assert page.post(path, json={}, headers={"origin": "http://evil.example"}).status_code == 403
        assert page.post(path, json={}, headers={"sec-fetch-site": "cross-site"}).status_code == 403
        assert page.post(path, data={"strategy": "*"}).status_code == 403
        assert page.get(path).status_code in (404, 405)
    for path in ("/../user_data/ui.local.json", "/%2e%2e/user_data/config.json"):
        assert page.get(path).status_code == 404


def test_state_shows_the_switch_incidents_experiments_and_local_limits(filled):
    page, _ = filled
    quiet = page.get("/api/state").json()
    assert quiet["halted"] == "" and quiet["incidents"] == {"count": 0, "recent": []}
    assert quiet["experiments"] == [] and quiet["limits"]["max_exposure"] == 100
    assert quiet["limits"]["least_reach"] == pytest.approx(0.02) and quiet["limits"]["max_linked_exposure"] == 75
    # Only BTC has candles here, so there is no picture of the whole market to show.
    assert quiet["market"] is None

    risk.stop("a test")
    for number in range(4):
        journal.incident("safety", f"refusal {number}")
    part = {"first": "2026-01-01", "last": "2026-02-01", "profit": 1.0, "trades": 40}
    memory.judge(memory.record("S", "v1", "d1", "an idea", part, part, "may_look")["id"], part, "candidate")
    memory.record("S", "v2", "d1", "another idea", part, part, "may_look")
    risk.LOCAL.write_text('{"max_stake": 20}')
    busy = page.get("/api/state").json()
    assert "a test" in busy["halted"] and busy["incidents"]["count"] == 4
    assert [x["what"] for x in busy["incidents"]["recent"]] == ["refusal 3", "refusal 2", "refusal 1"]
    assert busy["experiments"][0]["test"]["trades"] == 40 and busy["limits"]["max_stake"] == 20
    # The second idea is still closed. Opening it would be the second look at that period.
    assert busy["experiments"][1]["test"] == {"first": "2026-01-01", "last": "2026-02-01"}
    assert busy["look"] == {"number": 2, "chance": memory.chance(2)} and quiet["look"] is None

    risk.LOCAL.write_text('{"max_stake": 5000}')
    refused = page.get("/api/state").json()
    assert refused["limits"]["max_stake"] == 50 and "max_stake" in refused["unsafe"][0]


def test_an_unreachable_okx_is_reported(page, monkeypatch):
    def refuse(*args, **kwargs):
        raise OSError

    monkeypatch.setattr(dashboard.urllib.request, "urlopen", refuse)
    assert page.post("/api/okx", json={}).json() == {"reachable": False}


def test_the_page_knows_whether_frequi_runs(page, monkeypatch):
    with socket.create_server(("127.0.0.1", 0)) as listening:
        monkeypatch.setattr(dashboard, "FREQUI_PORT", listening.getsockname()[1])
        assert page.get("/api/live").json()["frequi"] is True
    assert page.get("/api/live").json()["frequi"] is False


def test_an_older_journal_gains_the_new_column_and_keeps_its_rows(tmp_path):
    path = tmp_path / "old.sqlite"
    old = journal.connect(path)
    old.execute("ALTER TABLE decisions DROP COLUMN closed")
    old.execute(
        "INSERT INTO decisions VALUES (1,'dry_run','a','2026-01-01','BTC/USDT','buy',1,'r','{}',1,'','x',0,0)"
    )
    old.close()
    db = journal.connect(path)
    assert db.execute("SELECT run, closed FROM decisions").fetchall() == [("dry_run", None)]


def test_a_live_run_keeps_its_first_start(tmp_path):
    path = tmp_path / "j.sqlite"
    start = datetime(2026, 1, 1, tzinfo=UTC)
    journal.Journal("dry_run", "a", path).period(start)
    journal.Journal("dry_run", "a", path).period(start + timedelta(days=9))
    assert journal.connect(path).execute("SELECT first, last FROM runs").fetchall() == [
        (start.isoformat(), None)
    ]


def test_state_carries_the_market_at_the_newest_candle_and_how_old_that_is(page, tmp_path):
    candles = invented_candles()
    for pair in Limits.pairs:
        get_datahandler(tmp_path, "feather").ohlcv_store(pair, "1h", candles, CandleType.SPOT)
    market = page.get("/api/state").json()["market"]
    newest = candles["date"].iloc[-1]
    assert market["taken"] == (newest + timedelta(hours=1)).isoformat() and market["behind_hours"] > 24
    assert set(market["pairs"]) == set(Limits.pairs) and market["usable"]
    btc = market["pairs"]["BTC/USDT"]
    assert btc["age_hours"] == 0 and btc["price"] == pytest.approx(candles["close"].iloc[-1], rel=1e-9) and btc["flow"] is None
