"""A language model heard as an adviser: it is asked one question and answers yes or no, with a sentence.

It can do nothing else. It proposes nothing, sizes nothing, places nothing, holds no key of the exchange and
never sees the journal or the account. What it is asked is written by the caller, from numbers Python computed.
Every answer is kept beside the journal, so that the same question is never paid for twice and a backtest
can be repeated. Where it cannot be reached it counts as not heard, and the caller decides what that means.

The model is reached through Anthropic's own library, which finds the credential by itself (ANTHROPIC_API_KEY
in the environment, or a sign-in made with `ant auth login`). No key is read, kept or printed here.
"""

import hashlib
import json
import os
import sqlite3
import sys
import time
import unicodedata
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime

from okx_agent import journal, safety


ANSWERS = journal.JOURNAL.parent / "advice.sqlite"
EFFORT = "medium"  # how hard the model thinks: its own default on Claude Opus 5.6, named so that it cannot drift
MOST = 600  # new questions one run may pay for; the studied period asks fewer than 400
QUIET = 600  # seconds without asking after the service failed, so that a dead line costs one wait and not hundreds
LONGEST = 200  # characters of a reason that are kept
WAIT = 60.0  # seconds one question may take
SCHEMA = {
    "type": "object",
    "properties": {"objects": {"type": "boolean"}, "reason": {"type": "string"}, "reason_ar": {"type": "string"}},
    "required": ["objects", "reason", "reason_ar"],
    "additionalProperties": False,
}

asked = 0  # new questions sent by this run
quiet_until = 0.0
told: set[str] = set()


@dataclass(frozen=True)
class Advice:
    objects: bool
    reason: str  # one plain sentence in English
    reason_ar: str  # the same in Arabic


class Unheard(Exception):
    """The adviser gave no usable answer. `service` is true when asking again soon would fail the same way."""

    def __init__(self, why: str, service: bool = False) -> None:
        super().__init__(why)
        self.service = service


def clean(text: object) -> str:
    """One line of plain words. Nothing in it can be taken for another part of a reason, or for markup."""
    # Marks written over a letter (Arabic vowel signs) are dropped, so they do not cut a word in two.
    letters = (letter for letter in str(text) if not unicodedata.category(letter).startswith("M"))
    kept = "".join(letter if letter.isalnum() or letter in " .,%()-+':،" else " " for letter in letters)
    return " ".join(kept.split())[:LONGEST].strip()


def send(model: str, system: str, question: str) -> dict:
    """The only place that reaches the model. Returns its answer as it came, with what it cost in tokens."""
    try:
        import anthropic  # here and not above: the project runs without it, and then the adviser is not heard
    except ImportError:
        raise Unheard("the anthropic package is not installed", service=True) from None
    try:
        response = anthropic.Anthropic(timeout=WAIT).messages.create(
            model=model,
            max_tokens=8000,  # thinking counts toward it, so far more than the short answer needs
            system=system,
            output_config={"effort": EFFORT, "format": {"type": "json_schema", "schema": SCHEMA}},
            messages=[{"role": "user", "content": question}],
        )
    except anthropic.APIConnectionError:
        raise Unheard("no connection to the model", service=True) from None
    except anthropic.APIStatusError as error:
        raise Unheard(f"the model's service answered {error.status_code}", service=True) from None
    except Exception as error:  # no credential, among others. Only its kind is kept: a message could quote a key.
        raise Unheard(f"the model could not be asked ({type(error).__name__})", service=True) from None
    if response.stop_reason != "end_turn":  # a refusal, a cut-off answer, or one that never fitted the schema
        raise Unheard(f"no usable answer ({response.stop_reason})")
    text = next((block.text for block in reversed(response.content) if block.type == "text"), "")
    try:
        answer = json.loads(text)
    except ValueError:
        raise Unheard("an answer that is not JSON") from None
    if not isinstance(answer, dict):
        raise Unheard("an answer of the wrong shape")
    return answer | {"input_tokens": response.usage.input_tokens, "output_tokens": response.usage.output_tokens}


def _answers() -> sqlite3.Connection:
    db = sqlite3.connect(ANSWERS)
    db.execute(
        "CREATE TABLE IF NOT EXISTS answers (key TEXT PRIMARY KEY, asked TEXT, model TEXT, question TEXT,"
        " objects INTEGER, reason TEXT, reason_ar TEXT, input_tokens INTEGER, output_tokens INTEGER)"
    )
    return db


def _silent(why: str) -> None:
    """Writes why the adviser was not heard into the journal, once for each cause."""
    if why not in told:
        told.add(why)
        journal.incident("adviser", f"the adviser was not heard: {why}")


def ask(model: str, system: str, question: str) -> Advice | None:
    """The adviser's answer to this exact question, from the kept answers when it was asked before. None: not heard."""
    global asked, quiet_until
    key = hashlib.sha256("\n".join((model, EFFORT, system, question)).encode()).hexdigest()
    with closing(_answers()) as db:
        kept = db.execute("SELECT objects, reason, reason_ar FROM answers WHERE key = ?", (key,)).fetchone()
    if kept:
        return Advice(bool(kept[0]), kept[1], kept[2])
    try:
        if time.monotonic() < quiet_until:
            raise Unheard("the service failed a moment ago, so it is not asked again yet")
        if asked >= MOST:
            raise Unheard(f"this run has already asked its {MOST} new questions")
        asked += 1
        answer = send(model, system, question)
        if type(answer.get("objects")) is not bool:
            raise Unheard("an answer of the wrong shape")
        advice = Advice(answer["objects"], clean(answer.get("reason", "")), clean(answer.get("reason_ar", "")))
        if not advice.reason:
            raise Unheard("an answer without a reason")
    except Unheard as error:
        if error.service:
            quiet_until = time.monotonic() + QUIET
        _silent(str(error))
        return None
    with closing(_answers()) as db, db:
        db.execute(
            "INSERT OR REPLACE INTO answers VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (key, datetime.now(UTC).isoformat(timespec="seconds"), model, question, int(advice.objects),
             advice.reason, advice.reason_ar, answer.get("input_tokens"), answer.get("output_tokens")),
        )  # fmt: skip
    return advice


def main() -> int:
    """Says what is kept and whether the model can be asked. With --try it asks one invented question, which costs a little."""
    with closing(_answers()) as db:
        count, objections, paid_in, paid_out = db.execute(
            "SELECT count(*), coalesce(sum(objects), 0), coalesce(sum(input_tokens), 0), coalesce(sum(output_tokens), 0) FROM answers"
        ).fetchone()
    print(f"Answers kept: {count}, of them objections: {objections}. Tokens paid for: {paid_in} in, {paid_out} out.")
    try:
        import anthropic  # noqa: F401
    except ImportError:
        print("The anthropic package: NOT installed.")
    else:
        print("The anthropic package: installed.")
    # Only whether it is there. Its value is never read.
    print(f"ANTHROPIC_API_KEY in this window: {'set' if os.environ.get('ANTHROPIC_API_KEY') else 'not set'}.")
    if "--try" not in sys.argv[1:]:
        return 0
    sys.path.append(str(safety.DEFAULT_CONFIG.parent / "strategies"))
    import AdviserTrend  # the question is the strategy's own, so that what is tried is what would be asked

    try:
        answer = send(AdviserTrend.MODEL, AdviserTrend.SYSTEM, AdviserTrend.question(AdviserTrend.EXAMPLE, "up, calm"))
    except Unheard as error:
        print(f"NOT HEARD: {error}.")
        return 1
    print(f"HEARD: objects={answer.get('objects')}. {clean(answer.get('reason', ''))} | {clean(answer.get('reason_ar', ''))}")
    print(f"       It cost {answer['input_tokens']} tokens in and {answer['output_tokens']} out. Nothing was kept.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
