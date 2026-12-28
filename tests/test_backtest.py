"""Runs the real Freqtrade engine on invented prices. Proves the plumbing, not the strategy."""

import json
import sys

import numpy as np
import pandas as pd
import pytest
from freqtrade.data.history import get_datahandler
from freqtrade.enums import CandleType

from okx_agent import backtest, safety
from okx_agent.risk import Limits


sys.path.append(str(safety.DEFAULT_CONFIG.parent / "strategies"))
from EmaCrossDemo import EmaCrossAnalyst  # noqa: E402


def invented_candles(hours=1500):
    # Waves on a line rising enough for crosses to happen above the 200-hour average.
    hour = np.arange(hours)
    close = 1000 + hour * 0.4 + 40 * np.sin(hour / 40)
    opened = np.concatenate([[close[0]], close[:-1]])
    return pd.DataFrame(
        {
            "date": pd.date_range("2026-01-01", periods=hours, freq="h", tz="UTC"),
            "open": opened,
            "high": np.maximum(opened, close) + 1,
            "low": np.minimum(opened, close) - 1,
            "close": close,
            "volume": 10.0,
        }
    )


@pytest.fixture
def instruments(tmp_path):
    listed = [
        {
            "instId": f"{coin}-USDT", "instType": "SPOT", "baseCcy": coin, "quoteCcy": "USDT",
            "lotSz": "0.00000001", "minSz": "0.00001", "tickSz": "0.1", "state": "live",
        }
        for coin in ("BTC", "ETH")
    ]  # fmt: skip
    path = tmp_path / "instruments.json"
    path.write_text(json.dumps({"code": "0", "data": listed}))
    return path


def test_backtest_runs_offline_and_charges_costs(tmp_path, instruments, monkeypatch):
    def no_network(*args, **kwargs):
        raise AssertionError("the backtest tried to use the network")

    monkeypatch.setattr("socket.getaddrinfo", no_network)
    from test_agent import noisy_candles  # that file reads this one, so it is read here and not at the top

    data = tmp_path / "okx"
    data.mkdir()
    for pair in Limits.pairs:
        # Prices with noise in them: behind the gate, a line as smooth as the other invented one is never bought.
        get_datahandler(data, "feather").ohlcv_store(pair, "1h", noisy_candles(), CandleType.SPOT)

    options = ["--strategy", "AgentStrategy", "--datadir", str(data), "--export", "none", "--cache", "none"]
    done = backtest.run(options, instruments)
    trades = done.all_bt_content["AgentStrategy"]["results"]

    assert len(trades) > 0 and not trades["is_short"].any()
    cost = float(backtest.COST)
    expected = trades["close_rate"] * (1 - cost) / (trades["open_rate"] * (1 + cost)) - 1
    assert trades["profit_ratio"].to_numpy() == pytest.approx(expected.to_numpy(), abs=1e-4)


def test_missing_instruments_file_says_what_to_do(tmp_path):
    with pytest.raises(FileNotFoundError, match="instType=SPOT"):
        backtest.run(["--strategy", "EmaCrossDemo"], tmp_path / "none.json")


def test_the_demos_analyst_proposes_at_the_crosses_and_reads_only_the_last_400_hours():
    analyst, full = EmaCrossAnalyst(), invented_candles()
    said = {end: analyst.propose("BTC/USDT", full[:end]) for end in range(400, 1500)}
    bought = [p for p in said.values() if p.action == "buy"]
    sold = [p for p in said.values() if p.action == "sell"]
    assert bought and sold and len(bought) < 40 and len(sold) < 40  # a cross is one hour, not a state that lasts
    for p in bought:
        e = p.evidence
        assert p.confidence == 0.8 and e["ema20"] > e["ema50"] and e["ema20_before"] <= e["ema50_before"] and e["close"] > e["ema200"]
    for p in sold:
        assert p.evidence["ema20"] <= p.evidence["ema50"] and p.evidence["ema20_before"] > p.evidence["ema50_before"]
    # What it says of an hour depends on the 400 hours before it and on nothing else: not on later hours, not on earlier ones.
    for end in range(600, 1500, 90):
        assert analyst.propose("BTC/USDT", full[end - 400 : end]) == said[end]
    assert analyst.propose("BTC/USDT", full[:399]).action == "hold"


def test_a_saved_result_is_never_handed_back_in_place_of_a_run(instruments):
    # Freqtrade's saved results do not know the gate or the risk limits, so they would outlive a change to them.
    config, _ = backtest.prepare(["--strategy", "EmaCrossDemo"], instruments)
    assert config["backtest_cache"] == "none"


# --- The line of the kept-aside period: a plain backtest stops at it


CUT = pd.Timestamp("2026-02-10", tz="UTC")
EDGE = int(CUT.timestamp())


def crossings():
    import sqlite3

    from okx_agent import journal

    if not journal.JOURNAL.exists():
        return []
    return sqlite3.connect(journal.JOURNAL).execute("SELECT what FROM incidents WHERE source='kept-aside line'").fetchall()


def test_a_backtest_without_a_time_range_ends_at_the_line():
    assert backtest.within(["--strategy", "X"], CUT) == ["--strategy", "X", "--timerange", f"-{EDGE}"]
    assert crossings() == []


@pytest.mark.parametrize("asked", ["20260101-20260601", "20260101-", "1767225600-1780272000"])
def test_a_time_range_that_runs_past_the_line_is_ended_there(asked):
    assert backtest.within(["--timerange", asked, "--strategy", "X"], CUT) == ["--timerange", f"1767225600-{EDGE}", "--strategy", "X"]
    assert backtest.within([f"--timerange={asked}"], CUT) == [f"--timerange=1767225600-{EDGE}"]
    assert backtest.within(["--timerange", "-20260601"], CUT) == ["--timerange", f"-{EDGE}"]


def test_a_time_range_before_the_line_stays_as_it_was_asked():
    asked = ["--strategy", "X", "--timerange", "20260101-20260210"]
    assert backtest.within(asked, CUT) == asked and backtest.within(asked, None) == asked


def test_a_time_range_that_lies_in_the_kept_aside_period_is_refused():
    with pytest.raises(ValueError, match="kept-aside period, which begins on 2026-02-10"):
        backtest.within(["--timerange", "20260210-20260301"], CUT)
    assert crossings() == []


@pytest.mark.parametrize("asked", [["--timerange", "20260101-20260601"], ["--timerange", "20260215-"], []])
def test_the_explicit_option_crosses_the_line_and_is_written_down_as_an_incident(asked):
    options = ["--strategy", "X", *asked, backtest.BEYOND]
    # The option is ours, not Freqtrade's: it never reaches the engine.
    assert backtest.within(options, CUT, "X") == ["--strategy", "X", *asked]
    (what,), = crossings()
    assert what.startswith("X was run past the line of the kept-aside period (2026-02-10)")


def test_the_explicit_option_is_no_incident_when_the_range_ends_before_the_line():
    assert backtest.within(["--timerange", "20260101-20260201", backtest.BEYOND], CUT) == ["--timerange", "20260101-20260201"]
    assert crossings() == []


def test_the_line_is_the_written_one_and_else_the_one_the_candles_give():
    from okx_agent import evaluate

    candles = [invented_candles(3000)]
    worked_out = backtest.line(candles)
    assert worked_out == evaluate.periods({"a": candles[0]})[1] and backtest.line([invented_candles(300)]) is None
    evaluate.KEPT.write_text(json.dumps({"from": "2026-02-10"}))
    assert backtest.line(candles) == CUT and backtest.line() == CUT
    evaluate.KEPT.write_text("{}")
    with pytest.raises(ValueError, match="does not say where"):
        backtest.line(candles)  # a line that cannot be read is not a missing line


def test_the_command_hands_the_engine_a_range_that_ends_at_the_line(tmp_path, monkeypatch, capsys):
    from okx_agent import evaluate

    data = tmp_path / "okx"
    data.mkdir()
    for pair in safety.effective_config()["exchange"]["pair_whitelist"]:
        get_datahandler(data, "feather").ohlcv_store(pair, "1h", invented_candles(), CandleType.SPOT)
    evaluate.KEPT.write_text(json.dumps({"from": "2026-02-10"}))
    handed = []

    def stop_here(options):
        handed.append(options)
        raise ValueError("far enough")

    monkeypatch.setattr(backtest, "run", stop_here)
    monkeypatch.setattr(sys, "argv", ["backtest", "--strategy", "EmaCrossDemo", "--datadir", str(data)])
    assert backtest.main() == 1
    assert handed == [["--strategy", "EmaCrossDemo", "--datadir", str(data), "--timerange", f"-{EDGE}"]]
    assert "stops at 2026-02-10" in capsys.readouterr().out and crossings() == []
    monkeypatch.setattr(sys, "argv", ["backtest", "--strategy", "EmaCrossDemo", "--datadir", str(data), backtest.BEYOND])
    assert backtest.main() == 1
    assert handed[1] == ["--strategy", "EmaCrossDemo", "--datadir", str(data)] and len(crossings()) == 1


def test_a_range_given_twice_or_shortened_cannot_slip_past_the_line():
    """Freqtrade takes the last of two ranges and a shortened name: once only the first, whole one was looked at."""
    with pytest.raises(ValueError, match="more than once"):
        backtest.within(["--timerange", "20260401-20260501", "--timerange", "20260601-20260801"], CUT)
    with pytest.raises(ValueError, match="more than once"):
        backtest.within(["--timerange=20260401-20260501", "--timerang", "20260601-20260801"], CUT)
    assert backtest.within(["--timerang", "-20260601"], CUT) == ["--timerange", f"-{EDGE}"]
    assert backtest.within(["--timer=-20260601"], CUT) == [f"--timerange=-{EDGE}"]
    assert backtest.within(["--timeframe", "1h"], CUT) == ["--timeframe", "1h", "--timerange", f"-{EDGE}"]
    with pytest.raises(ValueError, match="needs a range"):
        backtest.within(["--strategy", "X", "--timerange"], CUT)
