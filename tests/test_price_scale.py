"""A coin priced in millionths of a dollar gets the same answers as the same market priced in thousands. Invented prices."""

import json
import sys

import pandas as pd
import pytest
from freqtrade.data.history import get_datahandler
from freqtrade.enums import CandleType
from test_agent import noisy_candles
from test_backtest import instruments  # noqa: F401
from test_new_generation import invented, ran

from okx_agent import intelligence, safety
from okx_agent.analyst import RuleAnalyst, plain
from okx_agent.risk import Limits


sys.path.append(str(safety.DEFAULT_CONFIG.parent / "strategies"))
from AgentCommittee import CommitteeAnalyst  # noqa: E402
from AgentSlowTrend import SlowTrendAnalyst  # noqa: E402
from RegimeTrend import RegimeTrendAnalyst  # noqa: E402
from SlowTrend4h import FourHourTrendAnalyst  # noqa: E402
from SlowTrendTrail import TrailExitAnalyst  # noqa: E402
from SqueezeBreakout import SqueezeBreakoutAnalyst  # noqa: E402


TINY = 7e-9  # turns a price of 1000 into 0.000007


def test_evidence_keeps_the_digits_that_count_whatever_the_price():
    kept = plain({"btc": 98613.123456789012, "shib": 0.000006992123456789, "third": 1 / 3, "whole": 7})
    assert kept == {"btc": 98613.1234568, "shib": 6.99212345679e-06, "third": 0.333333333333, "whole": 7.0}
    assert all(type(value) is float for value in kept.values())
    # Six decimals would have made these two prices the same number.
    assert plain({"a": 0.000006992})["a"] != plain({"a": 0.000006995})["a"] and round(0.000006992, 6) == round(0.000006995, 6)


@pytest.mark.parametrize(
    "make, prices",
    [
        (RuleAnalyst, noisy_candles), (SlowTrendAnalyst, invented), (RegimeTrendAnalyst, invented), (SqueezeBreakoutAnalyst, invented),
        (CommitteeAnalyst, invented), (TrailExitAnalyst, invented), (FourHourTrendAnalyst, invented),
    ],
)  # fmt: skip
def test_every_analyst_answers_the_same_on_a_tiny_price(make, prices):
    usual = prices()
    tiny = usual.assign(**{name: usual[name] * TINY for name in ("open", "high", "low", "close")})
    one, other, said = make(), make(), []
    for end in range(400, len(usual) + 1):
        large, small = one.propose("BTC/USDT", usual.iloc[:end]), other.propose("BTC/USDT", tiny.iloc[:end])
        assert (small.action, small.reason) == (large.action, large.reason), (end, large, small)
        assert small.confidence == pytest.approx(large.confidence)
        said.append(small.action)
    # And it does find something to buy and something to leave there, so the comparison is not of silence.
    assert said.count("buy") >= 3 and said.count("sell") >= 3


def test_the_market_picture_keeps_a_tiny_price_whole():
    usual = noisy_candles()
    tiny = usual.assign(**{name: usual[name] * TINY for name in ("open", "high", "low", "close")})
    now = usual["date"].iloc[-1] + pd.Timedelta(hours=1)
    large, small = intelligence.picture("BTC/USDT", usual, now), intelligence.picture("SHIB/USDT", tiny, now)
    assert small["price"] == pytest.approx(tiny["close"].iloc[-1], rel=1e-6) and 0 < small["price"] < 0.0001
    # Everything that is a share of the price is the same for both.
    for part in ("change", "trend", "volatility"):
        assert small[part] == pytest.approx(large[part]) if part == "change" else small[part]["label"] == large[part]["label"]
    said = intelligence.words({"taken": now.isoformat(), "source": "a test", "pairs": {"BTC/USDT": large, "SHIB/USDT": small}})
    assert f"BTC/USDT: {large['price']:,.2f} USDT" in said and "SHIB/USDT: 0.0000" in said and "e-0" not in said and "SHIB/USDT: 0.00 USDT" not in said


def stored(folder, prices):
    folder.mkdir()
    for pair in Limits.pairs:
        get_datahandler(folder, "feather").ohlcv_store(pair, "1h", prices, CandleType.SPOT)
    return folder


def test_a_tiny_priced_coin_trades_through_the_gate_as_the_same_market_priced_in_thousands(tmp_path, instruments):  # noqa: F811
    usual = invented()
    # Twelve decimals keep it the same market. (At the exchange's nine the prices themselves differ by a
    # hundredth of a percent, which is another market: one sale of the invented one falls on another day.)
    tiny = usual.assign(**{name: (usual[name] * TINY).round(12) for name in ("open", "high", "low", "close")})
    # The exchange's own rules for such a coin, as OKX lists them for SHIB: whole coins, at least a hundred thousand.
    listed = [
        {"instId": f"{coin}-USDT", "instType": "SPOT", "baseCcy": coin, "quoteCcy": "USDT", "lotSz": "1", "minSz": "100000", "tickSz": "0.000000001", "state": "live"}
        for coin in ("BTC", "ETH")
    ]  # fmt: skip
    small_rules = tmp_path / "small.json"
    small_rules.write_text(json.dumps({"code": "0", "data": listed}))
    large, _ = ran("AgentSlowTrend", stored(tmp_path / "large", usual), instruments)
    small, rows = ran("AgentSlowTrend", stored(tmp_path / "small", tiny), small_rules)
    assert len(small) == len(large) > 0 and (small["open_date"] == large["open_date"]).all() and (small["close_date"] == large["close_date"]).all()
    assert (small["exit_reason"] == large["exit_reason"]).all() and small["stake_amount"].max() <= Limits.max_stake + 1e-9
    # Whole coins and another price step, so the results agree to a hundredth of a percent, not to the last digit.
    assert (small["profit_ratio"] - large["profit_ratio"]).abs().max() < 0.0001
    assert small["open_rate"].between(0.000005, 0.00002).all() and (small["amount"] > 100000).all() and (small["amount"] % 1 == 0).all()
    # The journal keeps the prices whole.
    newest = [json.loads(row["evidence"]) for row in rows if row["approved"]][-1]
    assert 0 < newest["high168"] < newest["close"] < 0.0001 and len(f"{newest['close']:.12g}") > 8
