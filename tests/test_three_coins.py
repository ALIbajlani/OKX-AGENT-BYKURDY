"""Every coin after the second joins the same two seats and the same limits; none brings a seat of its own."""

import json
import sqlite3

import pandas as pd
from freqtrade.data.history import get_datahandler
from freqtrade.enums import CandleType
from test_new_generation import invented, ran

from okx_agent import backtest, journal, safety
from okx_agent.risk import Limits


def test_the_configuration_trades_exactly_the_pairs_of_the_limits():
    assert tuple(safety.effective_config()["exchange"]["pair_whitelist"]) == Limits.pairs
    assert {"SHIB/USDT", "SOL/USDT", "XRP/USDT", "DOGE/USDT"} <= set(Limits.pairs)
    assert len(set(Limits.pairs)) == len(Limits.pairs) == 6


def world(tmp_path, prices):
    """A price folder and the exchange's rules for every coin of the limits."""
    folder = tmp_path / "okx"
    folder.mkdir()
    for pair in Limits.pairs:
        get_datahandler(folder, "feather").ohlcv_store(pair, "1h", prices(pair), CandleType.SPOT)
    listed = [
        {
            "instId": pair.replace("/", "-"), "instType": "SPOT", "baseCcy": pair.split("/")[0], "quoteCcy": "USDT",
            "lotSz": "0.00000001", "minSz": "0.00001", "tickSz": "0.1", "state": "live",
        }
        for pair in Limits.pairs
    ]  # fmt: skip
    rules = tmp_path / "three.json"
    rules.write_text(json.dumps({"code": "0", "data": listed}))
    return folder, rules


def within_the_limits(trades):
    for moment in sorted({*trades["open_date"], *trades["close_date"]}):
        held = trades[(trades["open_date"] <= moment) & (trades["close_date"] > moment)]
        assert len(held) <= Limits.max_open_trades and held["pair"].is_unique
        assert held["stake_amount"].sum() <= Limits.max_exposure + 1e-6
    assert trades["stake_amount"].max() <= Limits.max_stake + 1e-9 and pd.notna(trades["profit_ratio"]).all()


def test_three_coins_that_move_as_one_share_two_seats_and_one_limit_on_money(tmp_path):
    folder, rules = world(tmp_path, lambda pair: invented())
    options = ["--strategy", "AgentSlowTrend", "--datadir", str(folder), "--export", "none", "--cache", "none"]
    content = backtest.run(options, rules).all_bt_content["AgentSlowTrend"]
    trades = content["results"]
    db = sqlite3.connect(journal.JOURNAL)
    db.row_factory = sqlite3.Row
    rows = db.execute("SELECT * FROM decisions ORDER BY id").fetchall()
    db.close()
    first, second, *others = Limits.pairs
    # All of them rise in the same hours. The first two in the list take the seats, and the others never trade.
    assert set(trades["pair"]) == {first, second} and len(trades) == len([row for row in rows if row["approved"]]) > 0
    within_the_limits(trades)
    # Coins that move together are one bet, with its own smaller limit.
    for moment in sorted(set(trades["open_date"])):
        held = trades[(trades["open_date"] <= moment) & (trades["close_date"] > moment)]
        assert held["stake_amount"].sum() <= Limits.max_linked_exposure + 1e-6
    # The simulator turns the other coins away before the gate is asked. The journal still has a line for
    # each time: as many as the simulator counted, every one refused in the risk layer's own words.
    left_out = [row for row in rows if row["pair"] in others]
    assert {row["pair"] for row in left_out} == set(others)
    assert len(left_out) == content["rejected_signals"] > 0 and not [row for row in rows if not row["approved"] and row["pair"] not in others]
    for row in left_out:
        assert not row["approved"] and "too many open trades" in row["risk_reasons"].split("; ") and row["action"] == "buy"
        hour = pd.Timestamp(row["candle"]) + pd.Timedelta(hours=1)
        held = trades[(trades["open_date"] <= hour) & (trades["close_date"] > hour)]
        assert set(held["pair"]) == {first, second}
    assert len({(row["pair"], row["candle"]) for row in rows}) == len(rows)


def test_the_third_coin_trades_when_a_seat_is_free(tmp_path):
    def prices(pair):
        usual = invented()
        if pair != Limits.pairs[0]:
            return usual
        # The first coin of the list stands still, so it never asks for a seat.
        return usual.assign(open=1000.0, close=1000.0, high=1000.5, low=999.5)

    trades, rows = ran("AgentSlowTrend", *world(tmp_path, prices))
    assert set(trades["pair"]) == set(Limits.pairs[1:3]) and (trades["pair"] == Limits.pairs[2]).sum() > 0
    within_the_limits(trades)
