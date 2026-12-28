"""The rehearsal of the first live run: every safeguard of the live path acts, on invented candles.

The strategy is AgentSlowTrend (rules-v2), a gated one: on a rising line with waves it buys each time a wave
reaches a new high of the week, and leaves when the wave turns. In the 70 hours that are rehearsed it proposes
ETH from hour 6 and BTC from hour 14, and sells both near the end (hours 57 and 64).
"""

import contextlib
import sys
import tempfile
from pathlib import Path

import freqtrade.strategy.interface as engine
import numpy as np
import pandas as pd
import pytest
from freqtrade.data.history import get_datahandler
from freqtrade.enums import CandleType
from freqtrade.persistence import LocalTrade, Trade

from okx_agent import gated, journal, rehearse, risk
from okx_agent.analyst import WINDOW


BEFORE = 590  # candles before the first rehearsed hour, so that every rehearsal here begins at the same candle
NAME = "AgentSlowTrend"


def invented_candles(hours: int, shift: float = 0.0) -> pd.DataFrame:
    # Waves of three days on a rising line: steep enough to cover the costs, and each top is a new high of the week.
    hour = np.arange(hours)
    close = 1000 + hour * 0.8 + 40 * np.sin(hour / 12 + shift)
    opened = np.concatenate([[close[0]], close[:-1]])
    return pd.DataFrame(
        {
            "date": pd.date_range("2026-01-01", periods=hours, freq="h", tz="UTC"),
            "open": opened,
            "high": np.maximum(opened, close) + 3,
            "low": np.minimum(opened, close) - 3,
            "close": close,
            "volume": 10.0,
        }
    )


@pytest.fixture(autouse=True)
def short_history(monkeypatch):
    # Live the strategy is handed 700 candles each hour and reads all of them again. Forty beyond its own window are enough here.
    monkeypatch.setattr(rehearse, "SEEN", WINDOW + 40)


def stored(tmp_path: Path, hours: int) -> Path:
    data = tmp_path / "candles"
    data.mkdir(exist_ok=True)
    for pair, shift in (("BTC/USDT", 0.0), ("ETH/USDT", 0.6)):
        get_datahandler(data, "feather").ohlcv_store(pair, "1h", invented_candles(BEFORE + hours, shift), CandleType.SPOT)
    return data


def rehearsed(tmp_path: Path, hours: int, events: dict | None = None, **more) -> dict:
    return rehearse.run(NAME, hours=hours, data=stored(tmp_path, hours), events=events, **more)


def wrong(found: dict) -> list[str]:
    return [f"{one['name']}: {one['what']}" for one in found["checks"] if not one["ok"]]


def test_a_plain_rehearsal_opens_and_closes_trades_and_every_check_holds(tmp_path):
    said = []
    found = rehearsed(tmp_path, 70, say=lambda hour, what: said.append((hour, what)))
    assert wrong(found) == [] and found["ok"] is True
    assert found["strategy"] == NAME and found["hours"] == 70
    assert (found["first"], found["last"]) == ("2026-01-25T14:00:00+00:00", "2026-01-28T11:00:00+00:00")
    assert found["trades"] == {"opened": 2, "closed": 2, "open": 0} and found["tied"] is True
    assert found["proposals"] == found["approved"] + found["refused"] and found["approved"] == 2
    assert found["unfilled"] == 0 and found["incidents"] == [] and found["events"] == {}
    assert said[0] == (0, "hour 1/70") and said[-1] == (69, "hour 70/70")
    # Nothing of it reached the files a test is given in place of the owner's, and those are the ones live trading writes.
    assert not journal.JOURNAL.exists() and not risk.STOP.exists()


def test_the_watchdog_switches_buying_off_during_a_silence_and_nothing_is_approved_after_it(tmp_path):
    # No candle arrives in the first four hours. Three hours after the start are the limit, so buying is off before ETH is proposed at hour 6.
    found = rehearsed(tmp_path, 20, {"silence": [0, 4]})
    assert wrong(found) == []
    assert found["incidents"] == [{"source": "watchdog", "what": "no new OKX candle for 3:00:00"}]
    silence = found["events"]["silence"]
    assert silence["acted"] and silence["at"] == "2026-01-25T17:05:00+00:00" and "switched buying off" in silence["what"]
    assert found["approved"] == 0 and found["trades"]["opened"] == 0
    assert found["refusals"]["buying is switched off"] == found["refused"] > 0


def test_a_silence_within_the_limit_leaves_buying_on(tmp_path):
    found = rehearsed(tmp_path, 20, {"silence": [0, 2]})
    assert wrong(found) == [] and found["incidents"] == [] and found["approved"] == 2
    assert "stayed quiet" in found["events"]["silence"]["what"]


def test_the_kill_switch_refuses_every_later_purchase_and_resume_lets_buying_go_on(tmp_path):
    found = rehearsed(tmp_path, 20, {"kill": 4, "resume": 8})
    assert wrong(found) == []
    # ETH is proposed at hours 6 and 7 and refused by the switch alone. At hour 8 the switch is gone and it is bought.
    assert found["refusals"] == {"buying is switched off": 2} and found["approved"] == 2
    kill, resume = found["events"]["kill"], found["events"]["resume"]
    assert kill["acted"] and kill["at"] == "2026-01-25T18:00:05+00:00" and "0 approved, 2 recorded as refused" in kill["what"]
    assert resume["acted"] and resume["at"] == "2026-01-25T22:00:05+00:00" and "the owner pressed stop" in resume["what"]
    assert found["trades"] == {"opened": 2, "closed": 0, "open": 2}


def test_a_switch_that_nothing_was_put_to_is_not_called_tested(tmp_path):
    # Pressed and removed before anything is proposed: nothing went wrong, and nothing was shown either.
    found = rehearsed(tmp_path, 20, {"kill": 1, "resume": 3})
    assert found["ok"] is False and len(wrong(found)) == 1 and "not put to the test" in wrong(found)[0]


def test_an_order_that_never_fills_is_marked_unfilled_and_the_next_trade_lands_on_its_own_decision(tmp_path, monkeypatch):
    seen = {}
    report = rehearse._Rehearsal.report

    def keeping(self):
        seen["decisions"] = self.rows("SELECT candle, approved, trade_id, state, profit_usdt FROM decisions WHERE pair='ETH/USDT' ORDER BY id")
        return report(self)

    monkeypatch.setattr(rehearse._Rehearsal, "report", keeping)
    found = rehearsed(tmp_path, 70, {"unfilled": 6})
    assert wrong(found) == []
    first, second = seen["decisions"]
    # The purchase approved at hour 6 never became a trade: no number, no result, and it says so.
    assert first == ("2026-01-25T19:00:00+00:00", 1, None, "unfilled", None)
    # An hour later ETH is approved again and bought. Its result is on its own decision, with its trade's number.
    assert second[:2] == ("2026-01-25T20:00:00+00:00", 1) and second[2] is not None and second[3] is None and second[4] is not None
    assert found["unfilled"] == 1 and found["trades"] == {"opened": 2, "closed": 2, "open": 0} and found["tied"] is True
    unfilled = found["events"]["unfilled"]
    assert unfilled["acted"] and "marked unfilled" in unfilled["what"] and "1 later trades of ETH/USDT closed" in unfilled["what"]


def test_a_restart_keeps_the_run_ties_the_open_trades_and_loses_no_result(tmp_path):
    # The program is closed and opened in the middle of hour 14, while the order for BTC waits and ETH is held.
    found = rehearsed(tmp_path, 70, {"restart": 14})
    assert wrong(found) == []
    restart = found["events"]["restart"]
    assert restart["acted"] and "took over 2 open trades" in restart["what"]
    assert found["trades"] == {"opened": 2, "closed": 2, "open": 0} and found["tied"] is True and found["approved"] == 2


def test_the_limits_of_the_local_file_reach_the_rehearsal(tmp_path):
    risk.LOCAL.write_text('{"max_open_trades": 1}')
    found = rehearsed(tmp_path, 20)
    assert wrong(found) == [] and found["trades"]["opened"] == 1 and "too many open trades" in found["refusals"]


def state() -> tuple:
    return (
        journal.JOURNAL, journal.EXPERIMENTS, risk.STOP, risk.LOCAL, vars(Trade).get("session"), vars(Trade).get("use_db"),
        LocalTrade.use_db, gated.datetime, engine.dt_now, Trade.get_trades_proxy,
    )  # fmt: skip


def test_the_rehearsal_leaves_the_journal_the_switch_and_the_trades_as_it_found_them(tmp_path, monkeypatch):
    folders = []
    make = tempfile.mkdtemp
    monkeypatch.setattr(rehearse.tempfile, "mkdtemp", lambda **named: folders.append(make(**named)) or folders[-1])
    before = state()
    rehearsed(tmp_path, 3, {"kill": 0})
    assert state() == before and not Path(folders[0]).exists()

    # Also when it breaks in the middle.
    def broken(self, hour, now):
        raise RuntimeError("the rehearsal broke")

    monkeypatch.setattr(rehearse._Rehearsal, "entries", broken)
    with pytest.raises(RuntimeError, match="the rehearsal broke"):
        rehearsed(tmp_path, 3, {"kill": 0})
    assert state() == before and not Path(folders[1]).exists()
    assert not journal.JOURNAL.exists() and not risk.STOP.exists()


@pytest.mark.parametrize(
    "events, hours, strategy, reason",
    [
        ({"earthquake": 3}, 20, NAME, "unknown event"),
        ({"kill": 20}, 20, NAME, "not an hour of this rehearsal"),
        ({"silence": 4}, 20, NAME, "not an hour of this rehearsal"),
        (None, 0, NAME, "at least one hour"),
        (None, 20, "Plain", "not built on GatedStrategy"),
        (None, 400, NAME, "too few"),
    ],
)
def test_a_rehearsal_that_cannot_be_played_says_why_before_anything_starts(tmp_path, plain, events, hours, strategy, reason):
    data, before = stored(tmp_path, 20), state()
    with plain() if strategy == "Plain" else contextlib.nullcontext(), pytest.raises(ValueError, match=reason):
        rehearse.run(strategy, hours=hours, data=data, events=events)
    assert state() == before
    with pytest.raises(FileNotFoundError, match="No 1h candles"):
        rehearse.run(NAME, hours=20, data=tmp_path / "nothing")


def test_the_drill_presses_the_switch_where_a_purchase_is_proposed_and_prints_the_protocol(tmp_path, monkeypatch, capsys, plain):
    monkeypatch.setattr(rehearse, "OKX_DATA", stored(tmp_path, 24))
    buying = rehearse.buying_hours(NAME, 24)
    assert buying[0] == 6 and 14 in buying
    assert rehearse.drill(24, buying) == {"kill": 6, "resume": 8, "unfilled": 8, "restart": 12, "silence": [18, 5]}
    assert rehearse.drill(24) == {"kill": 3, "resume": 5, "unfilled": 5, "restart": 12, "silence": [18, 5]}
    monkeypatch.setattr(sys, "argv", ["rehearse", "--strategy", NAME, "--hours", "24", "--drill"])
    code = rehearse.main()
    lines = capsys.readouterr().out.splitlines()
    assert code == 0, lines
    assert lines[0] == f"STAGE {NAME} hour 1/24" and lines[-2].startswith(f"DONE {NAME}: 24 hours rehearsed") and lines[-1] == "REHEARSAL OK"
    assert sum(line.startswith("EVENT hour ") for line in lines) == 5 and sum(line.startswith("OK ") for line in lines) == 15
    with plain() as outside:
        monkeypatch.setattr(sys, "argv", ["rehearse", "--strategy", outside])
        assert rehearse.main() == 1
    assert capsys.readouterr().out.splitlines()[-1].startswith("REHEARSAL FAILED: Plain is not built on GatedStrategy")


# --- What the rehearsal found in the gate (okx_agent/gated.py) the first time it ran. Each was a defect of the live
# --- path that no other test reaches, and each is repaired: these hold the repairs.


def test_a_purchase_left_unfilled_shortly_before_a_restart_is_still_marked(tmp_path):
    found = rehearsed(tmp_path, 12, {"unfilled": 6, "restart": 7})
    assert wrong(found) == []


def test_a_restart_while_an_order_waits_does_not_tie_a_decision_to_a_trade_that_never_was(tmp_path):
    found = rehearsed(tmp_path, 12, {"unfilled": 6, "restart": 6})
    assert wrong(found) == []


def test_a_candle_that_is_late_is_no_failure_of_the_risk_gate(tmp_path):
    # The switch keeps ETH from being bought, so Freqtrade goes on asking, also in the hour whose candle does not come.
    found = rehearsed(tmp_path, 12, {"kill": 4, "silence": [8, 2]})
    assert [one for one in found["incidents"] if one["source"] == "risk gate"] == []


def test_a_late_candle_is_said_once_as_market_data_and_fails_no_check(tmp_path):
    found = rehearsed(tmp_path, 12, {"kill": 4, "silence": [8, 2]})
    late = [one for one in found["incidents"] if one["source"] == "market data"]
    assert late and len({one["what"] for one in late}) == len(late)
    assert [one["name"] for one in found["checks"] if not one["ok"] and one["name"] == "no safeguard had to report a failure"] == []


@pytest.mark.parametrize("name", ["FundingTrend", "BasisTrend"])
def test_a_strategy_that_reads_a_live_feed_is_rehearsed_without_the_network(tmp_path, monkeypatch, name):
    from okx_agent import live_feed

    asked = []

    def counted(*_, **__):
        asked.append(1)
        raise AssertionError("the rehearsal tried to reach OKX")

    # As it is where a rehearsal really runs: the feed can be opened, and a question would go out.
    monkeypatch.setattr(live_feed, "read", counted)
    started = []
    monkeypatch.setattr(live_feed, "_start", lambda: started.append(1))
    found = rehearse.run(name, hours=30, data=stored(tmp_path, 30))
    # The gate opened the feed as it does for paper trading, and the rehearsal closed it again: nothing was
    # asked, no refresher was started, and no incident says that the live feed failed.
    assert asked == [] and started == [] and live_feed.live is False
    assert not [one for one in found["incidents"] if one["source"] == "live feed"] and wrong(found) == []
    # What stood where the feed reaches OKX is back in its place.
    assert live_feed.read is counted
