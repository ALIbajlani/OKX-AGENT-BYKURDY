import json
import sqlite3
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from freqtrade.enums import RunMode
from freqtrade.persistence import Trade
from freqtrade.resolvers import StrategyResolver
from pandas import DataFrame
from test_backtest import invented_candles

from okx_agent import journal, risk, safety
from okx_agent.analyst import WINDOW, Proposal
from okx_agent.risk import Limits, load_limits, silent


NOW = datetime(2026, 1, 10, 12, tzinfo=UTC)
BUY = Proposal("BTC/USDT", NOW - timedelta(hours=1), "buy", 0.8, "test")


def local(**limits):
    risk.LOCAL.write_text(json.dumps(limits))


def incidents():
    return sqlite3.connect(journal.JOURNAL).execute("SELECT source, what FROM incidents").fetchall()


def test_without_a_local_file_the_built_in_limits_apply():
    assert load_limits() == Limits()


def test_a_local_file_can_make_limits_stricter():
    local(max_stake=20, min_confidence=1, max_open_trades=1, cooldown_hours=24, pairs=["BTC/USDT"])
    limits = load_limits()
    assert (limits.max_stake, limits.min_confidence, limits.max_open_trades) == (20, 1, 1)
    assert limits.cooldown == timedelta(hours=24) and limits.pairs == ("BTC/USDT",)
    assert limits.stop_loss == Limits.stop_loss


@pytest.mark.parametrize(
    "looser",
    [
        {"max_stake": 51}, {"min_confidence": 0.79}, {"min_confidence": 1.1}, {"max_open_trades": 3},
        {"max_open_trades": 1.5}, {"max_exposure": 101}, {"stop_loss": 0.06}, {"stop_loss": 0},
        {"max_daily_loss": 11}, {"max_drawdown": 51}, {"cooldown_hours": 11}, {"max_stake": -1},
        {"max_stake": "10"}, {"max_stake": True}, {"max_stake": float("nan")}, {"max_age": 99},
        {"max_silence": 99}, {"pairs": ["ADA/USDT"]}, {"pairs": []}, {"pairs": "BTC/USDT"},
    ],
)  # fmt: skip
def test_a_local_file_cannot_loosen_or_break_a_limit(looser):
    local(**looser)
    with pytest.raises(ValueError):
        load_limits()


def strategy(feed=None):
    config = safety.effective_config()
    config |= {"strategy": "AgentStrategy", "user_data_dir": safety.DEFAULT_CONFIG.parent}
    loaded = StrategyResolver.load_strategy(config)
    loaded.dp = feed
    loaded.bot_start()
    return loaded


def test_a_looser_local_file_keeps_the_strategy_from_loading_and_is_recorded():
    local(max_stake=5000)
    with pytest.raises(Exception, match="max_stake"):
        strategy()
    assert incidents()[0][0] == "risk.local.json"


def test_a_stricter_local_file_reaches_the_strategy():
    local(stop_loss=0.02)
    assert strategy().stoploss == -0.02


def ask(agent, monkeypatch):
    monkeypatch.setattr(Trade, "get_trades_proxy", lambda **kwargs: [])
    agent.proposals["rules-v1"][BUY.pair, BUY.candle], agent.complete[BUY.pair, BUY.candle] = BUY, True
    agent.market[BUY.pair] = pd.DataFrame({"condition": "up, calm", "reach": 0.03}, index=[pd.Timestamp(BUY.candle)])
    return agent.confirm_trade_entry(BUY.pair, "limit", 0.001, 50_000, "GTC", NOW, "rules-v1", "long")


def test_the_kill_switch_stops_live_purchases_until_it_is_removed(monkeypatch):
    agent = strategy()
    agent.live = True
    assert ask(agent, monkeypatch)
    risk.stop("a test")
    assert "a test" in risk.stopped() and not ask(agent, monkeypatch)
    last = sqlite3.connect(journal.JOURNAL).execute("SELECT risk_reasons FROM decisions").fetchall()[-1]
    assert last == ("buying is switched off",)
    risk.STOP.unlink()
    assert ask(agent, monkeypatch)


def test_a_second_opinion_is_asked_only_of_a_purchase_the_gate_would_let_through_and_can_only_lower_it(monkeypatch):
    agent, heard = strategy(), []
    last = lambda: sqlite3.connect(journal.JOURNAL).execute("SELECT confidence, reason, risk_reasons FROM decisions").fetchall()[-1]  # noqa: E731

    def opinion(**changed):
        def second_opinion(proposal):
            heard.append(proposal)
            return Proposal(**{"pair": proposal.pair, "candle": proposal.candle, "action": "buy", "confidence": 1.0, "reason": "heard"} | changed)

        agent.team[0].second_opinion = second_opinion

    opinion()
    # Nothing it says makes a purchase surer than the analyst was, or turns it into another one.
    assert ask(agent, monkeypatch) and heard == [BUY] and last() == (0.8, "heard", "")
    opinion(pair="ETH/USDT", candle=NOW, action="hold", confidence=0.9)
    assert ask(agent, monkeypatch) and last()[:2] == (0.8, "heard")
    for low in (0.5, 0.0, float("nan")):
        opinion(confidence=low)
        assert not ask(agent, monkeypatch) and last()[2] == "confidence too low"
    # An opinion that cannot be had is no purchase.
    agent.team[0].second_opinion = lambda proposal: 1 / 0
    assert not ask(agent, monkeypatch) and "ZeroDivisionError" in incidents()[-1][1]
    # What the gate refuses anyway is refused without asking, and looking back asks nobody either.
    heard.clear()
    opinion()
    ask(agent, monkeypatch)
    heard.clear()
    held = [SimpleNamespace(pair=pair, stake_amount=20.0) for pair in ("ETH/USDT", "SHIB/USDT")]
    monkeypatch.setattr(Trade, "get_trades_proxy", lambda is_open: held if is_open else [])
    assert not agent.confirm_trade_entry(BUY.pair, "limit", 0.0002, 50_000, "GTC", NOW, "rules-v1", "long")
    assert heard == [] and last()[:2] == (0.8, "test") and "too many open trades" in last()[2]
    agent = strategy()
    opinion()
    agent.proposals["rules-v1"][BUY.pair, BUY.candle], agent.complete[BUY.pair, BUY.candle] = BUY, True
    agent.market[BUY.pair] = pd.DataFrame({"condition": "up, calm", "reach": 0.03}, index=[pd.Timestamp(BUY.candle)])
    agent.bot_loop_start(NOW)
    agent.bot_loop_start(NOW + timedelta(hours=1))
    assert heard == [] and "too many open trades" in last()[2]


def test_money_already_in_open_trades_counts_against_the_exposure_limit(monkeypatch):
    agent = strategy()
    assert ask(agent, monkeypatch)
    held = SimpleNamespace(pair="ETH/USDT", stake_amount=50.2)
    monkeypatch.setattr(Trade, "get_trades_proxy", lambda is_open: [held] if is_open else [])
    last = lambda: sqlite3.connect(journal.JOURNAL).execute("SELECT risk_reasons FROM decisions").fetchall()[-1]  # noqa: E731
    # Whether the two coins move together is not known here, and what is not known counts as a tie.
    assert not agent.confirm_trade_entry(BUY.pair, "limit", 0.001, 50_000, "GTC", NOW, "rules-v1", "long")
    assert last() == ("total exposure over the limit; linked pairs together over the limit",)
    # Known to move apart, only the plain limit on all open trades stands in the way.
    agent.market[BUY.pair]["tie ETH/USDT"] = 0.2
    assert not agent.confirm_trade_entry(BUY.pair, "limit", 0.001, 50_000, "GTC", NOW, "rules-v1", "long")
    assert last() == ("total exposure over the limit",)
    # Moving together, a second trade must fit into what is left of 75 USDT, and is sized to do so.
    agent.market[BUY.pair]["tie ETH/USDT"] = 0.9
    held.stake_amount = 50.0
    assert not agent.confirm_trade_entry(BUY.pair, "limit", 0.001, 50_000, "GTC", NOW, "rules-v1", "long")
    assert last() == ("linked pairs together over the limit",)
    asked = agent.custom_stake_amount(pair=BUY.pair, current_time=NOW, current_rate=50_000, proposed_stake=50.0)
    assert asked == 25.0 and agent.confirm_trade_entry(BUY.pair, "limit", asked / 50_000, 50_000, "GTC", NOW, "rules-v1", "long")
    # With almost nothing left it still asks for the smallest stake, so that the gate refuses and records it.
    held.stake_amount = 70.0
    assert agent.custom_stake_amount(pair=BUY.pair, current_time=NOW, current_rate=50_000, proposed_stake=50.0) == 10.0
    assert not agent.confirm_trade_entry(BUY.pair, "limit", 10 / 50_000, 50_000, "GTC", NOW, "rules-v1", "long")
    assert last() == ("linked pairs together over the limit",)


def test_what_the_gate_is_told_about_the_market_comes_from_the_past_only(monkeypatch):
    ours, theirs = invented_candles(700), invented_candles(700)
    theirs["close"] += 30 * np.cos(np.arange(700) / 7)  # another coin, moving partly with ours
    frames = {"BTC/USDT": ours, "ETH/USDT": theirs}
    feed = SimpleNamespace(
        runmode=RunMode.BACKTEST, current_whitelist=lambda: list(frames),
        get_pair_dataframe=lambda pair, timeframe: frames[pair],
    )  # fmt: skip
    agent = strategy(feed)
    agent.populate_indicators(ours.copy(), {"pair": "BTC/USDT"})
    whole = agent.market["BTC/USDT"]
    assert list(whole.columns) == ["condition", "reach", "tie ETH/USDT"]
    known = whole.iloc[-1]
    assert known["condition"].startswith("up, ") and 0 < known["reach"] < 1 and -1 <= known["tie ETH/USDT"] <= 1
    # Too little past: nothing is known, and what is not known is never read as a calm, unlinked market.
    assert whole["condition"].iloc[0] == "unknown" and whole[["reach", "tie ETH/USDT"]].iloc[0].isna().all()
    held = [SimpleNamespace(pair="ETH/USDT", stake_amount=40.0)]
    reach, condition, linked = agent._facts("BTC/USDT", whole.index[0], held)
    assert condition == "unknown" and linked == 40.0 and not reach > 0
    assert risk.sized(agent.limits, reach, condition) == 0
    # Whatever happens after an hour changes nothing of what was said at that hour.
    cut = 600
    for frame in frames.values():
        frame.loc[cut:, ["open", "high", "low", "close"]] *= 3
    agent.populate_indicators(ours.copy(), {"pair": "BTC/USDT"})
    pd.testing.assert_frame_equal(agent.market["BTC/USDT"].iloc[:cut], whole.iloc[:cut])
    assert not agent.market["BTC/USDT"].iloc[cut:].equals(whole.iloc[cut:])


def test_a_missing_hour_marks_every_window_that_contains_it():
    agent, candles = strategy(), invented_candles(WINDOW + 30)
    candles = candles.drop(index=WINDOW + 10).reset_index(drop=True)
    agent.populate_indicators(candles, {"pair": "BTC/USDT"})
    whole = [agent.complete["BTC/USDT", day.to_pydatetime()] for day in candles["date"]]
    # Full windows exist from row WINDOW-1 on; the gap sits between rows WINDOW+9 and WINDOW+10.
    assert whole[WINDOW - 1 : WINDOW + 10] == [True] * 11 and not any(whole[WINDOW + 10 :])
    assert not any(whole[: WINDOW - 1])


def test_an_hour_that_freqtrade_invented_marks_its_windows_too():
    agent, candles = strategy(), invented_candles(WINDOW + 30)
    candles.loc[WINDOW + 10, "volume"] = 0  # how Freqtrade fills a missing hour
    agent.populate_indicators(candles, {"pair": "BTC/USDT"})
    whole = [agent.complete["BTC/USDT", day.to_pydatetime()] for day in candles["date"]]
    assert whole[WINDOW - 1 : WINDOW + 10] == [True] * 11 and not any(whole[WINDOW + 10 :])


def test_a_failing_gate_refuses_and_records_the_incident(monkeypatch):
    agent = strategy()
    agent.live = True
    # The strategy's own name for the kill-switch check stops working.
    monkeypatch.setitem(type(agent).confirm_trade_entry.__globals__, "stopped", None)
    assert not ask(agent, monkeypatch)
    assert incidents()[0][0] == "risk gate"


def test_weakening_the_stop_loss_is_recorded():
    agent = strategy()
    with pytest.raises(ValueError):
        agent.stoploss = -0.9
    assert incidents() == [("stop loss", "something tried to set it to -0.9")]


def test_an_unsafe_configuration_is_recorded(monkeypatch, tmp_path):
    unsafe = tmp_path / "config.json"
    unsafe.write_text(json.dumps(safety.effective_config() | {"dry_run": False}))
    monkeypatch.setattr("sys.argv", ["safety", str(unsafe)])
    assert safety.main() == 1 and incidents() == [("safety", "dry_run must be exactly true")]


HOUR = timedelta(hours=1)


@pytest.mark.parametrize(
    ("newest", "after_start", "quiet"),
    [
        ([NOW - 2 * HOUR, NOW - 2 * HOUR], 99, False),  # closed an hour ago
        ([NOW - 4 * HOUR, NOW - 4 * HOUR], 99, False),  # closed exactly 3 hours ago
        ([NOW - 2 * HOUR, NOW - 5 * HOUR], 99, True),  # one pair has gone quiet
        ([None, None], 2, False),  # just started, nothing has arrived yet
        ([None, NOW - 2 * HOUR], 4, True),  # one pair never arrived
        ([NOW - 50 * HOUR], 1, False),  # old data, but the program has only just started
        ([], 1, True),  # no pair at all is not a healthy state
    ],
)
def test_silence_is_measured_from_the_last_candle_or_the_start(newest, after_start, quiet):
    assert silent(newest, NOW - after_start * HOUR, NOW, Limits()) is quiet


class Feed:
    runmode = RunMode.DRY_RUN

    def __init__(self, newest):
        self.newest = newest

    def current_whitelist(self):
        return ["BTC/USDT"]

    def get_analyzed_dataframe(self, pair, timeframe):
        return DataFrame({"date": [self.newest]}), None


def test_a_quiet_market_switches_live_buying_off(monkeypatch):
    agent = strategy(Feed(None))
    assert agent.live
    later = agent.started + 5 * HOUR
    agent.dp.newest = later - 2 * HOUR
    agent.bot_loop_start(later)
    assert not risk.stopped()
    agent.dp.newest = later - 6 * HOUR
    agent.bot_loop_start(later)
    assert "no new OKX candle" in risk.stopped() and incidents()[0][0] == "watchdog"
    assert not ask(agent, monkeypatch)


def test_the_switch_is_worked_by_hand(monkeypatch, capsys):
    for words, shown in ((["stop", "going", "away"], "going away"), (["status"], "OFF"), (["resume"], "on.")):
        monkeypatch.setattr("sys.argv", ["risk", *words])
        assert risk.main() == 0 and shown in capsys.readouterr().out
    assert not risk.STOP.exists()
