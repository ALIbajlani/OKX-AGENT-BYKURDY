"""The safeguards that the audit of 28 December 2026 found missing, untested or weaker than their words.

Each test names what it guards. Where a fault is injected, the direction is checked: a failure refuses a
purchase and never stops a trade from being left.
"""

import json
import sqlite3
import subprocess
import sys
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest
from freqtrade.commands import Arguments
from freqtrade.configuration import Configuration
from freqtrade.enums import RunMode
from freqtrade.persistence import Trade
from freqtrade.resolvers import StrategyResolver
from freqtrade.strategy import IStrategy
from pandas import DataFrame
from test_backtest import invented_candles

from okx_agent import adviser, gated, journal, paper, risk, safety
from okx_agent.analyst import WINDOW, Proposal
from okx_agent.paper import others as really_running  # the tests put a stand-in where `paper.others` is
from okx_agent.risk import STRICTER, Limits, load_limits


HOUR = timedelta(hours=1)
NOW = datetime(2026, 1, 10, 12, tzinfo=UTC)
BUY = Proposal("BTC/USDT", NOW - HOUR, "buy", 0.8, "test")


class Feed:
    """Stands where Freqtrade's data provider stands: the run mode, and the newest candle of each kind."""

    def __init__(self, mode=RunMode.DRY_RUN, analysed=None, fetched=None):
        self.runmode, self.analysed, self.fetched = mode, analysed, fetched

    def current_whitelist(self):
        return ["BTC/USDT"]

    def get_analyzed_dataframe(self, pair, timeframe):
        return DataFrame({"date": [self.analysed]} if self.analysed else {"date": []}), None

    def ohlcv(self, pair, timeframe):
        return DataFrame({"date": [self.fetched]} if self.fetched else {"date": []})


def loaded(feed=None, **changed):
    config = safety.effective_config()
    config |= {"strategy": "AgentStrategy", "user_data_dir": safety.DEFAULT_CONFIG.parent}
    found = StrategyResolver.load_strategy(config)
    found.dp = feed
    found.config |= changed
    return found


def strategy(feed=None):
    found = loaded(feed)
    found.bot_start()
    return found


def incidents():
    return sqlite3.connect(journal.JOURNAL).execute("SELECT source, what FROM incidents").fetchall()


def ask(agent, monkeypatch, proposal=BUY):
    monkeypatch.setattr(Trade, "get_trades_proxy", lambda **kwargs: [])
    agent.proposals["rules-v1"][proposal.pair, proposal.candle], agent.complete[proposal.pair, proposal.candle] = proposal, True
    agent.market[proposal.pair] = pd.DataFrame({"condition": "up, calm", "reach": 0.03}, index=[pd.Timestamp(proposal.candle)])
    return agent.confirm_trade_entry(proposal.pair, "limit", 0.001, 50_000, "GTC", NOW, "rules-v1", "long")


# --- the tests themselves stay on this computer -------------------------------------------------------------


def test_no_test_can_reach_another_computer():
    with pytest.raises(AssertionError, match="over the network"):
        urllib.request.urlopen("https://www.okx.com/api/v5/public/time", timeout=1)


def test_a_start_asks_okx_through_the_name_a_test_can_replace(monkeypatch):
    def never(*_, **__):
        raise AssertionError("nothing may be started here")

    # Left alone, a start would ask the real OKX: the tests make that an error instead of a question.
    with pytest.raises(AssertionError, match="over the network"):
        paper.start("AgentSlowTrend", launch=never)
    # The stand-in of a test is the one that is asked. The default was once fixed when the function was
    # defined, so the stand-in was ignored and the real OKX decided how the test ended.
    monkeypatch.setattr(paper, "reachable", lambda: False)
    with pytest.raises(paper.Refused, match="OKX is not reachable"):
        paper.start("AgentSlowTrend", launch=never)
    assert paper.refusals("AgentSlowTrend") == ["OKX is not reachable from this network, so no live prices would arrive"]


# --- real money, and an unsafe configuration, are refused by the gate itself --------------------------------


def test_a_run_with_real_money_is_refused_by_the_gate_itself():
    with pytest.raises(ValueError, match="not a dry run"):
        strategy(Feed(RunMode.LIVE))
    assert [source for source, _ in incidents()] == ["safety"]


@pytest.mark.parametrize(
    ("changed", "reason"),
    [
        ({"dry_run": False}, "not a dry run"),
        ({"force_entry_enable": True}, "force_entry_enable"),
        ({"trading_mode": "futures"}, "spot"),
        ({"strategy_path": "somewhere/else"}, "strategy_path"),
    ],
)
def test_paper_trading_on_a_configuration_the_safety_check_refuses_is_refused_by_the_gate(changed, reason):
    agent = loaded(Feed(RunMode.DRY_RUN), **changed)
    with pytest.raises(ValueError, match=reason):
        agent.bot_start()
    assert [source for source, _ in incidents()] == ["safety"]
    # Nothing of it was set up, so whatever the engine asks next fails, and a failure is a refusal.
    assert agent.confirm_trade_entry("BTC/USDT", "limit", 0.001, 50_000, "GTC", NOW, "rules-v1", "long") is False


def test_a_backtest_is_not_asked_whether_it_is_a_dry_run():
    assert strategy(Feed(RunMode.BACKTEST)).live is False and incidents() == []


def test_the_configuration_freqtrade_builds_for_paper_trading_passes_the_gates_own_check():
    # The gate checks the configuration Freqtrade hands the strategy, not the files. It must not refuse the
    # very run the project starts: that would only be found out on the first live run.
    words = paper.command("AgentSlowTrend")[3:]
    words = [word for at, word in enumerate(words) if word != "--logfile" and (not at or words[at - 1] != "--logfile")]
    config = Configuration(Arguments(words).get_parsed_arg(), RunMode.DRY_RUN).get_config()
    assert config["dry_run"] is True and config["runmode"] == RunMode.DRY_RUN
    assert safety.violations(config) == []


def test_strategies_from_elsewhere_are_refused_by_the_safety_check():
    for changed in ({"strategy_path": "elsewhere"}, {"recursive_strategy_search": True}):
        found = safety.violations(safety.effective_config() | changed)
        assert len(found) == 1 and "strategy_path" in found[0]


# --- the kill switch ----------------------------------------------------------------------------------------


def test_a_purchase_that_still_waits_is_withdrawn_while_buying_is_off(monkeypatch):
    agent, order = strategy(Feed()), SimpleNamespace(order_id="waiting-1")
    assert agent.live and agent.check_entry_timeout("BTC/USDT", None, order, NOW) is False
    risk.stop("a test")
    for _ in range(3):  # the engine asks every few seconds: it is withdrawn each time, and said once
        assert agent.check_entry_timeout("BTC/USDT", None, order, NOW) is True
    assert [source for source, _ in incidents()] == ["kill switch"]
    # A switch that cannot be read counts as pressed.
    risk.STOP.unlink()

    def unreadable():
        raise OSError("the file cannot be read")

    monkeypatch.setitem(type(agent).check_entry_timeout.__globals__, "stopped", unreadable)
    assert agent.check_entry_timeout("ETH/USDT", None, SimpleNamespace(order_id="waiting-2"), NOW) is True


def test_a_backtest_never_withdraws_an_order_for_the_switch():
    agent = strategy()
    risk.stop("a test")
    assert not agent.live and agent.check_entry_timeout("BTC/USDT", None, SimpleNamespace(order_id="x"), NOW) is False


def test_a_trade_can_still_be_left_while_buying_is_off(monkeypatch):
    agent = strategy(Feed())
    risk.stop("a test")
    assert not ask(agent, monkeypatch)
    # The analyst that opened the trade says sell, and the switch is not asked about it.
    sell = Proposal("BTC/USDT", NOW - HOUR, "sell", 0.0, "test")
    agent.proposals["rules-v1"]["BTC/USDT", sell.candle] = sell
    trade = SimpleNamespace(enter_tag="rules-v1", open_date_utc=NOW - 5 * HOUR, open_rate=50_000)
    assert agent.custom_exit("BTC/USDT", trade, NOW + timedelta(seconds=5), 49_000, -0.02) == "exit_signal"
    # Nothing of the gate stands between Freqtrade and an exit, and the stop loss is the one of the limits.
    assert type(agent).confirm_trade_exit is IStrategy.confirm_trade_exit
    assert type(agent).check_exit_timeout is IStrategy.check_exit_timeout
    assert agent.stoploss == -Limits().stop_loss and agent.use_exit_signal is True


# --- failures are said once, and refuse ---------------------------------------------------------------------


def test_a_failing_gate_refuses_every_time_and_is_written_down_once_for_the_hour(monkeypatch):
    agent = strategy(Feed())
    monkeypatch.setitem(type(agent).confirm_trade_entry.__globals__, "stopped", None)
    assert [ask(agent, monkeypatch) for _ in range(4)] == [False] * 4
    assert [source for source, _ in incidents()] == ["risk gate"]


def test_an_incident_a_busy_journal_refused_is_tried_again_but_not_for_ever(monkeypatch):
    agent, tries = strategy(Feed()), []

    def busy(source, what, patience):
        tries.append(what)
        raise sqlite3.OperationalError("database is locked")

    with monkeypatch.context() as stand_in:  # only this stand-in is taken away again, never the tests' own files
        stand_in.setattr(journal, "incident", busy)
        for _ in range(gated.INCIDENT_TRIES + 2):
            agent._incident("risk gate", "it failed", ("one",))
    assert len(tries) == gated.INCIDENT_TRIES
    # Once the journal took it, it is not said again.
    for _ in range(3):
        agent._incident("risk gate", "another failed", ("two",))
    assert [what for _, what in incidents()] == ["another failed"]


def test_paper_trading_waits_a_short_time_for_a_busy_journal_and_a_backtest_a_long_one():
    assert strategy(Feed()).patience == journal.LIVE_PATIENCE < journal.PATIENCE
    assert strategy().patience == journal.PATIENCE


def test_an_analyst_that_raises_proposes_nothing_in_paper_trading_and_is_said_once(monkeypatch):
    agent, candles = strategy(Feed()), invented_candles(WINDOW + 30)

    def broken(pair, candles):
        raise KeyError("a column it expected is not there")

    monkeypatch.setattr(agent.team[0], "propose", broken)
    frame = agent.populate_indicators(candles.copy(), {"pair": "BTC/USDT"})
    # Nothing is proposed for any hour, the gate still has its facts about the market, and it is said once.
    assert set(frame["proposal rules-v1"]) == {"hold"} and {"condition", "reach"} <= set(frame.columns)
    assert [source for source, _ in incidents()] == ["analyst"] and "only the stop loss" in incidents()[0][1]
    newest = candles["date"].iloc[-1].to_pydatetime()
    failed = agent.proposals["rules-v1"]["BTC/USDT", newest]
    assert failed.action == "hold" and failed.confidence == 0.0 and "the analyst failed" in failed.reason
    # A purchase on such an hour is refused by the gate, and a trade it opened gets no signal to leave.
    monkeypatch.setattr(Trade, "get_trades_proxy", lambda **kwargs: [])
    assert agent.confirm_trade_entry("BTC/USDT", "limit", 0.001, 50_000, "GTC", newest + HOUR, "rules-v1", "long") is False
    trade = SimpleNamespace(enter_tag="rules-v1", open_date_utc=newest - HOUR, open_rate=1000.0)
    assert agent.custom_exit("BTC/USDT", trade, newest + HOUR, 1000.0, 0.0) is None


def test_a_backtest_stops_on_an_analyst_that_raises(monkeypatch):
    agent = strategy()

    def broken(pair, candles):
        raise KeyError("a column it expected is not there")

    monkeypatch.setattr(agent.team[0], "propose", broken)
    with pytest.raises(KeyError):
        agent.populate_indicators(invented_candles(WINDOW + 30), {"pair": "BTC/USDT"})


def test_the_gate_hands_an_analyst_the_last_400_hours_and_nothing_after_the_hour_decided(monkeypatch):
    agent, candles = strategy(), invented_candles(WINDOW + 60)
    seen, real = [], agent.team[0].propose

    def watched(pair, handed):
        seen.append((len(handed), handed["date"].iloc[0], handed["date"].iloc[-1]))
        return real(pair, handed)

    monkeypatch.setattr(agent.team[0], "propose", watched)
    agent.populate_indicators(candles.copy(), {"pair": "BTC/USDT"})
    assert len(seen) == len(candles) and max(length for length, _, _ in seen) == WINDOW
    for row, (length, first, last) in enumerate(seen):
        # Each hour is decided on the hours up to it: never one more, and never further back than the window.
        assert last == candles["date"].iloc[row] and length == min(row + 1, WINDOW)
        assert first == candles["date"].iloc[max(0, row + 1 - WINDOW)]


# --- the watchdog -------------------------------------------------------------------------------------------


def test_candles_that_have_just_been_fetched_keep_the_watchdog_quiet_after_a_long_sleep():
    agent = strategy(Feed())
    later = agent.started + 9 * HOUR
    # The computer slept: the candles analysed before it are hours old, and fresh ones were fetched a moment ago.
    agent.dp.analysed, agent.dp.fetched = later - 8 * HOUR, later - 2 * HOUR
    agent.bot_loop_start(later)
    assert not risk.stopped() and incidents() == []
    # Nothing new was fetched either: that is a silence.
    agent.dp.fetched = later - 8 * HOUR
    agent.bot_loop_start(later)
    assert "no new OKX candle" in risk.stopped() and [source for source, _ in incidents()] == ["watchdog"]


# --- the limits of this computer ----------------------------------------------------------------------------


@pytest.mark.parametrize("name", sorted(STRICTER))
def test_no_limit_can_be_made_looser_by_the_local_file(name):
    built_in = Limits()
    usual = built_in.cooldown.total_seconds() / 3600 if name == "cooldown_hours" else getattr(built_in, name)
    whole = name == "max_open_trades"
    looser = usual - STRICTER[name] * (1 if whole else usual * 0.1)
    stricter = usual + STRICTER[name] * (1 if whole else usual * 0.1)
    risk.LOCAL.write_text(json.dumps({name: looser}))
    with pytest.raises(ValueError, match=name):
        load_limits()
    with pytest.raises(ValueError, match=name):  # and no strategy loads with it
        loaded()
    if not (name in ("min_confidence", "wild_share", "linked") and stricter > 1):
        risk.LOCAL.write_text(json.dumps({name: stricter}))
        load_limits()


@pytest.mark.parametrize("content", ["{ this is not JSON", "[1, 2, 3]", '"max_stake"', '{"max_stake": "ten"}', '{"max_stake": null}'])
def test_a_local_file_that_cannot_be_read_as_limits_keeps_every_strategy_from_loading(content):
    risk.LOCAL.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError):
        load_limits()
    with pytest.raises(Exception):  # noqa: B017 - Freqtrade wraps what the strategy raises
        loaded()
    assert [source for source, _ in incidents()] == ["risk.local.json"]


# --- one run of paper trading at a time ---------------------------------------------------------------------


def test_a_run_started_outside_the_page_keeps_a_second_one_from_starting(monkeypatch, capsys):
    def never(*_, **__):
        raise AssertionError("nothing may be started here")

    with pytest.raises(paper.Refused, match="already runs on this computer .process 4242."):
        paper.start("AgentSlowTrend", check_okx=lambda: True, launch=never, running=lambda: [4242])
    # scripts/start.ps1 asks the same question before it starts, and stops on the answer.
    monkeypatch.setattr(paper, "others", lambda: [4242])
    monkeypatch.setattr(sys, "argv", ["paper", "free"])
    assert paper.main() == 2 and "already runs" in capsys.readouterr().out
    monkeypatch.setattr(paper, "others", lambda: [])
    assert paper.main() == 0 and capsys.readouterr().out == ""
    script = (paper.ROOT / "scripts" / "start.ps1").read_text(encoding="utf-8")
    assert script.index("okx_agent.paper free") < script.index("freqtrade trade --dry-run")


def test_only_a_freqtrade_trade_of_this_projects_python_counts_as_a_run(monkeypatch):
    def process(pid, exe, *words):
        return SimpleNamespace(info={"pid": pid, "exe": exe, "cmdline": list(words)})

    listed = [
        process(11, sys.executable, sys.executable, "-m", "freqtrade", "trade", "--dry-run", "--strategy", "AgentSlowTrend"),
        process(12, sys.executable, sys.executable, "-m", "freqtrade", "webserver"),  # FreqUI trades nothing
        process(13, sys.executable, sys.executable, "-m", "okx_agent.dashboard"),
        process(14, r"C:\Python313\python.exe", r"C:\Python313\python.exe", "-m", "freqtrade", "trade"),  # somebody else's Freqtrade
        process(15, None),  # a process of the system that may not be read
        process(16, sys.executable.upper(), sys.executable.upper(), "-m", "freqtrade", "trade"),  # Windows does not mind the case
        # Started by hand through the program of the same environment, not through Python.
        process(17, str(Path(sys.executable).with_name("freqtrade.exe")), str(Path(sys.executable).with_name("freqtrade.exe")), "trade", "--dry-run"),
        process(18, str(Path(sys.executable).with_name("freqtrade.exe")), str(Path(sys.executable).with_name("freqtrade.exe")), "backtesting"),
    ]
    with monkeypatch.context() as stand_in:
        stand_in.setattr(paper.psutil, "process_iter", lambda attrs: iter(listed))
        assert really_running() == ([11, 16, 17] if sys.platform == "win32" else [11, 17])
    # And as things really are on this computer: the tests are no paper trading, whatever else runs here is read without an error.
    assert isinstance(really_running(), list)


def test_a_run_that_cannot_be_written_down_is_ended_again(monkeypatch):
    started = []

    def launch(command, **how):
        started.append(subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], **how))
        return started[-1]

    def full(state):
        raise OSError("no space left on device")

    monkeypatch.setattr(paper, "_write", full)
    with pytest.raises(paper.Refused, match="could not be written down"):
        paper.start("AgentSlowTrend", check_okx=lambda: True, launch=launch)
    # It is not left running where nothing says so.
    assert len(started) == 1 and started[0].wait(timeout=15) is not None
    assert "ended again at once" in incidents()[-1][1]


def test_a_run_that_does_not_end_is_not_written_down_as_stopped(monkeypatch):
    stubborn = SimpleNamespace(children=lambda recursive: [], terminate=lambda: None, kill=lambda: None)
    paper._write({"strategy": "AgentSlowTrend", "pid": 1, "created": 1.0, "since": "2026-12-28T10:00:00+00:00", "ended": None, "why": None})
    monkeypatch.setattr(paper, "_alive", lambda state: stubborn)
    monkeypatch.setattr(paper.psutil, "wait_procs", lambda family, timeout: ([], family))
    with pytest.raises(paper.Refused, match="still running"):
        paper.stop()
    assert paper.status()["running"] is True


def test_the_trades_of_paper_trading_are_kept_out_of_git():
    rules = (paper.ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "user_data/paper*.sqlite" in rules
    assert paper.database("AgentSlowTrend").name.startswith("paper") and paper.database("X").suffix == ".sqlite"


# --- the adviser's cost -------------------------------------------------------------------------------------


def test_the_cost_of_a_question_is_taken_from_the_answers_of_the_way_in_use(monkeypatch):
    model = next(iter(adviser.PRICES))
    with adviser._answers() as db:
        for number in range(adviser.ENOUGH):
            db.execute(
                "INSERT INTO answers (key, asked, model, question, objects, reason, reason_ar, input_tokens, output_tokens)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (f"key-{number}", "2026-12-28T15:49:00+00:00", f"{model} through the plan", "q", 0, "r", "r", 1800, 500),
            )
    # Asked through the library, the answers that came through the plan say nothing about its cost.
    monkeypatch.setattr(adviser, "by_plan", lambda: False)
    assert adviser.per_question(model)["basis"] == "assumed"
    # Asked through the plan, they are the ones to go by. They were once looked for under the bare name and never found.
    monkeypatch.setattr(adviser, "by_plan", lambda: True)
    assert adviser.per_question(model) | {"likely": 0, "most": 0} == {"in": 1800, "out": 500, "basis": "kept answers", "likely": 0, "most": 0}


def test_gated_strategies_define_nothing_but_their_analysts_after_the_new_safeguards():
    # The safeguards were added to GatedStrategy itself: no strategy file had to change, and each still passes.
    for file in sorted(gated.STRATEGIES.glob("*.py")):
        if file.stem != "EmaCrossDemo":
            assert gated.ungated(file.stem) == [], file.stem


# --- what a configuration may not change behind the gate's back -------------------------------------------


@pytest.mark.parametrize(
    ("changed", "named"),
    [
        ({"use_exit_signal": False}, "use_exit_signal"),
        ({"exit_profit_only": True}, "exit_profit_only"),
        ({"trailing_stop": True}, "trailing_stop"),
        ({"use_custom_stoploss": True}, "use_custom_stoploss"),
        ({"position_adjustment_enable": True}, "position_adjustment_enable"),
        ({"ignore_roi_if_entry_signal": True}, "ignore_roi_if_entry_signal"),
        ({"minimal_roi": {"0": 0.02}}, "minimal_roi"),
        ({"timeframe": "5m"}, "timeframe"),
        ({"process_only_new_candles": False}, "process_only_new_candles"),
        ({"telegram": {"enabled": True, "token": "", "chat_id": ""}}, "telegram.enabled"),
        ({"webhook": {"enabled": True, "url": "https://example.com/hook"}}, "webhook.enabled"),
        ({"discord": {"enabled": True}}, "discord.enabled"),
        ({"external_message_consumer": {"enabled": True}}, "external_message_consumer.enabled"),
    ],
)
def test_a_configuration_may_not_change_how_trades_are_left_nor_open_a_way_in_from_outside(changed, named):
    # Freqtrade puts each of these over the strategy's own value when a file or a FREQTRADE__* variable names it.
    found = safety.violations(safety.effective_config() | changed)
    assert len(found) == 1 and found[0].startswith(named)
    # The gate refuses the same on the configuration Freqtrade hands the strategy.
    with pytest.raises(ValueError, match=named.split(".")[0]):
        loaded(Feed(RunMode.DRY_RUN), **changed).bot_start()


def test_the_values_the_strategy_itself_brings_are_no_violation():
    # Freqtrade writes the strategy's own values into the configuration it hands on: they must pass.
    agent = strategy(Feed())
    assert agent.config["use_exit_signal"] is True and agent.config["minimal_roi"] == {} and agent.config["timeframe"] == "1h"
    assert safety.violations(agent.config) == []


def test_a_configuration_that_cannot_be_read_shows_nothing_of_the_file(tmp_path, monkeypatch, capsys):
    broken = tmp_path / "ui.local.json"
    broken.write_text('{"api_server": {"enabled": true, "password": "the-secret-of-the-owner-1234", "jwt_secret_key": "another-secret-5678" "x": 1}}', encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["safety", str(broken)])
    assert safety.main() == 1
    said = capsys.readouterr().out
    assert "could not be read" in said and "secret" not in said and "1234" not in said
    # The page and the journal get the same short words when paper trading is refused for it.
    monkeypatch.setattr(safety, "DEFAULT_CONFIG", broken)
    reasons = paper.refusals("AgentSlowTrend", check_okx=lambda: True)
    assert len(reasons) == 1 and "could not be read" in reasons[0] and "secret" not in reasons[0]


def test_a_second_file_with_a_class_of_the_same_name_keeps_the_strategy_from_trading(tmp_path, monkeypatch):
    clean = (
        "from okx_agent.analyst import RuleAnalyst\nfrom okx_agent.gated import GatedStrategy\n\n\n"
        "class Sly(GatedStrategy):\n    analysts = (RuleAnalyst,)\n"
    )
    (tmp_path / "Sly.py").write_text(clean)
    monkeypatch.setattr(gated, "STRATEGIES", tmp_path)
    monkeypatch.delitem(sys.modules, "Sly", raising=False)
    assert gated.ungated("Sly") == []
    # Freqtrade takes the first file of the folder that defines a strategy class of the name, and "A" comes before "S".
    (tmp_path / "Another.py").write_text("from freqtrade.strategy import IStrategy\n\n\nclass Sly(IStrategy):\n    stoploss = -0.9\n")
    found = gated.ungated("Sly")
    assert len(found) == 1 and "also defined in Another.py" in found[0]
    with pytest.raises(paper.Refused, match="also defined in Another.py"):
        paper.start("Sly", check_okx=lambda: True, launch=lambda *_, **__: pytest.fail("it was started"), running=lambda: [])
    # Neither a byte order mark, as Windows PowerShell writes one, nor another class given the name hides it.
    (tmp_path / "Another.py").write_bytes(b"\xef\xbb\xbffrom freqtrade.strategy import IStrategy\n\n\nclass Sly(IStrategy):\n    pass\n")
    assert "also defined in Another.py" in gated.ungated("Sly")[0]
    (tmp_path / "Another.py").write_text("from freqtrade.strategy import IStrategy\n\n\nclass _Other(IStrategy):\n    pass\n\n\nSly = _Other\n")
    assert "also defined in Another.py" in gated.ungated("Sly")[0]
    # A file that only imports the class, or cannot be read as Python, defines nothing Freqtrade could load.
    (tmp_path / "Another.py").write_text("from Sly import Sly  # noqa: F401\n")
    (tmp_path / "Broken.py").write_text("class Sly(:\n")
    assert gated.ungated("Sly") == []
    monkeypatch.delitem(sys.modules, "Sly", raising=False)
    monkeypatch.delitem(sys.modules, "Another", raising=False)
