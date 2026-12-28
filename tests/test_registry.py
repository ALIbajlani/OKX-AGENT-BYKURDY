"""The experiments in a file of their own: taken over once, copied before every look, and never opened unasked."""

import sqlite3
from datetime import UTC, datetime, timedelta

import pandas as pd
import pytest
from test_backtest import invented_candles

from okx_agent import evaluate, journal, memory, safety
from okx_agent.analyst import Proposal
from okx_agent.risk import Verdict


PART = {"first": "2026-01-01", "last": "2026-02-01", "profit": 1.0, "trades": 40}
KEPT = {"first": "2026-02-01", "last": "2026-03-01"}


def old_shared_file(rows):
    """A journal of the time when the experiments lived in it, with these experiments."""
    journal.connect(journal.JOURNAL).close()
    db = sqlite3.connect(journal.JOURNAL)
    db.execute(
        "CREATE TABLE IF NOT EXISTS experiments (id INTEGER PRIMARY KEY, created TEXT, strategy TEXT, version TEXT,"
        " parent INTEGER, change TEXT, train TEXT, test TEXT, test_uses INTEGER, verdict TEXT, data TEXT)"
    )
    db.execute("DELETE FROM experiments")
    db.executemany(
        "INSERT INTO experiments VALUES (?,'2026-01-01T00:00:00+00:00','S',?,?,?,'{}','{\"first\": \"a\", \"last\": \"b\"}',0,'fails_studied','d')",
        rows,
    )
    db.commit()
    db.close()


def test_the_experiments_of_the_old_shared_file_are_taken_over_once_and_stay_there():
    old_shared_file([(1, "v1", None, "first"), (2, "v2", 1, "second")])
    found = memory.experiments()
    assert [(x["id"], x["change"], x["parent"]) for x in found.values()] == [(1, "first", None), (2, "second", 1)]
    # The old file keeps its rows, and a row added there later is not read: the new file is the registry now.
    db = sqlite3.connect(journal.JOURNAL)
    assert db.execute("SELECT count(*) FROM experiments").fetchone()[0] == 2
    db.execute("INSERT INTO experiments (id, strategy, change, train, test) VALUES (9, 'S', 'late', '{}', '{}')")
    db.commit()
    db.close()
    assert list(memory.experiments()) == [1, 2]
    made = memory.record("S", "v3", "d", "third", PART, KEPT, "may_look", parent=2)
    assert made["id"] == 3 and journal.EXPERIMENTS.exists()


def test_experiments_written_before_the_takeover_are_numbered_after_the_old_ones():
    # This computer got the new file first: two experiments, the second built on the first.
    first = memory.record("S", "n1", "d", "new one", PART, KEPT, "may_look")
    memory.record("S", "n2", "d", "new two", PART, KEPT, "may_look", parent=first["id"])
    assert list(memory.experiments()) == [1, 2]
    # Then the old journal arrives with its 24 experiments.
    journal.JOURNAL.unlink(missing_ok=True)
    old_shared_file([(number, f"v{number}", None, f"old {number}") for number in range(1, 25)])
    db = sqlite3.connect(journal.EXPERIMENTS)
    db.execute("DELETE FROM moved")
    db.commit()
    db.close()
    found = memory.experiments()
    assert list(found) == list(range(1, 27)) and found[24]["change"] == "old 24"
    assert (found[25]["change"], found[26]["change"], found[26]["parent"]) == ("new one", "new two", 25)


def test_a_copy_is_made_before_the_kept_aside_period_is_opened_and_a_cut_look_is_still_a_look():
    assert memory.backup("nothing yet") is None  # no experiments, nothing to copy
    made = memory.record("S", "v1", "d", "an idea", PART, KEPT, "may_look")
    opened = memory.opening(made["id"])
    copies = list((journal.EXPERIMENTS.parent / memory.BACKUPS).glob("*.sqlite"))
    assert len(copies) == 1 and "before judging 1" in copies[0].name and "opened" in opened["test"]
    # The copy holds the experiment as it was before the look.
    kept = sqlite3.connect(copies[0])
    assert "opened" not in kept.execute("SELECT test FROM experiments WHERE id=1").fetchone()[0]
    kept.close()
    assert memory.opened(opened) and not memory.judged(opened)
    with pytest.raises(ValueError, match="already been judged"):
        memory.opening(made["id"])
    # The look counts for the next idea, though no result was written.
    assert memory.looks(KEPT["first"], KEPT["last"]) == 1


def prepared(monkeypatch, version="v1"):
    candles = {"BTC/USDT": invented_candles()}
    dates = candles["BTC/USDT"]["date"]
    monkeypatch.setattr(evaluate, "_prepared", lambda strategy, data: (candles, (dates.iloc[300], dates.iloc[1000], dates.iloc[-1]), version, "d"))


def test_judging_asks_first_and_opens_nothing_without_the_number_typed_again(monkeypatch, capsys):
    prepared(monkeypatch)
    made = memory.record("AgentSlowTrend", "v1", "d", "the baseline again", PART, KEPT, "may_look")
    shown = {}

    def typed(text):
        def read(question):
            shown["question"] = question
            return text
        return read

    for wrong in ("", "y", "yes", "2", "01"):
        with pytest.raises(ValueError, match="not confirmed"):
            evaluate.judge(1, confirm=lambda found, look, wrong=wrong: evaluate.asked(found, look, typed(wrong)))
    said = capsys.readouterr().out
    assert "Strategy:    AgentSlowTrend" in said and "Experiment:  1: the baseline again" in said
    assert "Look number: 1 at that period" in said and f"Room for luck: {memory.chance(1):.2%}" in said
    assert "(1)" in shown["question"]
    assert memory.experiments()[1] == made and not (journal.EXPERIMENTS.parent / memory.BACKUPS).exists()

    def nobody(question):
        raise EOFError

    assert evaluate.asked(made, 1, nobody) is False

    # With the number typed again the period is opened, and the look is written down before any price is read.
    def cut_short(*_, **__):
        raise RuntimeError("the window was closed")

    monkeypatch.setattr(evaluate, "_trades", cut_short)
    with pytest.raises(RuntimeError):
        evaluate.judge(1, confirm=lambda found, look: evaluate.asked(found, look, typed(" 1 ")))
    assert memory.opened(memory.experiments()[1]) and len(list((journal.EXPERIMENTS.parent / memory.BACKUPS).glob("*.sqlite"))) == 1
    with pytest.raises(ValueError, match="the look was cut short"):
        evaluate.judge(1, confirm=lambda *_: True)


def test_the_line_of_the_kept_aside_period_stays_where_the_file_pins_it():
    candles = {"BTC/USDT": invented_candles(2500)}
    first, cut, last = evaluate.periods(candles)
    assert evaluate.kept_from() is None
    pinned = cut - pd.Timedelta(days=3)
    evaluate.KEPT.write_text(f'{{"from": "{pinned:%Y-%m-%d}"}}', encoding="utf-8")
    assert evaluate.periods(candles) == (first, pinned, last)
    # More candles would move a line that is counted from the ends. A pinned one does not move.
    more = {"BTC/USDT": invented_candles(2900)}
    assert evaluate.periods(more)[1] == pinned
    evaluate.KEPT.unlink()
    assert evaluate.periods(more)[1] > cut
    evaluate.KEPT.write_text("{}", encoding="utf-8")
    for wrong in ('{"from": "2026-02-10T05:00"}', '{"since": "2026-02-10"}'):
        evaluate.KEPT.write_text(wrong, encoding="utf-8")
        with pytest.raises(ValueError, match="kept_aside.json"):
            evaluate.periods(candles)


def test_the_mark_of_the_code_covers_the_costs_the_sources_and_the_configuration(tmp_path, monkeypatch):
    strategy = evaluate.PACKAGE.parent / "user_data" / "strategies" / "AgentSlowTrend.py"
    before = evaluate.version(strategy)
    assert {"backtest.py", "funding.py", "basis.py", "adviser.py", "risk.py", "gated.py"} <= set(evaluate.SHARED)
    # The same configuration written differently is the same; a changed value is another mark.
    config = tmp_path / "config.json"
    text = safety.DEFAULT_CONFIG.read_text(encoding="utf-8")
    config.write_text(text.replace("\n", "\n\n"), encoding="utf-8")
    monkeypatch.setattr(safety, "DEFAULT_CONFIG", config)
    assert evaluate.version(strategy) == before
    config.write_text(text.replace('"1h"', '"4h"'), encoding="utf-8")
    assert '"4h"' in config.read_text(encoding="utf-8") and evaluate.version(strategy) != before
    # A copy of the package with another assumed cost is another mark too.
    monkeypatch.setattr(safety, "DEFAULT_CONFIG", safety.DEFAULT_CONFIG.parent / "config.json")
    copy = tmp_path / "package"
    copy.mkdir()
    for name in evaluate.SHARED:
        (copy / name).write_bytes((evaluate.PACKAGE / name).read_bytes())
    monkeypatch.setattr(evaluate, "PACKAGE", copy)
    same = evaluate.version(strategy)
    (copy / "backtest.py").write_text((copy / "backtest.py").read_text(encoding="utf-8") + "\n# another cost\n", encoding="utf-8")
    assert evaluate.version(strategy) != same


def decided(run, strategy, hours):
    book = journal.Journal(run, "rules-v1", strategy=strategy)
    start = datetime(2026, 1, 1, tzinfo=UTC)
    book.period(start)
    for hour in range(hours):
        book.record(Proposal("BTC/USDT", start + timedelta(hours=hour), "buy", 0.9, "a"), Verdict(True, ()))


def test_pruning_shows_first_and_keeps_experiments_paper_trading_and_the_newest_run():
    decided("backtest 1", "A", 3)
    decided("backtest 2", "A", 4)
    decided("trial 1", "A", 5)
    decided("trial 2", "A", 6)
    decided("backtest 3", "B", 2)
    decided("experiment 7 train", "A", 2)
    decided(f"{journal.LIVE} A", "A", 2)
    # Asked without the yes, it only counts.
    would = journal.prune()
    assert (would["runs"], would["decisions"], would["done"]) == (2, 8, False)
    db = sqlite3.connect(journal.JOURNAL)
    assert db.execute("SELECT count(*) FROM decisions").fetchone()[0] == 24
    done = journal.prune(really=True)
    assert done["done"] and done["decisions"] == 8
    left = sorted(row[0] for row in db.execute("SELECT DISTINCT run FROM decisions"))
    assert left == ["backtest 2", "backtest 3", "dry_run A", "experiment 7 train", "trial 2"]
    assert sorted(row[0] for row in db.execute("SELECT run FROM runs")) == left
    db.close()
    assert journal.prune(really=True)["runs"] == 0
    assert journal.prune(keep=0)["runs"] == 3
