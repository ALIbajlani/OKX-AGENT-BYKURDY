"""A language model heard as an adviser: it is asked one question and answers yes or no, with a sentence.

It can do nothing else. It proposes nothing, sizes nothing, places nothing, holds no key of the exchange and
never sees the journal or the account. What it is asked is written by the caller, from numbers Python computed.
Every answer is kept beside the journal, so that the same question is never paid for twice and a backtest
can be repeated. Where it cannot be reached it counts as not heard, and the caller decides what that means.

The model is reached through Anthropic's own library, which finds the credential by itself (ANTHROPIC_API_KEY
in the environment, or a sign-in made with `ant auth login`). No key is read, kept or printed here.

Every new question costs real money, so none is sent that the owner did not agree to. `estimate` counts
what a measurement would ask and what that would cost, `agreed` takes the owner's yes for it, once, and
`budget` is how many new questions this process may then pay for. Without a yes it is 0: kept answers
are still used, and everything else counts as not heard.
"""

import hashlib
import hmac
import importlib.util
import json
import os
import secrets
import shutil
import sqlite3
import sys
import time
import unicodedata
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from okx_agent import journal, safety


ANSWERS = journal.JOURNAL.parent / "advice.sqlite"
EFFORT = "medium"  # how hard the model thinks: its own default on Claude Opus 5.6, named so that it cannot drift
MOST = 600  # new questions one run may pay for. The studied period asks more: its measurement fills over several runs, each with its own yes
QUIET = 600  # seconds without asking after the service failed, so that a dead line costs one wait and not hundreds
LONGEST = 200  # characters of a reason that are kept
WAIT = 60.0  # seconds one question may take
SCHEMA = {
    "type": "object",
    "properties": {"objects": {"type": "boolean"}, "reason": {"type": "string"}, "reason_ar": {"type": "string"}},
    "required": ["objects", "reason", "reason_ar"],
    "additionalProperties": False,
}

MAX_TOKENS = 8000  # what one answer may use at most. Thinking counts toward it, so far more than the short answer needs
# USD for a million tokens in and a million out. Anthropic's published first-party price as of 2026-12-10.
# An assumption: it must be checked whenever the model or the price changes. A model that is not here has
# no price, and then no cost can be shown or agreed to.
PRICES = {"claude-opus-5-6": (4.00, 20.00)}
# Tokens of one question while too few answers are kept to take their average. Both are assumptions:
# the question is about 800 tokens with its instructions, and thinking is billed as output.
ASSUMED_IN, ASSUMED_OUT = 800, 2000
ENOUGH = 20  # kept answers with their tokens, from which the average of this computer's own questions is taken
ESTIMATES = "adviser-estimates.json"  # in paper.LOGS: what a measurement would cost, by strategy, until it is agreed to
VALID = 900  # seconds an estimate may be agreed to
BUDGET = "OKX_AGENT_ADVISER_QUESTIONS"  # the environment variable that carries the owner's yes into a process


def questions(text: object) -> int:
    """How many new questions a text allows: a whole number from 0 up. Anything else allows none."""
    text = str(text or "").strip()
    return int(text) if text.isascii() and text.isdigit() else 0


asked = 0  # new questions sent by this run
quiet_until = 0.0
told: set[str] = set()
# New questions this process may pay for. Nobody agreed to anything unless it is said: a question costs money.
budget: int = questions(os.environ.get(BUDGET))
tally = {"kept": 0, "new": 0, "unheard": 0}  # kept answers used, new answers paid for, times the adviser was not heard
# While this is a set nothing is sent and nothing is written: the questions that are not kept are only collected.
counting: set | None = None
_seen: dict[str, tuple[str, bool]] = {}  # while counting: every question met, with its model and whether it is kept


def installed() -> bool:
    """Whether Anthropic's library is on this computer. It is not loaded to find out."""
    try:
        return importlib.util.find_spec("anthropic") is not None
    except (ImportError, ValueError):  # a module without a description of itself is there all the same
        return sys.modules.get("anthropic") is not None


def recount() -> None:
    """Begins the tally again. What this run has already paid for still counts against what was agreed to."""
    tally.update(kept=0, new=0, unheard=0)


def reset() -> None:
    """As if this process had asked nothing yet. For tests: a run that forgot what it spent could spend it twice."""
    global asked
    asked = 0
    recount()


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
            max_tokens=MAX_TOKENS,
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
    if kept:  # always free, and always used
        tally["kept"] += 1
        if counting is not None:
            _seen[key] = (model, True)
        return Advice(bool(kept[0]), kept[1], kept[2])
    if counting is not None:
        counting.add(key)
        _seen[key] = (model, False)
        return None
    try:
        if time.monotonic() < quiet_until:
            raise Unheard("the service failed a moment ago, so it is not asked again yet")
        # A question that was not agreed to is never sent. Neither refusal is a failure of the service.
        if not isinstance(budget, int) or budget <= 0:
            raise Unheard("the cost of asking was not agreed to")
        if asked >= budget:
            raise Unheard(f"this run has asked the {budget} questions that were agreed to")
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
        tally["unheard"] += 1
        return None
    tally["new"] += 1
    with closing(_answers()) as db, db:
        db.execute(
            "INSERT OR REPLACE INTO answers VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (key, datetime.now(UTC).isoformat(timespec="seconds"), model, question, int(advice.objects),
             advice.reason, advice.reason_ar, answer.get("input_tokens"), answer.get("output_tokens")),
        )  # fmt: skip
    return advice


def per_question(model: str) -> dict | None:
    """What one new question to this model costs: as the kept answers say, or as assumed. None: its price is not known."""
    price = PRICES.get(model)
    if price is None:
        return None
    with closing(_answers()) as db:
        count, tokens_in, tokens_out = db.execute(
            "SELECT count(*), avg(input_tokens), avg(output_tokens) FROM answers"
            " WHERE model = ? AND input_tokens IS NOT NULL AND output_tokens IS NOT NULL",
            (model,),
        ).fetchone()
    if count >= ENOUGH:
        tokens_in, tokens_out, basis = round(tokens_in), round(tokens_out), "kept answers"
    else:
        tokens_in, tokens_out, basis = ASSUMED_IN, ASSUMED_OUT, "assumed"

    def usd(out: int) -> float:
        return round((tokens_in * price[0] + out * price[1]) / 1_000_000, 6)

    # The most: an answer that used everything `send` allows it.
    return {"in": tokens_in, "out": tokens_out, "basis": basis, "likely": usd(tokens_out), "most": usd(MAX_TOKENS)}


def _credential() -> str:
    """Whether a credential can be seen. Only that: no value is read, kept or printed."""
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return "set"
    # A sign-in made with `ant auth login` lies where this code does not look.
    return "unknown" if shutil.which("ant") else "not set"


def _estimates() -> Path:
    from okx_agent import paper  # here and not above: paper loads the whole engine

    return paper.LOGS / ESTIMATES


def _saved() -> dict:
    """The estimates that wait for a yes. A file that cannot be read holds none."""
    try:
        found = json.loads(_estimates().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def _save(estimates: dict) -> None:
    file = _estimates()
    file.parent.mkdir(parents=True, exist_ok=True)
    part = file.with_suffix(".part")
    part.write_text(json.dumps(estimates, indent=1, sort_keys=True, allow_nan=False), encoding="utf-8")
    os.replace(part, file)


def estimate(strategy: str, *, data: Path | None = None, say=lambda stage: None) -> dict:
    """What measuring a strategy on the studied period would ask, and cost. Nothing is sent and nothing is bought.

    Its analysts are asked hour by hour exactly as the gate asks them in a trial, while the adviser only
    collects the questions. The result is kept until the owner agrees to it, once.
    """
    global counting
    from okx_agent import evaluate, gated  # here and not above: both are loaded by what loads this module
    from okx_agent.analyst import WINDOW

    reasons = gated.ungated(strategy)
    if reasons:
        raise ValueError("; ".join(reasons))
    if "adviser" not in gated.needs(strategy):
        raise ValueError(f"{strategy} does not read the adviser, so measuring it asks nothing")
    loaded = sys.modules[strategy]  # the file as it stands now: `needs` has just loaded it
    say("candles")
    candles, (first, cut, _), code, prices = evaluate._prepared(strategy, data)
    last = cut - evaluate.HOUR
    say("count")
    before, counting = counting, set()
    _seen.clear()
    try:
        for make in getattr(loaded, strategy).analysts:
            analyst = make()
            for pair, frame in candles.items():
                # Freqtrade hands the gate the candles up to the end of the period it was given, that hour included.
                for end in range(1, int((frame["date"] <= last + evaluate.HOUR).sum()) + 1):
                    analyst.propose(pair, frame.iloc[max(0, end - WINDOW) : end])
        seen = dict(_seen)
    finally:
        counting = before
        _seen.clear()
    new: dict[str, int] = {}
    for model, kept in seen.values():
        new[model] = new.get(model, 0) + (not kept)
    costs = {model: per_question(model) for model in new}
    models = sorted(new) or [str(getattr(loaded, "MODEL", ""))]
    # A model without a price leaves the whole cost unknown, and an unknown cost cannot be agreed to.
    cost = None
    if all(costs.values()):
        cost = {key: round(sum(costs[model][key] * count for model, count in new.items()), 2) for key in ("likely", "most")}
    found = {
        "strategy": strategy,
        "model": ", ".join(models),
        "made": datetime.now(UTC).isoformat(timespec="seconds"),
        "period": {"first": first.isoformat(), "last": last.isoformat()},
        "questions": len(seen),
        "kept": len(seen) - sum(new.values()),
        "new": sum(new.values()),
        "per_question": per_question(models[0]) if len(models) == 1 else None,
        "cost": cost,
        "installed": installed(),
        "credential": _credential(),
        "version": code,
        "prices": prices,
        "token": secrets.token_hex(8),
    }
    _save(_saved() | {strategy: found})
    say("saved")
    return found


def agreed(strategy: str, token: str, *, now: datetime | None = None, data: Path | None = None) -> dict | None:
    """The estimate the owner said yes to, when the yes still fits. It is taken away, so a yes counts for one measurement."""
    from okx_agent import evaluate

    estimates = _saved()
    found = estimates.get(strategy)
    try:
        if not found or not token or not hmac.compare_digest(str(found["token"]), str(token)) or found["cost"] is None:
            return None
        age = ((now or datetime.now(UTC)) - datetime.fromisoformat(found["made"])).total_seconds()
        if not 0 <= age < VALID:
            return None
        # What was agreed to is the cost of this code on these prices. Either may have changed since.
        _, _, code, prices = evaluate._prepared(strategy, data)
        if (code, prices) != (found["version"], found["prices"]):
            return None
    except (KeyError, TypeError, ValueError, OSError):
        return None  # an estimate that cannot be read, or whose strategy or candles are gone, is no yes
    _save({name: kept for name, kept in estimates.items() if name != strategy})
    return found


def told_cost(found: dict) -> str:
    """One line for the owner: how many questions, and what they would cost."""
    counted = f"{found['questions']} questions, {found['kept']} kept, {found['new']} new"
    if found["cost"] is None:
        return f"{counted}, the cost is not known: no price is written down for {found['model'] or 'its model'}"
    return f"{counted}, about {found['cost']['likely']:.2f} USD (at most {found['cost']['most']:.2f})"


def _estimated(options: list[str]) -> int:
    """`--estimate <Strategy>`: counts and prices the questions of one measurement, and says how to agree."""
    if not options or options[0].startswith("-"):
        print("STOPPED: --estimate needs the name of a strategy")
        return 1
    name = options[0]
    try:
        found = estimate(name, say=lambda stage: print(f"STAGE {name} {stage}", flush=True))
    except (FileNotFoundError, ValueError) as error:
        print(f"FAILED {name}: {error}", flush=True)
        return 1
    print(f"DONE {name}: {told_cost(found)}", flush=True)
    if not found["installed"]:
        print("The anthropic package is not installed, so no new question can be asked yet: see requirements-adviser.txt.")
    if found["cost"] is None:
        print("A cost that is not known cannot be agreed to. Write the model's price into PRICES in okx_agent/adviser.py first.")
    elif found["new"]:
        if found["new"] > MOST:
            # Said before the yes: the money of one run would buy a measurement in which most purchases were refused unheard.
            print(
                f"One run pays for at most {MOST} new questions (MOST), so one measurement cannot ask all {found['new']}:"
                " the rest would count as not heard, and its result would not be whole."
            )
        print(
            "To measure it and pay for these questions, within 15 minutes:"
            f"  .venv\\Scripts\\python.exe -m okx_agent.compare --strategy {name} --agree-questions {found['new']}"
        )
    else:
        print("Every question is already answered: measuring it costs nothing.")
    return 0


def main() -> int:
    """Says what is kept and whether the model can be asked. With --estimate it counts what a measurement would
    ask, which costs nothing. With --try it asks one invented question, which costs a little."""
    with closing(_answers()) as db:
        count, objections, paid_in, paid_out = db.execute(
            "SELECT count(*), coalesce(sum(objects), 0), coalesce(sum(input_tokens), 0), coalesce(sum(output_tokens), 0) FROM answers"
        ).fetchone()
    print(f"Answers kept: {count}, of them objections: {objections}. Tokens paid for: {paid_in} in, {paid_out} out.")
    print(f"The anthropic package: {'installed' if installed() else 'NOT installed'}.")
    # Only whether it is there. Its value is never read.
    print(f"ANTHROPIC_API_KEY in this window: {'set' if os.environ.get('ANTHROPIC_API_KEY') else 'not set'}.")
    print(f"New questions agreed to for this window ({BUDGET}): {budget}.")
    options = sys.argv[1:]
    if "--estimate" in options:
        return _estimated(options[options.index("--estimate") + 1 :])
    if "--try" not in options:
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
    # Started as a program, this file is a second copy of the module the strategies import. The count of an
    # estimate lives in that module, so the work is handed to it: here every estimate would find no question.
    from okx_agent import adviser as _module

    sys.exit(_module.main())
