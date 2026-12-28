"""The adviser costs real money: its cost is counted and agreed to before a question is sent. No test asks a real model."""

import json
import sqlite3
import sys
from contextlib import closing
from datetime import UTC, datetime, timedelta

import pytest
from test_adviser import NO, YES, answering, data, incidents  # noqa: F401
from test_backtest import instruments  # noqa: F401
from test_keys import trial

from okx_agent import adviser, compare, evaluate, gated, paper
from okx_agent.adviser import Advice


@pytest.fixture(autouse=True)
def nothing_agreed(monkeypatch):
    """Every test here begins as a new process does: nothing agreed to, nothing asked, nothing counted."""
    monkeypatch.setattr(adviser, "budget", 0)
    monkeypatch.setattr(adviser, "counting", None)
    adviser.reset()


def keep(model: str, count: int, tokens_in: int | None, tokens_out: int | None, first: int = 0) -> None:
    """Puts invented answers among the kept ones, as if they had been paid for before."""
    with closing(adviser._answers()) as db, db:
        for number in range(first, first + count):
            row = (f"{model} {number} {tokens_in}", "2026-12-01T00:00:00+00:00", model, f"q{number}", 0, "r", "s", tokens_in, tokens_out)
            db.execute("INSERT INTO answers VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", row)


# --- What was agreed to ----------------------------------------------------------------------------------


def test_only_a_whole_number_from_zero_up_is_a_yes_and_anything_else_allows_nothing():
    assert [adviser.questions(text) for text in ("368", " 12 ", "0", "007")] == [368, 12, 0, 7]
    for text in (None, "", "-3", "3.5", "many", "1e3", "12 questions", "+4", "٣"):
        assert adviser.questions(text) == 0, text
    assert adviser.BUDGET == "OKX_AGENT_ADVISER_QUESTIONS"


def test_a_new_question_is_not_sent_without_a_yes_and_the_journal_says_so_once(monkeypatch):
    monkeypatch.setattr(adviser, "send", lambda *_: pytest.fail("a question was sent that nobody agreed to"))
    assert adviser.ask("m", "s", "one") is None and adviser.ask("m", "s", "two") is None
    assert incidents() == ["the adviser was not heard: the cost of asking was not agreed to"]
    # It is no failure of the service: nothing waits, and the moment a yes is there the question goes out.
    assert adviser.quiet_until == 0.0 and adviser.asked == 0 and adviser.tally == {"kept": 0, "new": 0, "unheard": 2}
    sent = answering(monkeypatch, NO)
    monkeypatch.setattr(adviser, "budget", 1)
    assert adviser.ask("m", "s", "one") == Advice(False, "Nothing unusual.", "لا شيء غير معتاد.") and len(sent) == 1
    # A budget that is no number at all is no yes either.
    for wrong in (None, "5", -1, 2.5):
        monkeypatch.setattr(adviser, "budget", wrong)
        monkeypatch.setattr(adviser, "asked", 0)
        assert adviser.ask("m", "s", "three") is None and len(sent) == 1


def test_a_kept_answer_is_free_and_is_used_without_any_yes(monkeypatch):
    sent = answering(monkeypatch, YES)
    monkeypatch.setattr(adviser, "budget", 1)
    first = adviser.ask("m", "s", "one")
    monkeypatch.setattr(adviser, "budget", 0)
    adviser.reset()
    monkeypatch.setattr(adviser, "send", lambda *_: pytest.fail("asked again"))
    assert adviser.ask("m", "s", "one") == first and first.objects and len(sent) == 1
    assert adviser.tally == {"kept": 1, "new": 0, "unheard": 0} and incidents() == []


def test_a_run_never_asks_more_than_was_agreed_to(monkeypatch):
    sent = answering(monkeypatch, NO, NO, NO, NO, NO)
    monkeypatch.setattr(adviser, "budget", 3)
    assert [adviser.ask("m", "s", f"q{n}") is None for n in range(6)] == [False, False, False, True, True, True]
    assert len(sent) == 3 and adviser.tally == {"kept": 0, "new": 3, "unheard": 3}
    assert incidents() == ["the adviser was not heard: this run has asked the 3 questions that were agreed to"]
    # Counting again for the next strategy of the same run does not give the run its money back.
    adviser.recount()
    assert adviser.ask("m", "s", "q5") is None and len(sent) == 3 and adviser.tally == {"kept": 0, "new": 0, "unheard": 1}
    # A yes to more than one run may ever pay for is cut to that.
    monkeypatch.setattr(adviser, "budget", 10**6)
    monkeypatch.setattr(adviser, "MOST", 4)
    assert adviser.ask("m", "s", "q4") is not None and adviser.ask("m", "s", "q5") is None and len(sent) == 4


def test_a_question_that_failed_was_still_one_of_those_agreed_to(monkeypatch):
    # Whether a failed question was billed is not known here, so it counts.
    sent = answering(monkeypatch, {"objects": "perhaps"}, NO)
    monkeypatch.setattr(adviser, "budget", 1)
    assert adviser.ask("m", "s", "one") is None and adviser.ask("m", "s", "two") is None and len(sent) == 1


def test_while_counting_nothing_is_sent_or_written_and_every_question_is_counted_once(monkeypatch):
    sent = answering(monkeypatch, YES)
    monkeypatch.setattr(adviser, "budget", 5)
    kept = adviser.ask("m", "s", "kept before")
    monkeypatch.setattr(adviser, "send", lambda *_: pytest.fail("a question was sent while counting"))
    monkeypatch.setattr(adviser, "counting", set())
    assert adviser.ask("m", "s", "kept before") == kept
    assert [adviser.ask("m", "s", text) for text in ("one", "two", "one", "one")] == [None] * 4
    assert adviser.ask("another", "s", "one") is None
    assert len(adviser.counting) == 3 and len(sent) == 1 and adviser.asked == 1 and incidents() == []
    with sqlite3.connect(adviser.ANSWERS) as db:
        assert db.execute("SELECT question FROM answers").fetchall() == [("kept before",)]


# --- What a question costs -------------------------------------------------------------------------------


def test_the_cost_of_a_question_is_assumed_until_enough_answers_are_kept_and_then_it_is_their_average():
    assert adviser.PRICES["claude-opus-5-6"] == (4.00, 20.00) and (adviser.ASSUMED_IN, adviser.ASSUMED_OUT, adviser.MAX_TOKENS) == (800, 2000, 8000)
    # 800 in at 4 USD a million is 0.0032, 2000 out at 20 USD a million is 0.04. At most: 8000 out, 0.16.
    assumed = {"in": 800, "out": 2000, "basis": "assumed", "likely": 0.0432, "most": 0.1632}
    assert adviser.per_question("claude-opus-5-6") == assumed
    # Nineteen are too few, and answers of another model or without their tokens say nothing about this one.
    keep("claude-opus-5-6", 10, 1000, 1500)
    keep("claude-opus-5-6", 9, 600, 500)
    keep("another-model", 40, 5, 5)
    keep("claude-opus-5-6", 40, None, None)
    assert adviser.per_question("claude-opus-5-6") == assumed
    # Twenty: ten of 1000 in and 1500 out, ten of 600 in and 500 out. On average 800 in, 1000 out.
    keep("claude-opus-5-6", 1, 600, 500, first=9)
    # 0.0032 + 1000 out at 20 USD a million, 0.02.
    assert adviser.per_question("claude-opus-5-6") == {"in": 800, "out": 1000, "basis": "kept answers", "likely": 0.0232, "most": 0.1632}


def test_a_model_without_a_written_price_has_no_cost():
    assert adviser.per_question("a-model-nobody-priced") is None
    keep("a-model-nobody-priced", 30, 100, 100)
    assert adviser.per_question("a-model-nobody-priced") is None


# --- The estimate, and the yes to it ----------------------------------------------------------------------


def waiting(monkeypatch, **changed) -> dict:
    """An estimate that waits for its yes, written as `estimate` writes it, for code v1 on prices p1."""
    monkeypatch.setattr(evaluate, "_prepared", lambda strategy, data: ({}, (None, None, None), "v1", "p1"))
    found = {
        "strategy": "AdviserTrend", "model": "claude-opus-5-6", "made": "2026-12-28T10:00:00+00:00", "questions": 380, "kept": 12,
        "new": 368, "cost": {"likely": 15.9, "most": 60.06}, "version": "v1", "prices": "p1", "token": "0123456789abcdef",
    } | changed  # fmt: skip
    adviser._save({"AdviserTrend": found, "Other": found | {"strategy": "Other"}})
    return found


NOW = datetime(2026, 12, 28, 10, 5, tzinfo=UTC)


def test_a_yes_is_taken_once_and_the_next_measurement_needs_a_new_one(monkeypatch):
    found = waiting(monkeypatch)
    assert adviser.agreed("AdviserTrend", "0123456789abcdef", now=NOW) == found
    assert adviser.agreed("AdviserTrend", "0123456789abcdef", now=NOW) is None
    # The estimate of another strategy still waits, in the folder for this computer's own state.
    assert list(json.loads((paper.LOGS / "adviser-estimates.json").read_text(encoding="utf-8"))) == ["Other"]


def test_a_yes_with_a_wrong_or_an_old_token_is_no_yes_and_leaves_the_estimate_where_it_was(monkeypatch):
    found = waiting(monkeypatch)
    for token in ("", "0123456789abcdee", "0123456789ABCDEF", None):
        assert adviser.agreed("AdviserTrend", token, now=NOW) is None
    assert adviser.agreed("Unknown", "0123456789abcdef", now=NOW) is None
    made = datetime.fromisoformat(found["made"])
    assert adviser.VALID == 900 and adviser.agreed("AdviserTrend", found["token"], now=made + timedelta(seconds=900)) is None
    assert adviser.agreed("AdviserTrend", found["token"], now=made - timedelta(seconds=1)) is None
    assert adviser.agreed("AdviserTrend", found["token"], now=made + timedelta(seconds=899)) == found


def test_a_yes_does_not_reach_code_or_prices_that_changed_after_the_estimate(monkeypatch):
    found = waiting(monkeypatch)
    monkeypatch.setattr(evaluate, "_prepared", lambda strategy, data: ({}, (None, None, None), "v2", "p1"))
    assert adviser.agreed("AdviserTrend", found["token"], now=NOW) is None
    monkeypatch.setattr(evaluate, "_prepared", lambda strategy, data: ({}, (None, None, None), "v1", "p2"))
    assert adviser.agreed("AdviserTrend", found["token"], now=NOW) is None

    def gone(strategy, data):
        raise FileNotFoundError("No local OKX candles")

    monkeypatch.setattr(evaluate, "_prepared", gone)
    assert adviser.agreed("AdviserTrend", found["token"], now=NOW) is None
    monkeypatch.setattr(evaluate, "_prepared", lambda strategy, data: ({}, (None, None, None), "v1", "p1"))
    assert adviser.agreed("AdviserTrend", found["token"], now=NOW) == found


def test_a_cost_that_is_not_known_cannot_be_agreed_to(monkeypatch):
    found = waiting(monkeypatch, cost=None)
    assert adviser.agreed("AdviserTrend", found["token"], now=NOW) is None
    assert "the cost is not known: no price is written down for claude-opus-5-6" in adviser.told_cost(found)
    assert adviser.told_cost(found | {"cost": {"likely": 14.72, "most": 59.08}}) == "380 questions, 12 kept, 368 new, about 14.72 USD (at most 59.08)"


def test_only_a_gated_strategy_that_reads_the_adviser_has_an_estimate():
    with pytest.raises(ValueError, match="does not read the adviser"):
        adviser.estimate("AgentSlowTrend")
    with pytest.raises(ValueError, match="cannot be loaded"):
        adviser.estimate("NoSuchStrategy")
    assert not (paper.LOGS / "adviser-estimates.json").exists()


def test_the_estimate_counts_exactly_the_questions_the_measurement_then_asks(data, instruments, monkeypatch):  # noqa: F811
    invented_send = adviser.send  # the fixture's invented adviser, which objects to about half the questions
    monkeypatch.setattr(adviser, "send", lambda *_: pytest.fail("a question was sent that nobody agreed to"))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-not-a-real-key")
    stages = []
    found = adviser.estimate("AdviserTrend", data=data, say=stages.append)
    assert stages == ["candles", "count", "saved"] and found["questions"] == found["new"] > 0 and found["kept"] == 0
    assert found["model"] == "claude-opus-5-6" and found["per_question"] == adviser.per_question("claude-opus-5-6")
    assert found["cost"] == {"likely": round(0.0432 * found["new"], 2), "most": round(0.1632 * found["new"], 2)}
    first, cut, _ = evaluate._prepared("AdviserTrend", data)[1]
    assert found["period"] == {"first": first.isoformat(), "last": (cut - evaluate.HOUR).isoformat()}
    assert found["credential"] == "set" and "sk-ant" not in json.dumps(found) and len(found["token"]) == 16
    assert set(found) == {
        "strategy", "model", "made", "period", "questions", "kept", "new", "per_question", "cost", "installed",
        "credential", "version", "prices", "token",
    }  # fmt: skip
    assert adviser.counting is None and adviser.asked == 0 and incidents() == []
    assert json.loads((paper.LOGS / "adviser-estimates.json").read_text(encoding="utf-8")) == {"AdviserTrend": found}

    # Measured without a yes: nothing is sent, and what it measured is not called a result.
    unheard = compare.trial("AdviserTrend", data=data, instruments=instruments)
    assert unheard["train"]["trades"] == 0 and unheard["adviser"]["kept"] == unheard["adviser"]["new"] == 0
    assert unheard["adviser"]["unheard"] > 0 and compare.unasked(unheard)
    row = next(row for row in compare.table()["rows"] if row["strategy"] == "AdviserTrend")
    assert row["against"] == {"verdict": "adviser_not_asked"} and row["unasked"] and row["needs"] == ["adviser"]
    assert "AdviserTrend     the adviser was not asked: this is not a result" in compare.report(compare.table())

    # The yes, and the measurement it pays for. The gate asks only about a purchase nothing else stands against,
    # so it asks no question the estimate did not count, and never more of them.
    assert adviser.agreed("AdviserTrend", found["token"], data=data) == found
    sent = []
    monkeypatch.setattr(adviser, "send", lambda model, system, text: sent.append(text) or invented_send(model, system, text))
    monkeypatch.setattr(adviser, "budget", found["new"])
    monkeypatch.setattr(adviser, "told", set())
    heard = compare.trial("AdviserTrend", data=data, instruments=instruments)
    paid = len(sent)
    assert 0 < paid == len(set(sent)) <= found["new"] and heard["adviser"]["new"] == paid
    assert heard["adviser"]["unheard"] == 0 and heard["train"]["trades"] > 0 and not compare.unasked(heard)
    assert "the adviser was not heard: this run has asked" not in " ".join(incidents())
    row = next(row for row in compare.table()["rows"] if row["strategy"] == "AdviserTrend")
    assert row["against"] == {"verdict": "no_baseline"} and "unasked" not in row and row["trial"]["adviser"] == heard["adviser"]

    # Asked again, what was paid for is kept: the estimate says so, and a measurement without a yes is a result.
    again = adviser.estimate("AdviserTrend", data=data)
    assert (again["questions"], again["kept"], again["new"]) == (found["questions"], paid, found["questions"] - paid)
    assert again["token"] != found["token"]
    monkeypatch.setattr(adviser, "budget", 0)
    free = compare.trial("AdviserTrend", data=data, instruments=instruments)
    assert free["train"] == heard["train"] and free["adviser"]["new"] == free["adviser"]["unheard"] == 0 and len(sent) == paid


# --- The ranking -------------------------------------------------------------------------------------------


def test_zero_trades_of_an_adviser_that_was_not_asked_are_not_ranked_as_a_result(monkeypatch):
    names = [compare.BASELINE, "Ahead", "Few", "Unheard", "Before", "Heard", "Quiet"]
    monkeypatch.setattr(compare, "names", lambda: names)
    monkeypatch.setattr(gated, "ungated", lambda name: [])
    monkeypatch.setattr(gated, "needs", lambda name: {"adviser"} if name in names[3:] else {"funding"} if name == "Ahead" else set())
    monkeypatch.setattr(compare, "current", lambda name: "v")
    base = [1.0, -1.0] * 30
    ahead, none = [week + 0.5 for week in base], [0.0] * 60
    compare._save(
        {
            compare.BASELINE: trial(base),
            "Ahead": trial(ahead),
            "Few": trial(none, trades=0),  # reads no adviser: its zero trades are its own
            "Unheard": trial(none, trades=0) | {"adviser": {"kept": 0, "new": 0, "unheard": 41}},
            "Before": trial(none, trades=0),  # measured before the adviser was counted
            "Heard": trial(ahead) | {"adviser": {"kept": 30, "new": 8, "unheard": 0}},
            "Quiet": trial(none, trades=0) | {"adviser": {"kept": 0, "new": 0, "unheard": 0}},  # the rules proposed nothing
        }
    )
    found = compare.table("d")
    rows = {row["strategy"]: row for row in found["rows"]}
    for name in ("Unheard", "Before"):
        assert rows[name]["against"] == {"verdict": "adviser_not_asked"} and rows[name]["unasked"] is True
    assert rows["Heard"]["against"]["verdict"] == "beats" and rows["Quiet"]["against"]["verdict"] == "too_few"
    assert rows["Few"]["against"]["verdict"] == "too_few" and not any("unasked" in rows[name] for name in ("Few", "Heard", "Quiet", "Ahead"))
    assert rows["Ahead"]["needs"] == ["funding"] and rows["Few"]["needs"] == [] and rows["Unheard"]["needs"] == ["adviser"]
    assert rows["Heard"]["trial"]["adviser"] == {"kept": 30, "new": 8, "unheard": 0} and "adviser" not in rows["Ahead"]["trial"]
    told = compare.report(found).splitlines()
    for name in ("Unheard", "Before"):
        (line,) = [line for line in told if line.split()[0] == name]
        assert line.strip() == f"{name:16} the adviser was not asked: this is not a result".strip() and "trades" not in line
    assert any(line.split()[0] == "Few" and "0 trades" in line for line in told)

    # Every other strategy is said exactly as it would be without the adviser's mark.
    monkeypatch.setattr(gated, "needs", lambda name: set())
    plain = {row["strategy"]: row for row in compare.table("d")["rows"]}
    assert found["room"] == compare.table("d")["room"] and found["compared"] == 6
    for name in (compare.BASELINE, "Ahead", "Few", "Heard", "Quiet"):
        assert {key: value for key, value in rows[name].items() if key != "needs"} == {key: value for key, value in plain[name].items() if key != "needs"}
    assert plain["Unheard"]["against"]["verdict"] == "too_few" and "unasked" not in plain["Unheard"]


# --- The doors ---------------------------------------------------------------------------------------------


def measured(monkeypatch, capsys, *options) -> tuple[list, str]:
    """Runs the comparison's own command with an invented trial in place of the slow one."""
    seen = []

    def invented(name, say):
        seen.append((name, adviser.budget))
        return trial([0.0], trades=0) | {"adviser": {"kept": 0, "new": 0, "unheard": 37}}

    monkeypatch.setattr(compare, "trial", invented)
    monkeypatch.setattr(compare, "names", lambda: ["AdviserTrend"])
    monkeypatch.setattr(compare, "prices_now", lambda data=None: None)
    monkeypatch.setattr(sys, "argv", ["compare", "--strategy", "AdviserTrend", *options])
    assert compare.main() == 0
    return seen, capsys.readouterr().out


def test_a_measurement_pays_only_for_the_questions_its_command_agrees_to(monkeypatch, capsys):
    seen, said = measured(monkeypatch, capsys, "--agree-questions", "368")
    assert seen == [("AdviserTrend", 368)]
    # Without the word on the command, nothing is agreed to, whatever the window's environment or an earlier run left.
    monkeypatch.setattr(adviser, "budget", 500)
    seen, said = measured(monkeypatch, capsys)
    assert seen == [("AdviserTrend", 0)]
    assert "DONE AdviserTrend: 0 trades, +0.00 USDT in 1 s; the adviser: 0 kept answers used, 0 new ones paid for, 37 questions NOT asked: this is not a result" in said
    for wrong in ("-5", "many"):
        seen, _ = measured(monkeypatch, capsys, f"--agree-questions={wrong}")
        assert seen == [("AdviserTrend", 0)]


def test_studying_an_idea_takes_the_same_yes_on_its_command(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["evaluate", "--list", "--agree-questions", "12"])
    assert evaluate.main() == 0 and adviser.budget == 12
    monkeypatch.setattr(sys, "argv", ["evaluate", "--list"])
    assert evaluate.main() == 0 and adviser.budget == 0


def test_the_command_shows_the_count_and_the_cost_and_how_to_agree(monkeypatch, capsys):
    found = {"questions": 380, "kept": 12, "new": 368, "cost": {"likely": 14.72, "most": 59.08}, "model": "claude-opus-5-6", "installed": False}

    def estimate(name, say):
        for stage in ("candles", "count", "saved"):
            say(stage)
        return found

    monkeypatch.setattr(adviser, "estimate", estimate)
    monkeypatch.setattr(sys, "argv", ["adviser", "--estimate", "AdviserTrend"])
    assert adviser.main() == 0
    said = capsys.readouterr().out
    assert "Answers kept: 0" in said and "The anthropic package:" in said and "New questions agreed to for this window (OKX_AGENT_ADVISER_QUESTIONS): 0." in said
    wanted = [
        "STAGE AdviserTrend candles", "STAGE AdviserTrend count", "STAGE AdviserTrend saved",
        "DONE AdviserTrend: 380 questions, 12 kept, 368 new, about 14.72 USD (at most 59.08)",
    ]  # fmt: skip
    assert [line for line in said.splitlines() if line.startswith(("STAGE", "DONE"))] == wanted
    assert "--strategy AdviserTrend --agree-questions 368" in said and "requirements-adviser.txt" in said

    def refuse(name, say):
        raise ValueError("AgentSlowTrend does not read the adviser, so measuring it asks nothing")

    monkeypatch.setattr(adviser, "estimate", refuse)
    monkeypatch.setattr(sys, "argv", ["adviser", "--estimate", "AgentSlowTrend"])
    assert adviser.main() == 1 and "FAILED AgentSlowTrend: AgentSlowTrend does not read the adviser" in capsys.readouterr().out
    monkeypatch.setattr(sys, "argv", ["adviser", "--estimate"])
    assert adviser.main() == 1 and "STOPPED: --estimate needs the name of a strategy" in capsys.readouterr().out


def test_whether_the_library_is_there_is_found_out_without_loading_it(monkeypatch):
    monkeypatch.setitem(sys.modules, "anthropic", None)
    assert adviser.installed() is False
    monkeypatch.setattr(adviser.importlib.util, "find_spec", lambda name: object() if name == "anthropic" else None)
    assert adviser.installed() is True


def test_the_credential_is_only_said_to_be_there_or_not(monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(adviser.shutil, "which", lambda name: None)
    assert adviser._credential() == "not set"
    # With Anthropic's own program on this computer a sign-in may exist where this code does not look.
    monkeypatch.setattr(adviser.shutil, "which", lambda name: "C:/tools/ant.exe")
    assert adviser._credential() == "unknown"
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "not-a-real-token")
    assert adviser._credential() == "set"


def test_started_as_a_program_the_work_is_done_by_the_module_the_strategies_import():
    """`python -m okx_agent.adviser` once counted in a second copy of the module, and every estimate said 0 questions."""
    import subprocess
    import sys

    code = (
        "import runpy, sys; from okx_agent import adviser; adviser.main = lambda: 7; sys.argv = ['adviser'];"
        "runpy.run_module('okx_agent.adviser', run_name='__main__')"
    )
    assert subprocess.run([sys.executable, "-W", "ignore", "-c", code], capture_output=True, timeout=120).returncode == 7
