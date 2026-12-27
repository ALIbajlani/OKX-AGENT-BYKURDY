import sqlite3
import sys

import numpy as np
import pandas as pd
import pytest
from freqtrade.data.history import get_datahandler
from freqtrade.enums import CandleType
from test_agent import noisy_candles
from test_backtest import instruments  # noqa: F401

from okx_agent import backtest, evaluate, journal, lookahead, safety
from okx_agent.analyst import WINDOW
from okx_agent.risk import Limits


STRATEGIES = safety.DEFAULT_CONFIG.parent / "strategies"
sys.path.append(str(STRATEGIES))
from AgentSlowTrend import SlowTrendAnalyst  # noqa: E402


def candles(close):
    dates = pd.date_range("2026-01-01", periods=len(close), freq="h", tz="UTC")
    return pd.DataFrame({"date": dates, "close": np.asarray(close, dtype=float)})


def test_it_buys_only_a_new_week_high_in_a_rising_market():
    analyst, rising = SlowTrendAnalyst(), 1000 + np.arange(500) * 0.5
    found = analyst.propose("BTC/USDT", candles(rising))
    assert (found.action, found.confidence) == ("buy", 1.0) and found.candle == candles(rising)["date"].iloc[-1]
    assert found.evidence["high168"] == rising[-2] and found.evidence["low48"] == rising[-49]
    # One hour short of the past it needs, it proposes nothing.
    short = analyst.propose("BTC/USDT", candles(rising[: WINDOW - 1]))
    assert (short.action, short.reason) == ("hold", f"needs {WINDOW} candles")
    # A rising market, but the newest close is no new high: it waits.
    paused = np.append(rising, rising[-1] - 2)
    assert analyst.propose("BTC/USDT", candles(paused)).action == "hold"
    # A jump to a new high while the long average still falls is not bought.
    jump = np.append(2000 - np.arange(500) * 0.5, 1900)
    found = analyst.propose("BTC/USDT", candles(jump))
    assert found.action == "hold" and found.confidence == pytest.approx(2 / 3) and "EMA200 above" not in found.reason
    assert found.confidence < Limits.min_confidence  # the risk gate would refuse it as well


def test_it_leaves_at_a_two_day_low_and_reads_nothing_older_than_its_window():
    analyst, rising = SlowTrendAnalyst(), 1000 + np.arange(500) * 0.5
    fallen = np.append(rising, rising[-48] - 0.01)
    found = analyst.propose("BTC/USDT", candles(fallen))
    assert (found.action, found.reason) == ("sell", "close below the lowest close of the last 48 hours")
    assert analyst.propose("BTC/USDT", candles(np.append(rising, rising[-48] + 0.01))).action == "hold"
    whole = candles(np.concatenate([np.full(300, 5000.0), fallen]))
    assert analyst.propose("BTC/USDT", whole) == analyst.propose("BTC/USDT", whole.iloc[-WINDOW:])


@pytest.fixture
def data(tmp_path):
    folder = tmp_path / "okx"
    folder.mkdir()
    for pair in ("BTC/USDT", "ETH/USDT"):
        get_datahandler(folder, "feather").ohlcv_store(pair, "1h", noisy_candles(), CandleType.SPOT)
    return folder


def test_its_trades_pass_the_same_risk_gate_and_journal(data, instruments):  # noqa: F811
    options = ["--strategy", "AgentSlowTrend", "--datadir", str(data), "--export", "none", "--cache", "none"]
    trades = backtest.run(options, instruments).all_bt_content["AgentSlowTrend"]["results"]
    db = sqlite3.connect(journal.JOURNAL)
    db.row_factory = sqlite3.Row
    rows = db.execute("SELECT * FROM decisions").fetchall()
    db.close()
    approved = [row for row in rows if row["approved"]]
    assert len(trades) == len(approved) > 0 and {row["analyst"] for row in rows} == {"rules-v2"}
    assert all(row["confidence"] == 1.0 and "high168" in row["evidence"] for row in approved)
    assert set(trades["exit_reason"]) <= {"exit_signal", "stop_loss", "force_exit"}
    assert trades["stake_amount"].max() <= Limits.max_stake + 1e-9


def test_it_does_not_look_ahead(data, instruments):  # noqa: F811
    found = lookahead.check("AgentSlowTrend", days=60, trades=4, data=data, instruments=instruments)
    assert found["enough"] and not found["looks_ahead"], found


def test_the_version_follows_the_strategy_files_it_builds_on(tmp_path, monkeypatch):
    base, child, other = tmp_path / "Base.py", tmp_path / "Child.py", tmp_path / "Other.py"
    base.write_text("LIMIT = 1\n")
    child.write_text("from Base import LIMIT\n")
    other.write_text("LIMIT = 2\n")
    before = evaluate.version(child), evaluate.version(base)
    assert before[0] != before[1] and evaluate._sources(child) == [child, base]
    other.write_text("LIMIT = 3\n")
    assert (evaluate.version(child), evaluate.version(base)) == before  # a strategy it does not use
    base.write_text("LIMIT = 4\n")
    assert evaluate.version(child) != before[0] and evaluate.version(base) != before[1]
    # The shared gate and the market labels are part of every strategy's version.
    package = tmp_path / "package"
    package.mkdir()
    for name in ("analyst.py", "risk.py", "gated.py", "regime.py"):
        (package / name).write_text(f"# {name}\n")
    monkeypatch.setattr(evaluate, "PACKAGE", package)
    seen = [evaluate.version(child)]
    for name in ("gated.py", "regime.py", "risk.py"):
        (package / name).write_text(f"# {name}, changed\n")
        seen.append(evaluate.version(child))
    assert len(set(seen)) == 4
