"""The language model as an adviser that may only object. No test asks a real model: every answer here is invented."""

import dataclasses
import hashlib
import json
import sqlite3
import sys
import types
from contextlib import closing
from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
import pytest
from freqtrade.data.history import get_datahandler
from freqtrade.enums import CandleType
from test_backtest import instruments  # noqa: F401
from test_funding import candles, gate
from test_new_generation import invented

from okx_agent import adviser, backtest, journal, lookahead, safety
from okx_agent.adviser import Advice, Unheard
from okx_agent.adviser import send as real_send  # conftest puts a refusal in its place for every test
from okx_agent.analyst import WINDOW, Proposal
from okx_agent.risk import Limits


sys.path.append(str(safety.DEFAULT_CONFIG.parent / "strategies"))
import AdviserTrend  # noqa: E402
from AdviserTrend import AdviserTrendAnalyst, decide, picture, question  # noqa: E402
from AgentSlowTrend import SlowTrendAnalyst  # noqa: E402


CANDLE = datetime(2026, 3, 1, 11, tzinfo=UTC)
BUY = Proposal("BTC/USDT", CANDLE, "buy", 1.0, "price above EMA200; a new week high", {"close": 100.0})
SEEN = {"change_1d_pct": 3.1}
YES = {"objects": True, "reason": "The last day's range is twice the usual one.", "reason_ar": "مدى اليوم الأخير ضعف المعتاد.", "input_tokens": 500, "output_tokens": 90}
NO = YES | {"objects": False, "reason": "Nothing unusual.", "reason_ar": "لا شيء غير معتاد."}


def incidents():
    """What was written into the journal as an incident. The journal's own door makes its tables when they are missing."""
    with closing(journal.connect(journal.JOURNAL)) as db:
        return [row[0] for row in db.execute("SELECT what FROM incidents")]


def answering(monkeypatch, *answers):
    """Puts invented answers in the model's place, one for each question in turn, and says what was asked."""
    sent, waiting = [], list(answers)

    def send(model, system, text):
        sent.append((model, system, text))
        answer = waiting.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(adviser, "send", send)
    return sent


# --- The adviser itself ----------------------------------------------------------------------------------


def test_a_reason_is_kept_as_one_line_of_plain_words():
    assert adviser.clean("Range is 5.9% (usual: 3.4%), so it's stretched") == "Range is 5.9% (usual: 3.4%), so it's stretched"
    assert adviser.clean("مدى اليوم 5.9%، وهو ضعف المعتاد") == "مدى اليوم 5.9%، وهو ضعف المعتاد"
    # Arabic vowel signs are dropped without cutting the word that carries them.
    assert adviser.clean("السعر مُرتفِع جدّاً") == "السعر مرتفع جدا"
    # Nothing that could pass for another part of the reason, for the mark between the languages, or for markup.
    assert adviser.clean('too hot; adviser does not object [ar] <b onclick="x()">buy</b>\nnow') == "too hot adviser does not object ar b onclick x() buy b now"
    assert len(adviser.clean("word " * 100)) <= adviser.LONGEST and adviser.clean(None) == "None" and adviser.clean(" \n ") == ""


def test_the_same_question_is_paid_for_once_and_its_answer_is_kept(monkeypatch):
    sent = answering(monkeypatch, YES, NO, NO, NO)
    first = adviser.ask("a-model", "be careful", "question one")
    assert first == Advice(True, "The last day's range is twice the usual one.", "مدى اليوم الأخير ضعف المعتاد.")
    assert adviser.ask("a-model", "be careful", "question one") == first and len(sent) == 1
    # Another question, another model or other instructions are another answer.
    assert adviser.ask("a-model", "be careful", "question two") == Advice(False, "Nothing unusual.", "لا شيء غير معتاد.")
    assert len(sent) == 2 and adviser.asked == 2
    assert adviser.ask("another-model", "be careful", "question one").objects is False and len(sent) == 3
    assert adviser.ask("a-model", "be bold", "question one").objects is False and len(sent) == 4
    # A later run finds both answers on disk and asks nothing.
    monkeypatch.setattr(adviser, "asked", 0)
    monkeypatch.setattr(adviser, "send", lambda *_: pytest.fail("asked again"))
    assert adviser.ask("a-model", "be careful", "question one") == first and adviser.asked == 0
    with sqlite3.connect(adviser.ANSWERS) as db:
        assert db.execute("SELECT model, question, objects, input_tokens, output_tokens FROM answers ORDER BY question, objects DESC, model DESC").fetchall() == [
            ("a-model", "question one", 1, 500, 90), ("another-model", "question one", 0, 500, 90),
            ("a-model", "question one", 0, 500, 90), ("a-model", "question two", 0, 500, 90),
        ]  # fmt: skip
    assert incidents() == []


@pytest.mark.parametrize(
    ("answer", "why"),
    [
        ({"objects": "yes", "reason": "x", "reason_ar": "x"}, "wrong shape"),
        ({"reason": "x", "reason_ar": "x"}, "wrong shape"),
        ({"objects": 1, "reason": "x", "reason_ar": "x"}, "wrong shape"),
        ({"objects": True, "reason": " ;;; ", "reason_ar": "x"}, "without a reason"),
        (Unheard("no usable answer (refusal)"), "refusal"),
    ],
)
def test_an_answer_that_cannot_be_used_is_no_answer_and_is_not_kept(monkeypatch, answer, why):
    sent = answering(monkeypatch, answer, answer, NO)
    assert adviser.ask("m", "s", "q") is None and adviser.ask("m", "s", "q") is None
    # The cause is written into the journal once, and the next question is still asked: this one failed alone.
    assert len(incidents()) == 1 and why in incidents()[0] and incidents()[0].startswith("the adviser was not heard: ")
    assert adviser.ask("m", "s", "another") == Advice(False, "Nothing unusual.", "لا شيء غير معتاد.") and len(sent) == 3
    with sqlite3.connect(adviser.ANSWERS) as db:
        assert db.execute("SELECT question FROM answers").fetchall() == [("another",)]


def test_a_service_that_failed_is_left_alone_for_a_while(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(adviser.time, "monotonic", lambda: clock[0])
    sent = answering(monkeypatch, Unheard("no connection to the model", service=True), NO)
    assert adviser.ask("m", "s", "one") is None
    # Hundreds of questions of one backtest would each wait for a dead line: they are not sent at all.
    assert adviser.ask("m", "s", "two") is None and adviser.ask("m", "s", "three") is None and len(sent) == 1
    assert sorted(incidents()) == [
        "the adviser was not heard: no connection to the model",
        "the adviser was not heard: the service failed a moment ago, so it is not asked again yet",
    ]
    clock[0] += adviser.QUIET
    assert adviser.ask("m", "s", "two") == Advice(False, "Nothing unusual.", "لا شيء غير معتاد.") and len(sent) == 2


def test_one_run_pays_for_a_limited_number_of_new_questions(monkeypatch):
    monkeypatch.setattr(adviser, "MOST", 2)
    sent = answering(monkeypatch, NO, NO, NO)
    assert [adviser.ask("m", "s", f"q{n}") is None for n in range(4)] == [False, False, True, True] and len(sent) == 2
    assert incidents() == ["the adviser was not heard: this run has already asked its 2 new questions"]
    # What is already kept is still answered.
    assert adviser.ask("m", "s", "q0") is not None


# --- Reaching the model, with an invented library in the real one's place ----------------------------------


class Status(Exception):
    status_code = 529


class Connection(Exception):
    pass


def library(monkeypatch, reply=None, error=None):
    """An invented `anthropic` that records how it was called."""
    calls = []

    class Messages:
        def create(self, **request):
            calls.append(request)
            if error:
                raise error
            return reply

    class Anthropic:
        def __init__(self, **settings):
            calls.append(settings)
            self.messages = Messages()

    module = types.ModuleType("anthropic")
    module.Anthropic, module.APIStatusError, module.APIConnectionError = Anthropic, Status, Connection
    monkeypatch.setitem(sys.modules, "anthropic", module)
    return calls


def reply(text, stop="end_turn"):
    blocks = [types.SimpleNamespace(type="thinking", thinking=""), types.SimpleNamespace(type="text", text=text)]
    return types.SimpleNamespace(stop_reason=stop, content=blocks, usage=types.SimpleNamespace(input_tokens=640, output_tokens=210))


def test_the_model_is_asked_for_an_answer_of_a_fixed_shape_and_nothing_else(monkeypatch):
    calls = library(monkeypatch, reply('{"objects": true, "reason": "r", "reason_ar": "s"}'))
    assert real_send("claude-opus-5-6", "the instructions", "the question") == {
        "objects": True, "reason": "r", "reason_ar": "s", "input_tokens": 640, "output_tokens": 210,
    }  # fmt: skip
    settings, request = calls
    assert settings == {"timeout": adviser.WAIT}  # no key is handed over: the library finds the credential itself
    assert request["model"] == "claude-opus-5-6" and request["system"] == "the instructions"
    assert request["messages"] == [{"role": "user", "content": "the question"}]
    assert request["output_config"] == {"effort": "medium", "format": {"type": "json_schema", "schema": adviser.SCHEMA}}
    # No tools, so it can call nothing; and none of the settings this model refuses.
    assert set(request) == {"model", "max_tokens", "system", "output_config", "messages"}
    assert adviser.SCHEMA["additionalProperties"] is False and set(adviser.SCHEMA["required"]) == {"objects", "reason", "reason_ar"}


@pytest.mark.parametrize(
    ("made", "why", "service"),
    [
        ({"reply": reply("{}", "refusal")}, r"no usable answer \(refusal\)", False),
        ({"reply": reply('{"objects": tr', "max_tokens")}, r"no usable answer \(max_tokens\)", False),
        ({"reply": reply("", "schema_enforcement_failed")}, "schema_enforcement_failed", False),
        ({"reply": reply("I think it is fine")}, "not JSON", False),
        ({"reply": reply("[true]")}, "wrong shape", False),
        ({"error": Status()}, "service answered 529", True),
        ({"error": Connection()}, "no connection", True),
        ({"error": RuntimeError("the key sk-ant-123 was rejected")}, r"could not be asked \(RuntimeError\)", True),
    ],
)
def test_whatever_goes_wrong_with_the_model_is_one_kind_of_silence(monkeypatch, made, why, service):
    library(monkeypatch, **made)
    with pytest.raises(Unheard, match=why) as caught:
        real_send("m", "s", "q")
    # Nothing of an error's own words is passed on: they could quote a credential.
    assert caught.value.service is service and "sk-ant" not in str(caught.value)


def test_without_the_library_the_adviser_is_not_heard_and_nothing_breaks(monkeypatch):
    monkeypatch.setitem(sys.modules, "anthropic", None)
    with pytest.raises(Unheard, match="not installed") as caught:
        real_send("m", "s", "q")
    assert caught.value.service


# --- What the analyst makes of the adviser -----------------------------------------------------------------


def test_an_objection_against_a_technical_buy_is_a_conflict_the_gate_refuses():
    found = decide(BUY, Advice(True, "The range is twice the usual one.", "المدى ضعف المعتاد."), SEEN)
    assert (found.action, found.confidence, found.pair, found.candle) == ("buy", 0.5, "BTC/USDT", CANDLE)
    assert found.reason == (
        "price above EMA200; a new week high; adviser was heard;"
        " adviser objects: The range is twice the usual one. [ar] المدى ضعف المعتاد."
    )
    assert found.evidence == {"close": 100.0, "change_1d_pct": 3.1, "adviser_objects": 1.0}
    refused = gate(found)
    assert not refused.approved and refused.reasons == ("confidence too low",)
    # The technical proposal itself was fine, and stays as it was.
    assert gate(BUY).approved and BUY.confidence == 1.0 and BUY.evidence == {"close": 100.0}


def test_no_objection_leaves_the_purchase_as_it_was_and_says_so():
    found = decide(BUY, Advice(False, "Nothing unusual.", "لا شيء غير معتاد."), SEEN)
    assert (found.action, found.confidence) == ("buy", 1.0) and gate(found).approved
    assert found.reason.endswith("adviser was heard; adviser does not object; adviser says: Nothing unusual. [ar] لا شيء غير معتاد.")
    assert found.evidence["adviser_objects"] == 0.0
    # The adviser can only lower the confidence the technical analyst had.
    assert decide(dataclasses.replace(BUY, confidence=0.6), Advice(False, "x", "x"), SEEN).confidence == 0.6


def test_an_adviser_that_is_not_heard_buys_nothing():
    found = decide(BUY, None, SEEN)
    assert (found.action, found.confidence) == ("buy", 0.0) and found.reason.endswith("a new week high; adviser: not heard")
    assert "adviser_objects" not in found.evidence and found.evidence["change_1d_pct"] == 3.1 and not gate(found).approved


def test_the_adviser_is_shown_shares_and_ratios_and_never_a_coin_a_date_or_a_price():
    rising = candles(1000 + np.arange(500) * 0.5)
    seen = picture(rising)
    assert list(seen) == list(AdviserTrend.SHOWN) and all(type(value) is float and np.isfinite(value) for value in seen.values())
    assert seen["change_1d_pct"] == pytest.approx(100 * (1249.5 / 1237.5 - 1), abs=0.01) and seen["hours_up_of_24"] == 24.0
    assert seen["volume_vs_day"] == 1.0 and seen["day_volume_vs_usual"] == 1.0 and seen["above_week_high_pct"] > 0
    # Two decimals and no more: finer numbers would let a price be worked back out.
    assert all(value == round(value, 2) for value in seen.values()) and seen["above_average_pct"] != round(seen["above_average_pct"], 1)
    # Only the analyst's own window is read: a wild past before it changes nothing.
    assert picture(candles(np.concatenate([np.full(300, 5000.0), rising["close"]]))) == seen
    # The same market at a thousand times the price, four years later, under another name: the very same question.
    other = rising.assign(date=rising["date"] + pd.Timedelta(days=1461), volume=rising["volume"] * 7)
    other[["open", "high", "low", "close"]] *= 1000
    assert picture(other) == seen
    asked = question(seen, "up, calm")
    assert asked.count("\n") == len(AdviserTrend.SHOWN) + 2 and "state of the market: up, calm" in asked
    for secret in ("BTC", "USDT", "2026", "1249", "1,249", "candle"):
        assert secret not in asked + AdviserTrend.SYSTEM
    # Candles that come later change nothing of what was shown.
    assert picture(rising.iloc[:450]) == picture(candles(1000 + np.arange(450) * 0.5))
    # The example used to try the connection has every number the question asks for.
    assert question(AdviserTrend.EXAMPLE, "up, calm").count("\n") == asked.count("\n")


def test_the_adviser_never_proposes_a_purchase_and_never_stops_a_sale(monkeypatch):
    rising = candles(1000 + np.arange(500) * 0.5)
    sent = answering(monkeypatch, YES)
    analyst, technical = AdviserTrendAnalyst(), SlowTrendAnalyst()
    assert analyst.name == "adviser-trend-v1"
    # The technical analyst buys here; with an objection the same hour is proposed at half the confidence.
    assert technical.propose("BTC/USDT", rising).confidence == 1.0
    found = analyst.propose("BTC/USDT", rising)
    assert (found.action, found.confidence) == ("buy", 0.5) and "high168" in found.evidence and "rsi14" in found.evidence
    assert [part.name for part in dataclasses.fields(found)] == ["pair", "candle", "action", "confidence", "reason", "evidence"]
    assert all(type(value) is float for value in found.evidence.values())
    model, system, asked = sent[0]
    assert (model, system) == ("claude-opus-5-6", AdviserTrend.SYSTEM) and asked == question(picture(rising), "up, calm")
    # Waiting and leaving are passed on untouched, and cost no question.
    fallen = candles(np.append(rising["close"], rising["close"].iloc[-48] - 1))
    paused = candles(np.append(rising["close"], rising["close"].iloc[-1] - 2))
    short = rising.iloc[: WINDOW - 1]
    for frame in (fallen, paused, short):
        assert analyst.propose("ETH/USDT", frame) == technical.propose("ETH/USDT", frame)
    assert analyst.propose("ETH/USDT", fallen).action == "sell" and len(sent) == 1
    # The same hour of another coin with the same picture is the same question, already answered.
    assert analyst.propose("ETH/USDT", rising).confidence == 0.5 and len(sent) == 1


@pytest.fixture
def data(tmp_path, monkeypatch):
    folder = tmp_path / "okx"
    folder.mkdir()
    for pair in Limits.pairs:
        get_datahandler(folder, "feather").ohlcv_store(pair, "1h", invented(), CandleType.SPOT)

    def send(model, system, text):
        # An invented adviser that objects to about half the questions, always the same ones.
        objects = hashlib.sha256(text.encode()).digest()[0] % 2 == 0
        return {"objects": objects, "reason": "An invented reason.", "reason_ar": "سبب مخترع.", "input_tokens": 1, "output_tokens": 1}

    monkeypatch.setattr(adviser, "send", send)
    return folder


def test_its_trades_pass_the_risk_gate_and_the_journal_says_what_the_adviser_did(data, instruments):  # noqa: F811
    options = ["--strategy", "AdviserTrend", "--datadir", str(data), "--export", "none", "--cache", "none"]
    trades = backtest.run(options, instruments).all_bt_content["AdviserTrend"]["results"]
    db = sqlite3.connect(journal.JOURNAL)
    db.row_factory = sqlite3.Row
    rows = db.execute("SELECT * FROM decisions").fetchall()
    db.close()
    approved = [row for row in rows if row["approved"]]
    assert len(trades) == len(approved) > 0 and {row["analyst"] for row in rows} == {"adviser-trend-v1"}
    assert set(trades["enter_tag"]) == {"adviser-trend-v1"} and trades["stake_amount"].max() <= Limits.max_stake + 1e-9
    assert all(row["confidence"] == 1.0 and "adviser does not object; adviser says: An invented reason. [ar] سبب مخترع." in row["reason"] for row in approved)
    # What the adviser took away is in the journal too, with its sentence in both languages and what it was shown.
    refused = [row for row in rows if "adviser objects: An invented reason. [ar] سبب مخترع." in row["reason"]]
    assert refused and all(row["confidence"] == 0.5 and "confidence too low" in row["risk_reasons"] for row in refused)
    assert all('"adviser_objects"' in row["evidence"] and '"high168"' in row["evidence"] and '"rsi14"' in row["evidence"] for row in rows)
    assert all(json.loads(row["evidence"])["adviser_objects"] == (0.5 == row["confidence"]) for row in rows)
    assert incidents() == []


def test_without_an_adviser_it_buys_nothing_and_the_journal_says_why(data, instruments, monkeypatch):  # noqa: F811
    monkeypatch.setattr(adviser, "send", real_send)
    monkeypatch.setitem(sys.modules, "anthropic", None)
    options = ["--strategy", "AdviserTrend", "--datadir", str(data), "--export", "none", "--cache", "none"]
    trades = backtest.run(options, instruments).all_bt_content["AdviserTrend"]["results"]
    with sqlite3.connect(journal.JOURNAL) as db:
        rows = db.execute("SELECT approved, confidence, reason FROM decisions").fetchall()
    assert len(trades) == 0 and rows and all(row == (0, 0.0, row[2]) and row[2].endswith("adviser: not heard") for row in rows)
    assert "the adviser was not heard: the anthropic package is not installed" in incidents()


def test_it_does_not_look_ahead(data, instruments):  # noqa: F811
    found = lookahead.check("AdviserTrend", days=45, trades=4, data=data, instruments=instruments)
    assert found["enough"] and not found["looks_ahead"], found
    assert found["changed"] == {"entries": 0, "exits": 0, "columns": []}


def test_the_report_says_what_is_kept_and_never_shows_a_key(monkeypatch, capsys):
    answering(monkeypatch, YES, NO)
    adviser.ask("m", "s", "one"), adviser.ask("m", "s", "two")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-not-a-real-key")
    monkeypatch.setattr(sys, "argv", ["adviser"])
    assert adviser.main() == 0
    said = capsys.readouterr().out
    assert "Answers kept: 2, of them objections: 1. Tokens paid for: 1000 in, 180 out." in said
    assert "ANTHROPIC_API_KEY in this window: set." in said and "sk-ant" not in said
    # Trying the connection asks the strategy's own question about an invented hour, and keeps nothing.
    library(monkeypatch, reply('{"objects": false, "reason": "Fine; really.", "reason_ar": "جيد"}'))
    monkeypatch.setattr(adviser, "send", real_send)
    monkeypatch.setattr(sys, "argv", ["adviser", "--try"])
    assert adviser.main() == 0
    said = capsys.readouterr().out
    assert "HEARD: objects=False. Fine really. | جيد" in said and "640 tokens in and 210 out" in said
    monkeypatch.setitem(sys.modules, "anthropic", None)
    assert adviser.main() == 1 and "NOT HEARD: the anthropic package is not installed." in capsys.readouterr().out
    with sqlite3.connect(adviser.ANSWERS) as db:
        assert db.execute("SELECT count(*) FROM answers").fetchone() == (2,)
