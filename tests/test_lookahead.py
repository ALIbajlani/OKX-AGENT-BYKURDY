import pytest
from freqtrade.data.history import get_datahandler
from freqtrade.enums import CandleType
from test_agent import noisy_candles
from test_backtest import instruments  # noqa: F401

from okx_agent import journal, lookahead
from okx_agent.risk import Limits


PEEKER = """
from freqtrade.strategy import IStrategy


class Peeker(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1h"
    can_short = False
    startup_candle_count = 400
    minimal_roi = {}
    stoploss = -0.05

    def populate_indicators(self, dataframe, metadata):
        # The cheat: it knows where the next candle closes.
        dataframe["next_up"] = dataframe["close"].shift(-1) > dataframe["close"]
        return dataframe

    def populate_entry_trend(self, dataframe, metadata):
        dataframe.loc[dataframe["next_up"] & (dataframe.index % 12 == 0), "enter_long"] = 1
        return dataframe

    def populate_exit_trend(self, dataframe, metadata):
        dataframe.loc[~dataframe["next_up"], "exit_long"] = 1
        return dataframe
"""


@pytest.fixture
def data(tmp_path):
    folder = tmp_path / "okx"
    folder.mkdir()
    for pair in Limits.pairs:
        get_datahandler(folder, "feather").ohlcv_store(pair, "1h", noisy_candles(), CandleType.SPOT)
    return folder


def test_honest_strategies_pass_and_nothing_reaches_the_journal(data, instruments):  # noqa: F811
    for strategy in ("EmaCrossDemo", "AgentStrategy"):
        found = lookahead.check(strategy, data=data, instruments=instruments)
        assert found["enough"] and not found["looks_ahead"], found
        assert found["changed"] == {"entries": 0, "exits": 0, "columns": []}
        assert lookahead.report(found).startswith("CLEAN")
    assert not journal.JOURNAL.exists()


def test_a_strategy_that_reads_the_next_candle_is_caught(tmp_path, data, instruments):  # noqa: F811
    (tmp_path / "Peeker.py").write_text(PEEKER)
    found = lookahead.check("Peeker", data=data, instruments=instruments, folder=tmp_path)
    assert found["enough"] and found["looks_ahead"]
    assert "next_up" in found["changed"]["columns"] or found["changed"]["entries"] + found["changed"]["exits"] > 0
    assert lookahead.report(found).startswith("LOOKS AHEAD")


def test_too_few_trades_are_not_called_clean(data, instruments):  # noqa: F811
    found = lookahead.check("EmaCrossDemo", days=2, data=data, instruments=instruments)
    assert not found["enough"] and lookahead.report(found).startswith("NOT CHECKED")
