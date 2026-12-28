"""A new pair may join only if the line between the studied and the kept-aside period stays where it is. Invented prices."""

import sys

import pandas as pd
import pytest
from freqtrade.data.history import get_datahandler
from freqtrade.enums import CandleType
from test_new_generation import invented

from okx_agent import evaluate, join
from okx_agent.risk import Limits


HOUR = pd.Timedelta(hours=1)


def long():
    """Twice the invented prices end to end, so that a shorter history still leaves enough to split."""
    return pd.concat([invented().assign(date=invented()["date"] - 1500 * HOUR), invented()], ignore_index=True)


def pairs():
    return {pair: long() for pair in Limits.pairs}


def test_a_pair_with_the_same_hours_leaves_both_periods_where_they_are():
    found = join.check(pairs(), {"SOL/USDT": long()})
    assert found["same"] and found["then"] == found["now"] == evaluate.periods(pairs())
    lines = join.report(found, pairs(), {"SOL/USDT": long()})
    assert lines == [
        f"NOW   {', '.join(Limits.pairs)}: studied 2025-11-16 04:00 to 2026-01-29 23:00, kept aside 2026-01-30 to 2026-03-04",
        "SAME: with SOL/USDT the two periods stay exactly where they are. It may join.",
    ]
    # A longer history changes nothing either: the others still set the first and the last hour.
    longer = pd.concat([invented().assign(date=invented()["date"] - 3000 * HOUR), long()], ignore_index=True)
    assert join.check(pairs(), {"SOL/USDT": longer})["same"]


@pytest.mark.parametrize(
    "candles, would_be, days, has",
    [
        # It begins later.
        (long().iloc[300:], "studied 2025-11-28 16:00 to 2026-02-02 23:00, kept aside 2026-02-03 to 2026-03-04", 4, "2025-11-12 00:00 to 2026-03-04 11:00"),
        # One hour is missing.
        (long().drop(index=700), "studied 2025-12-15 09:00 to 2026-02-07 23:00, kept aside 2026-02-08 to 2026-03-04", 9, "2025-11-28 17:00 after its last missing hour to 2026-03-04 11:00"),
        # It ends sooner.
        (long().iloc[:-200], "studied 2025-11-16 04:00 to 2026-01-24 23:00, kept aside 2026-01-25 to 2026-02-24", 5, "2025-10-30 12:00 to 2026-02-24 03:00"),
    ],
)  # fmt: skip
def test_a_pair_that_would_move_the_line_is_refused_and_told_what_it_lacks(candles, would_be, days, has):
    candles = candles.reset_index(drop=True)
    found = join.check(pairs(), {"SOL/USDT": candles})
    assert not found["same"] and found["then"] != found["now"]
    assert join.report(found, pairs(), {"SOL/USDT": candles})[1:] == [
        f"WITH  SOL/USDT: {would_be}",
        f"      the line between them would move by {days} days, so prices that are kept aside would be studied, or the other way round",
        f"      SOL/USDT needs every hour from 2025-10-30 12:00 to 2026-03-04 11:00 UTC. It has them from {has}",
        "REFUSED: SOL/USDT would move the periods. Nothing was changed.",
    ]


def test_a_pair_with_too_little_history_is_refused_with_the_reason():
    short = long().iloc[-500:].reset_index(drop=True)
    found = join.check(pairs(), {"SOL/USDT": short})
    assert not found["same"] and found["then"] is None and "cover too little time" in found["why"]
    lines = join.report(found, pairs(), {"SOL/USDT": short})
    assert lines[1].startswith("WITH  SOL/USDT: the candles cover too little time") and lines[-1].startswith("REFUSED: SOL/USDT")
    assert lines[2].endswith("It has them from 2026-02-11 16:00 to 2026-03-04 11:00") and len(lines) == 4


def test_the_command_reads_the_local_candles_and_changes_nothing(tmp_path, monkeypatch, capsys):
    folder = tmp_path / "okx"
    folder.mkdir()
    for pair, candles in (pairs() | {"LTC/USDT": long(), "ADA/USDT": long().iloc[300:]}).items():
        get_datahandler(folder, "feather").ohlcv_store(pair, "1h", candles, CandleType.SPOT)
    before = sorted((path.name, path.stat().st_mtime_ns) for path in folder.iterdir())

    def asked(*names):
        monkeypatch.setattr(sys, "argv", ["join", *names])
        return join.main(folder), capsys.readouterr().out

    code, said = asked("LTC/USDT")
    assert code == 0 and said.splitlines()[-1].startswith("SAME: with LTC/USDT")
    code, said = asked("ADA/USDT")
    assert code == 1 and said.splitlines()[-1] == "REFUSED: ADA/USDT would move the periods. Nothing was changed."
    # One pair that would move the line refuses the whole request.
    code, said = asked("LTC/USDT", "ADA/USDT")
    assert code == 1 and "REFUSED: LTC/USDT, ADA/USDT" in said and "ADA/USDT needs every hour" in said and "LTC/USDT needs" not in said
    code, said = asked("DOT/USDT")
    assert code == 1 and said.startswith("REFUSED: No local OKX candles for DOT/USDT")
    assert asked("BTC/USDT") == (0, "BTC/USDT: already among the pairs.\n") and asked()[0] == 1
    assert sorted((path.name, path.stat().st_mtime_ns) for path in folder.iterdir()) == before


def test_a_few_hours_less_are_refused_even_when_the_line_itself_stays_on_its_day():
    # The line is drawn at midnight, so two hours fewer at the start leave it where it is.
    # The studied period would still begin later, and results would no longer be on the same hours.
    short = long().iloc[2:].reset_index(drop=True)
    found = join.check(pairs(), {"SOL/USDT": short})
    assert found["then"][1] == found["now"][1] and found["then"][0] == found["now"][0] + 2 * HOUR
    assert not found["same"]
    lines = join.report(found, pairs(), {"SOL/USDT": short})
    assert lines[-1].startswith("REFUSED: SOL/USDT") and "the line between them would move" not in "\n".join(lines)
    assert "SOL/USDT needs every hour from 2025-10-30 12:00" in lines[-2] and "It has them from 2025-10-30 14:00" in lines[-2]
