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


def test_a_start_is_refused_with_its_reason_and_the_refusal_is_written_down(logs):
    def never(*_, **__):
        raise AssertionError("nothing may be started")

    with pytest.raises(paper.Refused, match="OKX is not reachable"):
        paper.start("AgentSlowTrend", check_okx=lambda: False, launch=never)
    with pytest.raises(paper.Refused, match="no strategy called"):
        paper.start("../config", check_okx=lambda: True, launch=never)
    with pytest.raises(paper.Refused, match="GatedStrategy"):
        paper.start("EmaCrossDemo", check_okx=lambda: True, launch=never)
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
