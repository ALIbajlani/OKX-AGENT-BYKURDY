import numpy as np
import pandas as pd
import pytest

from okx_agent.replay import Plan, happened, simulate


PLAN = Plan(stop=0.05, target=0.05, hours=24, cost=0.003)


def candles(count=600, move=0.0, noise=0.004, seed=1):
    rng = np.random.default_rng(seed)
    close = 100 * np.exp(np.cumsum(move + rng.normal(0, noise, count)))
    return pd.DataFrame(
        {
            "date": pd.date_range("2026-01-01", periods=count, freq="h", tz="UTC"),
            "high": close * 1.002,
            "low": close * 0.998,
            "close": close,
        }
    )


def test_the_same_question_gets_the_same_answer_and_shares_add_up():
    one, two = simulate(candles(), PLAN), simulate(candles(), PLAN)
    assert one == two
    assert one["target"] + one["stop"] + one["neither"] == pytest.approx(1)
    assert len(one["bands"]) == 5 and len(one["bands"][0]) == PLAN.hours


def test_direction_of_the_past_decides_the_answer():
    up = simulate(candles(move=0.004), PLAN)
    down = simulate(candles(move=-0.004), PLAN)
    assert up["target"] > 0.8 and up["verdict"] == "strongly_target" and up["gain"] > 0
    assert down["stop"] > 0.8 and down["verdict"] == "strongly_stop" and down["gain"] < 0


def test_still_prices_never_finish_and_only_lose_the_cost():
    still = simulate(candles(noise=0), PLAN)
    assert still["neither"] == 1 and still["verdict"] == "rarely_finishes"
    assert still["gain"] == pytest.approx(-PLAN.cost)


def test_too_little_past_is_refused():
    with pytest.raises(ValueError, match="candles before"):
        simulate(candles(479), PLAN)


def flat_then(low, high, close=100.0):
    frame = candles(30, noise=0)
    frame.loc[3, ["low", "high", "close"]] = [low, high, close]
    return frame


@pytest.mark.parametrize(
    ("low", "high", "outcome", "gain"),
    [
        (99, 106, "target", 0.047),
        (94, 101, "stop", -0.053),
        (94, 106, "stop", -0.053),  # both inside one candle: count the loss
        (99, 101, "neither", -0.003),
    ],
)
def test_what_really_happened(low, high, outcome, gain):
    result = happened(flat_then(low, high), [0], PLAN)
    assert result[outcome] == result["count"] == 1
    assert result["gain"] == pytest.approx(gain)


def test_an_entry_without_a_full_future_is_left_out():
    assert happened(candles(30), [6], PLAN) is None
    assert happened(candles(30), [5, 6], PLAN)["count"] == 1
