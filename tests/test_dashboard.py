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
    # The kept-aside period begins after these candles: where nobody can say where the line is, every result is hidden.
    from okx_agent import evaluate

    evaluate.KEPT.write_text('{"from": "%s"}' % (candles["date"].iloc[-1] + timedelta(days=2)).date().isoformat())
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
    # Six keys do something, and the question to OKX. Everything else only reads.
    acting = {
        route.path for route in dashboard.app.routes if not set(getattr(route, "methods", None) or {"GET"}) <= {"GET", "HEAD"}
    }
    assert acting == {"/api/test", "/api/paper", "/api/okx", "/api/update", "/api/versus", "/api/estimate"}
    for path in sorted(acting):
        # A page of another website, a form, and a request that is no JSON are all turned away before anything runs.
        assert page.post(path, json={}, headers={"origin": "http://evil.example"}).status_code == 403
        assert page.post(path, json={}, headers={"sec-fetch-site": "cross-site"}).status_code == 403
        assert page.post(path, data={"strategy": "*"}).status_code == 403
        assert page.get(path).status_code in (404, 405, 422)  # reading a comparison needs the name of a strategy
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
        "INSERT INTO decisions VALUES (1,'dry_run','a','2026-01-01','BTC/USDT','buy',1,'r','{}',1,'','x',0,0,NULL,NULL,NULL,NULL,NULL)"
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


# ---------- the line of the kept-aside period on the page ----------


def after_the_line(candles, tmp_path, run="backtest 2"):
    """A run with one purchase closed before the line, one closed after it, and one made after it."""
    from okx_agent import evaluate

    line = candles["date"].iloc[500].floor("D")
    evaluate.KEPT.write_text('{"from": "%s"}' % line.date().isoformat())
    book = journal.Journal(run, "rules-v1")
    book.period(candles["date"].iloc[300], candles["date"].iloc[-1])
    places = {"before": (300, 9), "across": (int((candles["date"] < line).sum()) - 3, 9), "after": (int((candles["date"] < line).sum()) + 5, 9)}
    for name, (place, held) in places.items():
        opened = candles["date"].iloc[place].to_pydatetime()
        book.record(Proposal(PAIR, opened, "buy", 0.8, name, {"close": 1.0}), Verdict(True, ()))
        book.close(PAIR, "exit_signal", 0.05, 2.5, opened + timedelta(hours=held))
    return line, run


def test_what_a_backtest_earned_after_the_line_never_reaches_the_page(filled, tmp_path):
    page, candles = filled
    line, run = after_the_line(candles, tmp_path)
    answer = page.get("/api/state", params={"run": run}).json()
    shown = {decision["passed"][0]: decision for decision in answer["decisions"]}
    assert answer["line"] == int(line.timestamp() * 1000)
    assert shown["before"]["profit"] == 2.5 and shown["before"]["hidden"] is False and shown["before"]["closed"]
    for name in ("across", "after"):
        assert shown[name]["hidden"] is True and shown[name]["approved"] is True
        assert [shown[name][key] for key in ("exit", "ratio", "profit", "closed")] == [None] * 4
    assert "2.5" not in str([shown["across"], shown["after"]])


def test_paper_trading_after_the_line_is_shown_because_it_happened_in_real_time(filled, tmp_path):
    page, candles = filled
    after_the_line(candles, tmp_path, run=f"{journal.LIVE} AgentSlowTrend")
    answer = page.get("/api/state", params={"kind": "dry_run"}).json()
    assert answer["line"] is None and [decision["profit"] for decision in answer["decisions"]] == [2.5] * 3
    assert not any(decision["hidden"] for decision in answer["decisions"])


def test_a_line_that_cannot_be_read_hides_every_result_of_a_backtest(filled, tmp_path):
    from okx_agent import evaluate

    page, _ = filled
    evaluate.KEPT.write_text("{}")
    answer = page.get("/api/state").json()
    assert answer["decisions"] and all(decision["hidden"] and decision["profit"] is None for decision in answer["decisions"])


def test_a_decision_carries_its_trade_number_and_says_when_it_was_never_bought(page, tmp_path):
    candles = invented_candles()
    get_datahandler(tmp_path, "feather").ohlcv_store(PAIR, "1h", candles, CandleType.SPOT)
    book = journal.Journal(f"{journal.LIVE} AgentSlowTrend", "rules-v1")
    first, second = (candles["date"].iloc[place].to_pydatetime() for place in (450, 460))
    book.record(Proposal(PAIR, first, "buy", 0.8, "a"), Verdict(True, ()))
    assert book.opened(PAIR, first, 7)
    book.record(Proposal(PAIR, second, "buy", 0.8, "b"), Verdict(True, ()))
    assert book.unfilled(PAIR, second) == 1
    found = page.get("/api/state", params={"kind": "dry_run"}).json()["decisions"]
    assert [(decision["trade"], decision["state"]) for decision in found] == [(7, None), (None, "unfilled")]


def test_where_no_journal_is_the_page_shows_the_digest_that_travelled(page, tmp_path):
    from okx_agent import digest

    assert page.get("/api/state").json()["digest"] is None and page.get("/api/state").json()["journal"] is False
    digest.where().write_text('{"made": "2026-12-28T00:00:00+00:00", "strategies": {}, "paper": [], "incidents": []}', encoding="utf-8")
    assert page.get("/api/state").json()["digest"]["made"].startswith("2026-12-28")
    journal.Journal("backtest 1", "rules-v1")
    assert page.get("/api/state").json()["digest"] is None and page.get("/api/state").json()["journal"] is True


def test_the_first_page_tells_paper_trading_where_it_ran_and_else_the_newest_test(filled, tmp_path):
    page, candles = filled
    first = page.get("/api/state").json()["first_page"]
    assert first["run"] == "backtest 1" and first["live"] is False
    assert first["counts"] == {"proposals": 4, "bought": 3, "refused": 1, "unfilled": 0, "closed": 3, "open": 0, "hidden": 0, "profit": -3.0}
    assert first["refusals"] == [["x", 1], ["y", 1]] and len(first["hours"]) == 48 and first["latest"][0]["approved"] is False
    assert first["hours"][-1] == {"time": first["latest"][0]["time"], "bought": 1, "refused": 1, "unfilled": 0}
    # Paper trading comes before any test, and nothing it earned is hidden.
    after_the_line(candles, tmp_path, run=f"{journal.LIVE} AgentSlowTrend")
    first = page.get("/api/state").json()["first_page"]
    assert first["run"] == f"{journal.LIVE} AgentSlowTrend" and first["live"] is True
    assert first["counts"]["profit"] == 7.5 and first["counts"]["hidden"] == 0 and sum(hour["bought"] for hour in first["hours"]) == 0


def test_the_first_page_keeps_what_a_test_earned_after_the_line_to_itself(filled, tmp_path):
    page, candles = filled
    after_the_line(candles, tmp_path, run="backtest 9")
    journal.Journal("backtest 9", "rules-v1").period(candles["date"].iloc[300], candles["date"].iloc[-1])
    first = page.get("/api/state").json()["first_page"]
    assert first["run"] == "backtest 9"
    assert first["counts"]["hidden"] == 2 and first["counts"]["profit"] == 2.5 and first["counts"]["closed"] == 1
    assert "2.5" not in str([one for one in first["latest"] if one["hidden"]])


def test_an_empty_project_has_no_first_page_run(page):
    assert page.get("/api/state").json()["first_page"] is None


def test_where_nobody_can_say_where_the_line_is_every_backtest_result_is_hidden(filled):
    from okx_agent import evaluate

    page, _ = filled
    evaluate.KEPT.unlink()  # no written line, and one coin's candles alone give none
    found = page.get("/api/state").json()
    assert found["decisions"] and all(d["hidden"] and d["profit"] is None for d in found["decisions"] if d["approved"])
