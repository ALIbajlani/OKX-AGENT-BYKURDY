import ast
from pathlib import Path

import pandas as pd
import pytest
from freqtrade.data.history import get_datahandler
from freqtrade.enums import CandleType

from okx_agent.execution import OrderIntent, RecordOnly
from okx_agent.market_data import LocalOkxCandles


PACKAGE = Path(__file__).parent.parent / "okx_agent"


def imports(name):
    found = set()
    for node in ast.walk(ast.parse((PACKAGE / name).read_text())):
        if isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            found |= {node.module or ""} | {f"{node.module}.{a.name}" for a in node.names}
    return " ".join(found)


def test_layers_do_not_import_each_other_or_an_exchange():
    data, orders = imports("market_data.py"), imports("execution.py")
    assert "execution" not in data and "market_data" not in orders
    for text in (data, orders):
        assert "ccxt" not in text and "freqtrade.exchange" not in text


def test_local_candles_round_trip(tmp_path):
    # Synthetic numbers: this checks file handling, not any market behaviour.
    frame = pd.DataFrame(
        {
            "date": pd.date_range("2026-01-01", periods=3, freq="h", tz="UTC"),
            "open": [1.0, 2.0, 3.0],
            "high": [2.0, 3.0, 4.0],
            "low": [0.5, 1.5, 2.5],
            "close": [1.5, 2.5, 3.5],
            "volume": [10.0, 11.0, 12.0],
        }
    )
    get_datahandler(tmp_path, "feather").ohlcv_store("BTC/USDT", "1h", frame, CandleType.SPOT)
    assert LocalOkxCandles(tmp_path).candles("BTC/USDT", "1h")["close"].tolist() == [1.5, 2.5, 3.5]


def test_missing_candles_are_an_error_not_an_empty_answer(tmp_path):
    with pytest.raises(FileNotFoundError):
        LocalOkxCandles(tmp_path).candles("BTC/USDT", "1h")


def test_record_only_execution_keeps_the_intent():
    execution, intent = RecordOnly(), OrderIntent("BTC/USDT", "buy", 50)
    order = execution.submit(intent, "decision 1")
    assert [found.intent for found in execution.book.orders.values()] == [intent]
    # Nothing is sent anywhere, so the order never leaves its first state.
    assert (order.state, order.filled, order.history) == ("new", 0.0, [])


@pytest.mark.parametrize("stake", [0, -1, float("nan"), float("inf")])
def test_bad_stakes_are_refused(stake):
    with pytest.raises(ValueError):
        OrderIntent("BTC/USDT", "buy", stake)
