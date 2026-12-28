"""The digest that travels in Git in the journal's place, and the step that takes the journal out of Git."""

import json
import sqlite3
import subprocess
from contextlib import closing
from datetime import UTC, datetime, timedelta

import pandas as pd
import pytest

from okx_agent import digest, evaluate, journal
from okx_agent.analyst import Proposal
from okx_agent.risk import Verdict


PAIR = "BTC/USDT"
LINE = pd.Timestamp("2026-05-19", tz="UTC")
BEFORE = datetime(2026, 5, 1, tzinfo=UTC)
AFTER = datetime(2026, 6, 1, tzinfo=UTC)


@pytest.fixture(autouse=True)
def own_journal(tmp_path, monkeypatch):
    monkeypatch.setattr(journal, "JOURNAL", tmp_path / "user_data" / "decisions.sqlite")
    monkeypatch.setattr(evaluate, "KEPT", tmp_path / "kept_aside.json")
    (tmp_path / "user_data").mkdir()


def book(run, strategy="SlowTrend", analyst="rules-v1"):
    made = journal.Journal(run, analyst, strategy=strategy)
    made.period(BEFORE, None if run.startswith(journal.LIVE) else AFTER)
    return made


def trade(made, candle, profit=None, approved=True, refusals=(), pair=PAIR):
    made.record(Proposal(pair, candle, "buy", 0.8, "a; b", {"close": 1.0}), Verdict(approved, refusals))
    if profit is not None:
        made.close(pair, "exit_signal", profit / 100, profit, candle + timedelta(hours=9))


def test_a_journal_that_is_not_there_gives_an_empty_digest_and_makes_no_file():
    found = digest.build(line=LINE)
    assert found["strategies"] == {} and found["paper"] == [] and found["incidents"] == []
    assert found["journal_bytes"] == 0 and found["line"] == LINE.isoformat()
    assert not journal.JOURNAL.exists()


def test_only_the_newest_run_of_each_strategy_is_summed_up():
    trade(book("backtest 1"), BEFORE, 5.0)
    trade(book("backtest 9", "Funding"), BEFORE, 1.0)
    newest = book("trial 2")
    trade(newest, BEFORE, -2.0)
    trade(newest, BEFORE + timedelta(hours=1), approved=False, refusals=("x", "y"))
    trade(newest, BEFORE + timedelta(hours=2), approved=False, refusals=("x",))
    trade(newest, BEFORE + timedelta(hours=3))
    newest.unfilled()
    found = digest.build(line=LINE)["strategies"]
    assert list(found) == ["Funding", "SlowTrend"]
    assert found["SlowTrend"] == {
        "run": "trial 2", "kind": "trial", "first": BEFORE.isoformat(), "last": AFTER.isoformat(),
        "proposals": 4, "approved": 2, "refused": 2, "unfilled": 1, "closed": 1, "profit": -2.0, "hidden": 0,
        "refusals": {"x": 2, "y": 1},
    }  # fmt: skip


def test_a_newer_run_that_proposed_nothing_is_still_the_newest_and_only_five_reasons_are_kept():
    old = book("backtest 1", "Funding")
    for hour, reason in enumerate("abcdefg"):
        trade(old, BEFORE + timedelta(hours=hour), approved=False, refusals=(reason,))
    assert len(digest.build(line=LINE)["strategies"]["Funding"]["refusals"]) == 5
    book("backtest 2", "Funding")
    assert digest.build(line=LINE)["strategies"]["Funding"] | {"first": None, "last": None} == {
        "run": "backtest 2", "kind": "backtest", "first": None, "last": None, "proposals": 0, "approved": 0,
        "refused": 0, "unfilled": 0, "closed": 0, "profit": None, "hidden": 0, "refusals": {},
    }  # fmt: skip


def test_results_at_or_after_the_line_are_left_out_and_counted_while_paper_trading_keeps_its_own():
    made = book("backtest 1")
    trade(made, BEFORE, 3.0)
    trade(made, LINE.to_pydatetime(), 111.0)
    trade(made, AFTER, 222.0)
    trade(made, LINE.to_pydatetime() - timedelta(hours=2), 333.0)  # decided before the line, closed after it
    trade(book("experiment 4", "Funding"), AFTER, 444.0)
    live = book("dry_run Basis", "Basis")
    trade(live, AFTER, 7.0)
    found = digest.build(line=LINE)
    slow, funding, basis = (found["strategies"][name] for name in ("SlowTrend", "Funding", "Basis"))
    assert (slow["closed"], slow["profit"], slow["hidden"]) == (4, 3.0, 3)
    assert (funding["closed"], funding["profit"], funding["hidden"]) == (1, None, 1)
    assert (basis["profit"], basis["hidden"]) == (7.0, 0)
    assert found["paper"][0]["decisions"][0]["profit_usdt"] == 7.0
    text = json.dumps(found)
    assert not any(secret in text for secret in ("111.0", "222.0", "333.0", "444.0"))


def test_the_line_is_the_one_written_down_and_an_unreadable_one_hides_every_backtest():
    trade(book("backtest 1"), AFTER, 3.0)
    evaluate.KEPT.write_text('{"from": "2026-05-19"}', encoding="utf-8")
    assert digest.build()["strategies"]["SlowTrend"]["hidden"] == 1
    trade(book("backtest 1"), BEFORE, 2.0)
    evaluate.KEPT.write_text("{}", encoding="utf-8")
    # Nobody knows where the kept-aside period begins, so no result of a backtest is told.
    assert digest.build()["strategies"]["SlowTrend"]["hidden"] == 2


def test_every_paper_decision_is_there_with_its_trade_and_its_state():
    live = book("dry_run SlowTrend")
    trade(live, BEFORE)
    live.opened(PAIR, BEFORE, 17)
    trade(live, AFTER)
    live.unfilled()
    trade(book("dry_run Funding", "Funding"), AFTER, approved=False, refusals=("x",))
    found = digest.build(line=LINE)["paper"]
    assert [(run["run"], run["strategy"], run["first"]) for run in found] == [
        ("dry_run Funding", "Funding", BEFORE.isoformat()), ("dry_run SlowTrend", "SlowTrend", BEFORE.isoformat()),
    ]  # fmt: skip
    first, second = found[1]["decisions"]
    assert set(first) == set(digest.PAPER)
    assert (first["trade_id"], first["state"], first["approved"]) == (17, None, True)
    assert (second["trade_id"], second["state"]) == (None, "unfilled")
    assert found[0]["decisions"][0]["risk_reasons"] == "x"


def test_the_newest_fifty_incidents_come_newest_first():
    for number in range(60):
        journal.incident("gate", f"number {number}")
    found = digest.build(line=LINE)["incidents"]
    assert len(found) == 50 and found[0]["what"] == "number 59" and found[-1]["what"] == "number 10"
    assert set(found[0]) == {"time", "source", "what"}


def test_an_older_journal_without_the_new_columns_still_digests_and_is_not_changed():
    with closing(sqlite3.connect(journal.JOURNAL)) as db, db:
        db.execute(
            "CREATE TABLE decisions (id INTEGER PRIMARY KEY, run TEXT, analyst TEXT, candle TEXT, pair TEXT, action TEXT,"
            " confidence REAL, reason TEXT, evidence TEXT, approved INTEGER, risk_reasons TEXT, exit_reason TEXT,"
            " profit_ratio REAL, profit_usdt REAL)"
        )
        db.execute("CREATE TABLE runs (run TEXT PRIMARY KEY, first TEXT, last TEXT)")
        for run in ("backtest 1", "dry_run Old"):
            db.execute(
                "INSERT INTO decisions VALUES (NULL,?,'rules-v1',?,?,'buy',0.5,'a','{}',1,'','roi',0.01,1.5)",
                (run, BEFORE.isoformat(), PAIR),
            )
    before = journal.JOURNAL.read_bytes()
    found = digest.build(line=LINE)
    assert found["strategies"]["rules-v1"]["profit"] == 1.5  # no runs row at all: the analyst names it
    assert found["paper"][0]["decisions"][0]["trade_id"] is None and found["incidents"] == []
    assert journal.JOURNAL.read_bytes() == before


def test_the_digest_is_written_in_one_step_and_read_back():
    assert digest.load() is None
    trade(book("dry_run SlowTrend"), BEFORE, 2.0)
    made = digest.write()
    assert digest.where() == journal.JOURNAL.with_name("journal_digest.json") == digest.DIGEST
    assert digest.load() == made
    assert not list(journal.JOURNAL.parent.glob("*.part"))
    assert b"\r\n" not in digest.where().read_bytes()  # the same bytes on both of the owner's computers
    digest.where().write_text("{ half", encoding="utf-8")
    assert digest.load() is None


def test_a_computer_without_a_journal_does_not_empty_the_digest_it_was_sent():
    live = book("dry_run SlowTrend")
    trade(live, BEFORE, 2.0)
    live.db.close()
    made = digest.write()
    journal.JOURNAL.rename(journal.JOURNAL.with_name("elsewhere.sqlite"))
    assert digest.write() == made == digest.load()


def test_a_backup_is_a_whole_copy_and_never_replaces_an_earlier_one():
    assert digest.backup() is None
    trade(book("backtest 1"), BEFORE, 1.0)
    first, second = digest.backup(), digest.backup()
    assert first != second and first.parent == journal.JOURNAL.parent / "backups" and first.name.startswith("decisions ")
    with closing(sqlite3.connect(second)) as db:
        assert db.execute("SELECT count(*) FROM decisions").fetchone()[0] == 1


def broken_journal():
    made = book("backtest 1")
    for hour in range(400):
        trade(made, BEFORE + timedelta(hours=hour))
    made.db.close()
    data = bytearray(journal.JOURNAL.read_bytes())
    data[len(data) // 2 : len(data) // 2 + 8192] = b"\x5a" * 8192
    journal.JOURNAL.write_bytes(data)


def test_a_broken_journal_gives_no_backup_and_stays_in_git():
    broken_journal()
    with pytest.raises(RuntimeError):
        digest.backup()
    assert not list(journal.JOURNAL.parent.glob("backups/*"))
    calls = []
    with pytest.raises(RuntimeError):
        digest.out(run=lambda *a, **k: calls.append(a))
    assert calls == []


def test_a_copy_that_lacks_a_decision_is_refused(monkeypatch):
    trade(book("backtest 1"), BEFORE)
    monkeypatch.setattr(digest, "_count", lambda db, seen=iter((5, 4)): next(seen))
    with pytest.raises(RuntimeError):
        digest.backup()
    assert not list(journal.JOURNAL.parent.glob("backups/*"))


def git(folder, *words):
    return subprocess.run(["git", "-C", str(folder), *words], capture_output=True, text=True, check=True).stdout


def test_out_takes_the_journal_out_of_the_index_and_leaves_it_on_disk(tmp_path):
    trade(book("backtest 1"), BEFORE, 1.0)
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.email", "test@example.invalid")
    git(tmp_path, "config", "user.name", "test")
    git(tmp_path, "add", "user_data/decisions.sqlite")
    git(tmp_path, "commit", "-qm", "journal")
    head = git(tmp_path, "rev-parse", "HEAD")
    before = journal.JOURNAL.read_bytes()
    said = digest.out(root=tmp_path)
    assert said["untracked"] and said["decisions"] == 1
    assert git(tmp_path, "ls-files") == "" and git(tmp_path, "rev-parse", "HEAD") == head
    assert journal.JOURNAL.read_bytes() == before
    assert said["backup"] and digest.Path(said["backup"]).exists() and digest.load()
    assert ".gitignore" in said["note"] and "other computer" in said["note"]
    again = digest.out(root=tmp_path)
    assert not again["untracked"] and "not tracked" in again["note"]


def test_out_without_a_repository_says_so_and_still_backs_up_and_digests(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    trade(book("backtest 1"), BEFORE, 1.0)
    said = digest.out(root=tmp_path)
    assert not said["untracked"] and "not a Git repository" in said["note"]
    assert digest.Path(said["backup"]).exists() and digest.load() and said["digest"] == str(digest.where())


def test_out_without_git_or_without_a_journal_is_no_error(tmp_path):
    def missing(*_, **__):
        raise FileNotFoundError("git")

    assert digest.out(root=tmp_path, run=missing)["backup"] is None
    trade(book("backtest 1"), BEFORE)
    said = digest.out(root=tmp_path, run=missing)
    assert said["backup"] and not said["untracked"] and "Git could not be run" in said["note"]
