import json

import pandas as pd
import pytest
from freqtrade.data.history import get_datahandler
from freqtrade.enums import CandleType
from test_agent import noisy_candles

from okx_agent import intelligence, regime


HOUR = pd.Timedelta(hours=1)


def just_after(candles):
    return candles["date"].iloc[-1] + HOUR


def test_a_picture_is_computed_from_the_candles_and_says_when_it_was_taken():
    candles = noisy_candles()
    now = just_after(candles)
    found = intelligence.picture("BTC/USDT", candles, now)
    close = candles["close"]
    assert found["usable"] and found["problems"] == []
    assert found["newest_candle"] == candles["date"].iloc[-1].isoformat() and found["age_hours"] == 0
    assert found["price"] == pytest.approx(close.iloc[-1], abs=1e-4)
    assert found["change"]["24h"] == pytest.approx(close.iloc[-1] / close.iloc[-25] - 1, abs=1e-6)
    assert found["change"]["30d"] == pytest.approx(close.iloc[-1] / close.iloc[-721] - 1, abs=1e-6)
    # The same words the experiments use for the market, so results can be looked up by them.
    assert f"{found['trend']['label']}, {found['volatility']['label']}" == regime.label(candles).iloc[-1]
    assert found["volatility"]["hourly_24h"] == pytest.approx(close.pct_change().iloc[-24:].std(), abs=1e-6)
    day = (candles["volume"] * close).iloc[-24:].sum()
    assert found["volume"]["usdt_24h"] == pytest.approx(day, rel=1e-6)
    assert found["volume"]["label"] == "usual" and 0.8 < found["volume"]["against_usual"] < 1.25
    json.dumps(found, allow_nan=False)  # an AI reads this as text, and "NaN" is not a number


def test_volume_far_from_usual_is_named():
    candles = noisy_candles()
    thin, heavy = candles.copy(), candles.copy()
    thin.loc[thin.index[-24:], "volume"] *= 0.2
    heavy.loc[heavy.index[-24:], "volume"] *= 5
    now = just_after(candles)
    assert intelligence.picture("BTC/USDT", thin, now)["volume"]["label"] == "thin"
    assert intelligence.picture("BTC/USDT", heavy, now)["volume"]["label"] == "heavy"


def test_old_holed_or_short_data_is_said_to_be_unusable():
    candles = noisy_candles()
    old = intelligence.picture("BTC/USDT", candles, just_after(candles) + pd.Timedelta(days=27))
    assert not old["usable"] and old["age_hours"] == 27 * 24
    assert old["problems"] == ["the newest candle closed 648 hours before the time asked about"]

    holed = candles.drop(index=range(len(candles) - 100, len(candles) - 90)).reset_index(drop=True)
    found = intelligence.picture("BTC/USDT", holed, just_after(candles))
    assert not found["usable"] and found["problems"] == ["10 hours are missing in the last 30 days"]

    short = intelligence.picture("BTC/USDT", candles.iloc[-200:].reset_index(drop=True), just_after(candles))
    assert not short["usable"] and "only 200 hours of history" in short["problems"][0]
    assert short["trend"]["label"] == "unknown" and short["change"]["30d"] is None
    json.dumps(short, allow_nan=False)

    nothing = intelligence.picture("BTC/USDT", candles, candles["date"].iloc[0])
    assert not nothing["usable"] and nothing["price"] is None


def test_a_picture_of_the_past_never_uses_what_came_later():
    candles = noisy_candles()
    then = candles["date"].iloc[1100]  # this candle opens then, so it has not closed yet
    past = intelligence.picture("BTC/USDT", candles, then)
    assert past == intelligence.picture("BTC/USDT", candles.iloc[:1100], then)
    assert past["newest_candle"] == candles["date"].iloc[1099].isoformat() and past["usable"]


def test_a_snapshot_covers_every_allowed_pair_and_survives_a_missing_one(tmp_path):
    candles = noisy_candles()
    get_datahandler(tmp_path, "feather").ohlcv_store("BTC/USDT", "1h", candles, CandleType.SPOT)
    found = intelligence.snapshot(just_after(candles), tmp_path)
    assert found["taken"] == just_after(candles).isoformat() and "this computer" in found["source"]
    assert found["pairs"]["BTC/USDT"]["usable"] and not found["usable"]
    assert found["pairs"]["BTC/USDT"]["flow"] is None  # no trade files here
    assert "No local OKX candles" in found["pairs"]["ETH/USDT"]["problems"][0]
    told = intelligence.words(found)
    assert "BTC/USDT" in told and "DO NOT USE" in told and "ETH/USDT" in told
    json.dumps(found, allow_nan=False)
