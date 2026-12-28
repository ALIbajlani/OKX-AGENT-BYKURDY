"""What the keys of the dashboard do: measuring on the studied period, paper trading, and fetching candles."""

import io
import subprocess
import sys
import time
import urllib.error
import zipfile

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from test_import_okx import HEADER, minute, write

from okx_agent import compare, dashboard, fetch_okx, gated, journal, memory, paper, safety
from okx_agent.import_okx import import_folder
from okx_agent.market_data import LocalOkxCandles


# ---------- the comparison ----------


def test_a_week_belongs_to_the_hour_a_trade_opened_in_and_an_empty_week_is_zero():
    first = pd.Timestamp("2026-01-01", tz="UTC")
    trades = pd.DataFrame(
        {
            "open_date": [first, first + pd.Timedelta(days=6, hours=23), first + pd.Timedelta(days=15)],
            "profit_abs": [1.0, 2.0, -4.0],
        }
    )
    assert compare.weekly(trades, first, first + pd.Timedelta(days=27, hours=23)) == [3.0, 0.0, -4.0, 0.0]
    assert compare.weekly(trades.iloc[:0], first, first + pd.Timedelta(days=13, hours=23)) == [0.0, 0.0]


def test_a_lead_counts_only_when_its_whole_range_is_beyond_zero():
    base = [1.0, -1.0] * 30
    ahead = compare.lead([week + 0.5 for week in base], base, 0.05)
    assert ahead["lead"] == 30.0 and ahead["low"] == ahead["high"] == 30.0  # ahead in every single week
    level = compare.lead(base, base, 0.05)
    assert (level["lead"], level["low"], level["high"]) == (0.0, 0.0, 0.0)
    noisy = compare.lead([week * 3 for week in base], base, 0.05)
    assert noisy["low"] < 0 < noisy["high"]
    # The less room luck gets, the wider the range.
    assert compare.lead([week * 3 for week in base], base, 0.001)["low"] < noisy["low"]


def trial(weeks, trades=40, data="d", version="v"):
    return {
        "strategy": "", "when": "2026-12-01T00:00:00+00:00", "version": version, "data": data, "pairs": ["BTC/USDT"],
        "train": {"trades": trades, "profit": round(sum(weeks), 2), "drawdown": 1.0}, "weeks": weeks, "seconds": 1,
    }  # fmt: skip


def test_the_table_ranks_by_the_lead_luck_does_not_explain_and_says_why_it_cannot_measure(monkeypatch):
    names = [compare.BASELINE, "Ahead", "Behind", "Level", "Few", "Other", "Never"]
    monkeypatch.setattr(compare, "names", lambda: names)
    monkeypatch.setattr(gated, "ungated", lambda name: [])
    monkeypatch.setattr(compare, "current", lambda name: "v")
    base = [1.0, -1.0] * 30
    compare._save(
        {
            compare.BASELINE: trial(base),
            "Ahead": trial([week + 0.5 for week in base]),
            "Behind": trial([week - 0.5 for week in base]),
            "Level": trial([week * 2 for week in base], version="older"),
            "Few": trial([week + 0.5 for week in base], trades=29),
            "Other": trial([week + 9 for week in base], data="other prices"),
        }
    )
    found = compare.table("d")
    rows = {row["strategy"]: row for row in found["rows"]}
    assert [row["strategy"] for row in found["rows"]][:2] == [compare.BASELINE, "Ahead"] and found["rows"][-1]["strategy"] == "Never"
    assert found["compared"] == 4 and found["room"] == pytest.approx(memory.ALLOWED / 4)
    assert rows[compare.BASELINE]["against"] is None and rows[compare.BASELINE]["baseline"]
    assert {name: rows[name]["against"]["verdict"] for name in names[1:6]} == {
        "Ahead": "beats", "Behind": "worse", "Level": "no_clear_difference", "Few": "too_few", "Other": "other_prices",
    }  # fmt: skip
    assert "low" not in rows["Other"]["against"] and rows["Never"]["trial"] is None
    assert rows["Level"]["stale"] == ["code"] and rows["Other"]["stale"] == ["prices"] and rows["Ahead"]["stale"] == []
    assert "AHEAD of the baseline beyond luck" in compare.report(found) and "not measured yet" in compare.report(found)
    # Without the baseline nothing is compared, and a file that cannot be read counts as no trials.
    compare._save({"Ahead": trial(base)})
    assert {row["strategy"]: row["against"] for row in compare.table()["rows"] if row["trial"]} == {"Ahead": {"verdict": "no_baseline"}}
    compare.TRIALS.write_text("{broken", encoding="utf-8")
    assert compare.load() == {} and all(row["trial"] is None for row in compare.table()["rows"])


# ---------- paper trading ----------


@pytest.fixture
def logs(tmp_path, monkeypatch):
    monkeypatch.setattr(paper, "LOGS", tmp_path / "logs")
    return tmp_path / "logs"


def incidents():
    journal.connect(journal.JOURNAL).close()
    db = journal.connect(journal.JOURNAL)
    rows = [tuple(row) for row in db.execute("SELECT source, what FROM incidents ORDER BY id")]
    db.close()
    return rows


def a_program(code):
    """Starts a small real program in place of Freqtrade, with the output and the flags paper trading gives it."""
    return lambda command, **how: subprocess.Popen([sys.executable, "-c", code], **how)


def test_paper_trading_is_always_started_as_a_dry_run_with_files_of_its_own():
    command = paper.command("AgentSlowTrend")
    assert "--dry-run" in command and command[command.index("--strategy") + 1] == "AgentSlowTrend"
    assert command[command.index("--db-url") + 1].endswith("user_data/paper-AgentSlowTrend.sqlite")
    assert command[command.index("--config") + 1] == str(safety.DEFAULT_CONFIG) and "ui.local.json" not in " ".join(command)
    assert paper.database("A") != paper.database("B") and paper.log("A") != paper.log("B")
    # The script of the same name for the command line names its files the same way.
    script = (paper.ROOT / "scripts" / "start.ps1").read_text(encoding="utf-8")
    assert "user_data/paper-$Strategy.sqlite" in script and "freqtrade-$Strategy.log" in script and "--dry-run" in script


def test_a_start_is_refused_with_its_reason_and_the_refusal_is_written_down(logs, plain):
    def never(*_, **__):
        raise AssertionError("nothing may be started")

    with pytest.raises(paper.Refused, match="OKX is not reachable"):
        paper.start("AgentSlowTrend", check_okx=lambda: False, launch=never)
    with pytest.raises(paper.Refused, match="no strategy called"):
        paper.start("../config", check_okx=lambda: True, launch=never)
    with plain() as outside, pytest.raises(paper.Refused, match="GatedStrategy"):
        paper.start(outside, check_okx=lambda: True, launch=never)
    found = incidents()
    assert [source for source, _ in found] == ["paper trading"] * 3
    assert "AgentSlowTrend was not started: OKX is not reachable" in found[0][1]
    assert paper.status() == {"running": False, "strategy": None, "since": None, "ended": None, "why": None, "log": []}


def test_it_runs_one_at_a_time_and_stops_with_the_key(logs):
    running = paper.start("AgentSlowTrend", check_okx=lambda: True, launch=a_program("import time; print('started', flush=True); time.sleep(60)"))
    try:
        assert running["running"] and running["strategy"] == "AgentSlowTrend" and running["ended"] is None
        with pytest.raises(paper.Refused, match="AgentSlowTrend is already paper trading"):
            paper.start("AgentCommittee", check_okx=lambda: True, launch=a_program("pass"))
        for _ in range(50):
            if paper.status()["log"]:
                break
            time.sleep(0.1)
        assert paper.status()["log"] == ["started"]
    finally:
        paper.stop()
    stopped = paper.status()
    assert not stopped["running"] and stopped["why"] == "stopped by hand" and stopped["strategy"] == "AgentSlowTrend"
    assert paper.stop() == stopped  # stopping what is not running changes nothing


def test_a_run_that_ends_by_itself_is_reported_with_the_last_word_of_its_log(logs):
    paper.start("AgentSlowTrend", check_okx=lambda: True, launch=a_program("print('fine so far'); print('ERROR - the exchange did not answer')"))
    for _ in range(100):
        found = paper.status()
        if not found["running"]:
            break
        time.sleep(0.1)
    assert not found["running"] and found["why"] == "it ended by itself: ERROR - the exchange did not answer"
    assert incidents()[-1] == ("paper trading", "AgentSlowTrend ended by itself. Last word of its log: ERROR - the exchange did not answer")
    # Said once: asking again adds nothing.
    assert paper.status()["why"] == found["why"] and len(incidents()) == 1


# ---------- the keys of the page ----------


@pytest.fixture
def page(tmp_path, monkeypatch, logs):
    monkeypatch.setattr(dashboard, "OKX_DATA", tmp_path / "okx")
    monkeypatch.setattr(dashboard, "measuring", dashboard.Measuring())
    return TestClient(dashboard.app, base_url="http://127.0.0.1:8090")


class Measured:
    """A measurement that says what the real one says, without measuring."""

    def __init__(self, lines, code=0):
        self.stdout, self.code = iter(lines), code

    def wait(self):
        return self.code


def ended(page):
    for _ in range(100):
        job = page.get("/api/live").json()["job"]
        if job["ended"] is not None:
            return job
        time.sleep(0.05)
    raise AssertionError("the measurement never ended")


def test_the_test_key_measures_on_the_studied_period_only_and_shows_its_progress(page, monkeypatch):
    started = []

    def launch(command, **how):
        started.append(command)
        return Measured(["STAGE AgentSlowTrend candles\n", "STAGE AgentSlowTrend simulate\n", "DONE AgentSlowTrend: 180 trades, +36.50 USDT in 29 s\n"])

    monkeypatch.setattr(dashboard, "launch", launch)
    assert page.get("/api/live").json()["job"] is None
    assert page.post("/api/test", json={"strategy": "NoSuchStrategy"}).status_code == 404
    assert page.post("/api/test", json={"strategy": "--judge"}).status_code == 404 and not started
    first = page.post("/api/test", json={"strategy": "AgentSlowTrend"}).json()
    assert first["strategies"] == ["AgentSlowTrend"] and first["started"]
    job = ended(page)
    assert job["ok"] and job["stage"] == "simulate" and job["done"] == [{"strategy": "AgentSlowTrend", "ok": True, "text": "180 trades, +36.50 USDT in 29 s"}]
    # What is started is the comparison, which reads the studied period only. Nothing of it can judge.
    assert started[0][1:3] == ["-m", "okx_agent.compare"] and started[0][3:] == ["--strategy", "AgentSlowTrend"]
    assert "judge" not in " ".join(started[0]) and "evaluate" not in " ".join(started[0])
    # All of them at once, each named: never a word the page sent.
    page.post("/api/test", json={"strategy": "*"})
    ended(page)
    assert started[1][3:] == [part for name in compare.names() for part in ("--strategy", name)]


def test_one_measurement_at_a_time_and_a_failed_one_says_so(page, monkeypatch):
    class Slow(Measured):
        def wait(self):
            time.sleep(0.3)
            return self.code

    monkeypatch.setattr(dashboard, "launch", lambda command, **how: Slow(["FAILED AgentSlowTrend: the candles cover too little time\n"], 1))
    assert page.post("/api/test", json={"strategy": "AgentSlowTrend"}).status_code == 200
    assert page.post("/api/test", json={"strategy": "AgentSlowTrend"}).status_code == 409
    job = ended(page)
    assert job["ok"] is False and job["done"][0] == {"strategy": "AgentSlowTrend", "ok": False, "text": "the candles cover too little time"}

    def broken(command, **how):
        raise OSError("no such program")

    monkeypatch.setattr(dashboard, "launch", broken)
    assert page.post("/api/test", json={"strategy": "AgentSlowTrend"}).json()["ok"] is False


def test_the_paper_keys_answer_with_the_state_or_the_written_reason(page, monkeypatch):
    monkeypatch.setattr(paper, "reachable", lambda: False)
    refused = page.post("/api/paper", json={"action": "start", "strategy": "AgentSlowTrend"}).json()
    assert refused["running"] is False and refused["refused"].startswith("OKX is not reachable")
    assert page.post("/api/paper", json={"action": "start", "strategy": "NoSuchStrategy"}).status_code == 404
    assert page.post("/api/paper", json={"action": "sell everything", "strategy": "AgentSlowTrend"}).status_code == 422
    assert page.post("/api/paper", json={"action": "stop"}).json() == paper.status() | {"refused": None}
    state = page.get("/api/state").json()
    assert state["paper"]["running"] is False and state["incidents"]["count"] == 1
    assert state["incidents"]["recent"][0]["source"] == "paper trading"


def test_the_state_names_the_strategies_the_coins_and_what_was_last_updated(page):
    state = page.get("/api/state").json()
    assert [row["strategy"] for row in state["strategies"]["rows"]][0] == compare.BASELINE
    assert all(row["trial"] is None for row in state["strategies"]["rows"])
    assert set(state["ground"]["coins"]) == set(state["limits"]["pairs"]) and state["ground"]["periods"] is None
    assert "candles are missing" in state["ground"]["why"] and state["runs"] == [] and state["job"] is None
    assert set(state["updated"]) == {"decisions", "experiments", "trials", "pushed"} and state["kept"] == {"experiments": 0, "backups": 0}
    assert page.get("/api/state", params={"run": "no such run"}).status_code == 404


# ---------- the candles ----------


def archive(names=("SOL-USDT-candlesticks-2024-01.csv",), text=HEADER + minute(0)):
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w") as file:
        for name in names:
            file.writestr(name, text)
    return packed.getvalue()


class Answer:
    def __init__(self, content):
        self.content = content

    def __enter__(self):
        return io.BytesIO(self.content)

    def __exit__(self, *_):
        return False


def test_a_month_is_fetched_once_checked_and_never_put_over_a_file_that_is_there(tmp_path, monkeypatch):
    asked = []

    def read(address, timeout):
        asked.append(address)
        return Answer(archive())

    assert fetch_okx.fetch("SOL-USDT", "2024", "01", tmp_path, read) == "fetched"
    assert asked == ["https://static.okx.com/cdn/okex/traderecords/candlesticks/monthly/202401/SOL-USDT-candlesticks-2024-01.zip"]
    kept = (tmp_path / "SOL-USDT-candlesticks-2024-01.zip").read_bytes()
    assert fetch_okx.fetch("SOL-USDT", "2024", "01", tmp_path, read) == "kept" and len(asked) == 1
    # A month the owner already has as a plain file is left alone as well.
    (tmp_path / "BTC-USDT-candlesticks-2024-02.csv").write_text("theirs")
    assert fetch_okx.fetch("BTC-USDT", "2024", "02", tmp_path, read) == "kept" and len(asked) == 1
    assert (tmp_path / "SOL-USDT-candlesticks-2024-01.zip").read_bytes() == kept

    def missing(address, timeout):
        raise urllib.error.HTTPError(address, 404, "Not Found", None, None)

    assert fetch_okx.fetch("SOL-USDT", "2030", "01", tmp_path, missing) == "none"
    for wrong in ("sol-usdt", "../x", "SOL-USDT/..", "SOL USDT"):
        with pytest.raises(ValueError, match="not an OKX instrument"):
            fetch_okx.fetch(wrong, "2024", "01", tmp_path, read)
    assert fetch_okx.months("2024-11", "2025-02") == [("2024", "11"), ("2024", "12"), ("2025", "01"), ("2025", "02")]
    with pytest.raises(ValueError):
        fetch_okx.months("2025-02", "2024-11")


@pytest.mark.parametrize(
    "content",
    [b"not an archive", archive(("x.exe",)), archive(("folder/a.csv",)), archive(text="no,prices,here\n1,2,3\n"), archive(())],
)
def test_what_is_no_archive_of_candles_is_refused_and_leaves_nothing_behind(tmp_path, content):
    with pytest.raises(ValueError, match="XRP-USDT-candlesticks-2024-03"):
        fetch_okx.fetch("XRP-USDT", "2024", "03", tmp_path, lambda address, timeout: Answer(content))
    assert list(tmp_path.iterdir()) == []


def test_a_cut_connection_is_tried_again_and_a_lasting_one_is_reported(tmp_path, monkeypatch):
    waits, tries = [], []
    monkeypatch.setattr(fetch_okx, "wait", waits.append)

    def read(address, timeout):
        tries.append(address)
        if len(tries) < 3:
            raise ConnectionResetError("cut")
        return Answer(archive(("DOGE-USDT-candlesticks-2024-01.csv",)))

    assert fetch_okx.fetch("DOGE-USDT", "2024", "01", tmp_path, read) == "fetched" and len(tries) == 3 and len(waits) == 2

    def never(address, timeout):
        raise ConnectionResetError("cut")

    with pytest.raises(OSError, match=f"after {fetch_okx.TRIES} tries"):
        fetch_okx.fetch("DOGE-USDT", "2024", "02", tmp_path, never)


def hour_rows(numbers, price):
    return [minute(60 * hour + n, price) for hour in numbers for n in range(60)]


def test_an_import_never_takes_away_an_hour_that_was_stored(tmp_path):
    raw, target = tmp_path / "raw", tmp_path / "okx"
    write(raw, "BTC-USDT-candlesticks-2026-01.csv", hour_rows(range(3), 100.0))
    import_folder(raw, target)
    # The raw file of the first hour is gone (it was trimmed from a copy), and the later hours were corrected.
    write(raw, "BTC-USDT-candlesticks-2026-01.csv", hour_rows(range(1, 4), 200.0))
    held = {}
    import_folder(raw, target, held=held)
    assert held == {"BTC/USDT": 1}
    assert LocalOkxCandles(target).candles("BTC/USDT", "1h")["close"].tolist() == [100.5, 200.5, 200.5, 200.5]


# ---------- what was added for the first live run ----------


def test_a_strategy_that_reads_funding_starts_only_when_it_can_be_had_live_and_the_reason_is_written(logs):
    def never(*_, **__):
        raise AssertionError("nothing may be started")

    asked = []

    def cannot(need, pairs):
        asked.append((need, list(pairs)))
        return ["OKX cannot be reached"]

    with pytest.raises(paper.Refused, match="FundingTrend reads .* beside the candles, and they cannot be had now: OKX cannot be reached"):
        paper.start("FundingTrend", check_okx=lambda: True, launch=never, ready=cannot)
    assert asked[0][0] == "funding" and asked[0][1] == safety.effective_config()["exchange"]["pair_whitelist"]
    assert incidents()[-1][0] == "paper trading" and "FundingTrend was not started" in incidents()[-1][1]
    with pytest.raises(paper.Refused, match="BasisTrend reads"):
        paper.start("BasisTrend", check_okx=lambda: True, launch=never, ready=cannot)
    # A strategy that reads the candles only asks for no feed at all.
    assert paper.refusals("AgentSlowTrend", lambda: True, never) == []
    assert paper.unfed("FundingTrend", lambda need, pairs: []) == []


def test_a_strategy_that_asks_the_adviser_starts_only_with_a_yes_for_its_questions(logs, monkeypatch):
    def never(*_, **__):
        raise AssertionError("nothing may be started")

    monkeypatch.setattr(paper.adviser, "installed", lambda: False)
    with pytest.raises(paper.Refused, match="anthropic package is not installed"):
        paper.start("AdviserTrend", check_okx=never, launch=never, questions=20)
    monkeypatch.setattr(paper.adviser, "installed", lambda: True)
    for nothing in (0, -3, "many"):
        with pytest.raises(paper.Refused, match="every new question costs money"):
            paper.start("AdviserTrend", check_okx=never, launch=never, questions=nothing)
    given = []

    def launch(command, **how):
        given.append(how["env"])
        return subprocess.Popen([sys.executable, "-c", "pass"], **how)

    monkeypatch.setenv(paper.adviser.BUDGET, "9999")  # what the window holds is nobody's yes for this run
    paper.start("AdviserTrend", check_okx=lambda: True, launch=launch, questions=10**9)
    paper.stop()
    paper.start("AgentSlowTrend", check_okx=lambda: True, launch=launch, questions=50)
    paper.stop()
    assert [env[paper.adviser.BUDGET] for env in given] == [str(paper.adviser.MOST), "0"]


def test_after_the_computer_restarted_it_stays_stopped_and_says_so_until_it_was_seen(logs, monkeypatch):
    paper._write({"strategy": "AgentSlowTrend", "pid": 4, "created": 1000.0, "since": "2026-12-01T10:00:00+00:00", "ended": None, "why": None})
    monkeypatch.setattr(paper.psutil, "boot_time", lambda: 5000.0)
    found = paper.status()
    assert not found["running"] and "switched off or restarted" in found["why"] and "stays stopped" in found["why"]
    waiting = paper.attention()
    assert waiting["how"] == "restart" and waiting["strategy"] == "AgentSlowTrend" and waiting["ended"] == found["ended"]
    assert incidents() == [("paper trading", "AgentSlowTrend stopped because the computer was switched off or restarted. It was not started again")]
    assert paper.attention() == waiting and len(incidents()) == 1  # said once, shown until seen
    assert paper.seen() == found and paper.attention() is None and not paper.status()["running"]


def test_a_run_that_failed_asks_for_attention_and_one_stopped_by_hand_does_not(logs):
    paper.start("AgentSlowTrend", check_okx=lambda: True, launch=a_program("import time; time.sleep(60)"))
    assert paper.attention() is None
    paper.stop()
    assert paper.attention() is None
    paper.start("AgentSlowTrend", check_okx=lambda: True, launch=a_program("print('ERROR - gone')"))
    for _ in range(100):
        if not paper.status()["running"]:
            break
        time.sleep(0.1)
    assert paper.attention()["how"] == "itself" and paper.attention()["why"] == "it ended by itself: ERROR - gone"


def test_the_page_shows_the_attention_and_takes_it_away_when_it_was_seen(page, monkeypatch):
    paper._write({"strategy": "AgentSlowTrend", "pid": 4, "created": 1000.0, "since": "2026-12-01T10:00:00+00:00", "ended": None, "why": None})
    monkeypatch.setattr(paper.psutil, "boot_time", lambda: 5000.0)
    assert page.get("/api/live").json()["paper"]["attention"]["how"] == "restart"
    assert page.get("/api/state").json()["paper"]["attention"]["strategy"] == "AgentSlowTrend"
    assert page.post("/api/paper", json={"action": "seen"}).json()["running"] is False
    assert page.get("/api/live").json()["paper"]["attention"] is None


def test_the_update_key_fetches_in_a_program_of_its_own_and_the_state_shows_its_report(page, monkeypatch, logs):
    started = []

    def launch(command, **how):
        started.append(command)
        return Measured(["STAGE BTC-USDT fetch\n", "STAGE all import\n", "STAGE all check\n", "DONE BTC-USDT: 2 months, 27 days\n"])

    monkeypatch.setattr(dashboard, "launch", launch)
    first = page.post("/api/update", json={}).json()
    assert first["kind"] == "update" and first["strategies"] == []
    job = ended(page)
    assert job["ok"] and job["stage"] == "check" and job["done"][0]["text"] == "2 months, 27 days"
    assert started == [[sys.executable, "-m", "okx_agent.refresh"]]
    assert page.get("/api/state").json()["update"] is None
    logs.mkdir(parents=True, exist_ok=True)
    (logs / "update.json").write_text('{"ok": false, "why": "static.okx.com did not answer", "stale": ["AgentSlowTrend"]}', encoding="utf-8")
    assert page.get("/api/state").json()["update"]["why"] == "static.okx.com did not answer"
    monkeypatch.setattr(dashboard, "launch", lambda command, **how: Measured(["FAILED all: static.okx.com did not answer\n"], 1))
    page.post("/api/update", json={})
    job = ended(page)
    assert job["ok"] is False and job["done"][0] == {"strategy": "all", "ok": False, "text": "static.okx.com did not answer"}


def test_the_comparison_key_names_one_known_strategy_and_the_page_reads_what_differs_first(page, monkeypatch, logs):
    started = []

    def launch(command, **how):
        started.append(command)
        return Measured(["STAGE journal\n", "DONE AgentSlowTrend: 3 hours, 1 differences\n"])

    monkeypatch.setattr(dashboard, "launch", launch)
    assert page.post("/api/versus", json={"strategy": "--all"}).status_code == 404 and not started
    assert page.post("/api/versus", json={"strategy": "AgentSlowTrend"}).json()["kind"] == "versus"
    assert ended(page)["ok"] and started[0][1:] == ["-m", "okx_agent.versus", "--strategy", "AgentSlowTrend"]
    assert page.get("/api/versus", params={"strategy": "AgentSlowTrend"}).status_code == 404
    assert page.get("/api/versus", params={"strategy": "../paper"}).status_code == 404
    logs.mkdir(parents=True, exist_ok=True)
    rows = [{"pair": "BTC/USDT", "candle": f"2026-12-0{day}T00:00:00+00:00", "differs": ["price"] if day == 3 else []} for day in (1, 2, 3)]
    report = {"strategy": "AgentSlowTrend", "hours": 3, "counts": {"rows": 3, "same": 2, "price": 1}, "rows": rows}
    (logs / "versus-AgentSlowTrend.json").write_text(__import__("json").dumps(report), encoding="utf-8")
    brief = page.get("/api/state").json()["versus"]
    assert brief == {"AgentSlowTrend": {"strategy": "AgentSlowTrend", "hours": 3, "counts": report["counts"]}}
    whole = page.get("/api/versus", params={"strategy": "AgentSlowTrend"}).json()
    assert [row["differs"] for row in whole["rows"]] == [["price"], [], []] and whole["all_rows"] == 3


def test_measuring_with_the_adviser_takes_the_owners_yes_once_and_pays_for_no_more_than_one_run_may(page, monkeypatch, logs):
    started = []

    def launch(command, **how):
        started.append(command)
        return Measured(["DONE AdviserTrend: 0 trades, +0.00 USDT in 1 s\n"])

    monkeypatch.setattr(dashboard, "launch", launch)
    assert page.post("/api/estimate", json={"strategy": "AgentSlowTrend"}).status_code == 422 and not started
    assert page.post("/api/estimate", json={"strategy": "AdviserTrend"}).json()["kind"] == "estimate"
    assert ended(page)["ok"] and started[0][1:] == ["-m", "okx_agent.adviser", "--estimate", "AdviserTrend"]
    said = {}

    def agreed(strategy, token):
        said[strategy] = token
        return {"new": 3749} if token == "yes" else None

    monkeypatch.setattr(dashboard.adviser, "agreed", agreed)
    assert page.post("/api/test", json={"strategy": "AdviserTrend", "token": "old"}).status_code == 409
    assert page.post("/api/test", json={"strategy": "*", "token": "yes"}).status_code == 409 and len(started) == 1
    job = page.post("/api/test", json={"strategy": "AdviserTrend", "token": "yes"}).json()
    assert job["questions"] == dashboard.adviser.MOST and said == {"AdviserTrend": "yes"}
    ended(page)
    assert started[1][3:] == ["--strategy", "AdviserTrend", "--agree-questions", str(dashboard.adviser.MOST)]
    # Without a yes nothing is agreed to: the measurement uses kept answers only.
    page.post("/api/test", json={"strategy": "AdviserTrend"})
    ended(page)
    assert started[2][3:] == ["--strategy", "AdviserTrend"]
    about = page.get("/api/state").json()["adviser"]
    assert about["most"] == dashboard.adviser.MOST and about["estimates"] == {} and set(about["prices"]) == {"AdviserTrend"}
    assert about["prices"]["AdviserTrend"]["one"]["likely"] > 0 and isinstance(about["installed"], bool)


def test_a_yes_is_not_spent_while_another_measurement_runs(page, monkeypatch):
    class Slow(Measured):
        def wait(self):
            time.sleep(0.3)
            return self.code

    monkeypatch.setattr(dashboard, "launch", lambda command, **how: Slow(["DONE AgentSlowTrend: 1 trades, +0.00 USDT in 1 s\n"]))

    def never(*_):
        raise AssertionError("the yes was taken while it could not be used")

    monkeypatch.setattr(dashboard.adviser, "agreed", never)
    page.post("/api/test", json={"strategy": "AgentSlowTrend"})
    assert page.post("/api/test", json={"strategy": "AdviserTrend", "token": "yes"}).status_code == 409
    ended(page)


def test_a_measurement_that_did_not_hear_every_answer_is_no_whole_result(monkeypatch):
    names = [compare.BASELINE, "AdviserTrend"]
    monkeypatch.setattr(compare, "names", lambda: names)
    monkeypatch.setattr(compare, "current", lambda name: "v")
    weeks = [1.0, -0.5, 2.0, 0.5] * 6
    part = trial([week * 2 for week in weeks]) | {"adviser": {"kept": 5, "new": 600, "unheard": 3149}}
    compare._save({compare.BASELINE: trial(weeks), "AdviserTrend": part})
    row = [row for row in compare.table()["rows"] if row["strategy"] == "AdviserTrend"][0]
    assert row["partial"] and row["against"] == {"verdict": "adviser_partly_asked"} and "unasked" not in row
    assert "not a whole result" in compare.report(compare.table())
    whole = part | {"adviser": {"kept": 3754, "new": 0, "unheard": 0}}
    compare._save({compare.BASELINE: trial(weeks), "AdviserTrend": whole})
    row = [row for row in compare.table()["rows"] if row["strategy"] == "AdviserTrend"][0]
    assert "partial" not in row and "low" in row["against"]


def test_two_presses_on_start_begin_one_program(logs):
    """The question to OKX takes seconds: a second press in that time once started a second program."""
    import threading

    gate, begun, refused = threading.Event(), [], []

    def slow_okx():
        gate.wait(5)
        return True

    def press():
        try:
            paper.start("AgentSlowTrend", check_okx=slow_okx, launch=lambda command, **how: begun.append(1) or a_program("import time; time.sleep(30)")(command, **how))
        except paper.Refused as error:
            refused.append(str(error))

    first = threading.Thread(target=press)
    first.start()
    for _ in range(50):
        if (logs / paper.LOCK).exists():
            break
        time.sleep(0.05)
    press()  # the second press, while the first still waits for OKX
    gate.set()
    first.join(20)
    try:
        assert begun == [1] and len(refused) == 1 and "being started right now" in refused[0]
        assert not (logs / paper.LOCK).exists()
    finally:
        paper.stop()


def test_stop_pressed_first_after_a_restart_does_not_hide_the_restart(logs, monkeypatch):
    paper._write({"strategy": "AgentSlowTrend", "pid": 4, "created": 1000.0, "since": "2026-12-01T00:00:00+00:00", "ended": None})
    monkeypatch.setattr(paper.psutil, "boot_time", lambda: 5000.0)
    stopped = paper.stop()
    assert "switched off or restarted" in stopped["why"] and paper.attention()["how"] == "restart"


def test_a_state_file_with_a_number_no_program_can_have_does_not_break_the_page(logs):
    paper.STATE.write_text('{"strategy": "AgentSlowTrend", "pid": 1e999, "created": 1.0, "ended": null}')
    assert paper.status()["running"] is False
