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
    for strategy in ("AgentSlowTrend", "AgentStrategy"):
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


def _analysis(cut_frame, full_frame, opened_in_cut):
    """Stands where Freqtrade's finished analysis stands: one trade of the full run, and the run cut off at it."""
    from types import SimpleNamespace

    import pandas as pd

    compared = pd.Timestamp("2026-04-16 16:00", tz="UTC")
    cut = SimpleNamespace(
        compared_dt=compared, indicators={"SHIB/USDT": cut_frame},
        result={"results": pd.DataFrame({"open_date": [opened_in_cut], "close_date": [compared]})},
    )
    skipped = SimpleNamespace()  # a trade the analysis left out, as it does for one that was closed by force
    return SimpleNamespace(
        full_varHolder=SimpleNamespace(indicators={"SHIB/USDT": full_frame}), entry_varHolders=[skipped, cut], exit_varHolders=[skipped],
    )


def test_a_trade_that_only_waited_for_a_seat_is_not_called_reading_ahead():
    import pandas as pd

    compared = pd.Timestamp("2026-04-16 16:00", tz="UTC")
    full = pd.DataFrame({"close": [1.0, 2.0, 3.0, 4.0], "proposal rules-v2": ["hold", "buy", "buy", "hold"], "reach": [float("nan"), 0.03, 0.03, 0.03]})
    cut = full.iloc[:3].copy()
    # Alone, the pair was bought thirteen hours earlier: both seats were free. Every signal is the same.
    assert lookahead.by_the_gate(_analysis(cut, full, compared - pd.Timedelta(hours=13))) == {"entries": 1, "exits": 0}
    # The trade opened at the same hour: nothing differs, and nothing is counted.
    assert lookahead.by_the_gate(_analysis(cut, full, compared)) == {"entries": 0, "exits": 0}
    # A signal that differs between the two runs is reading ahead, whatever the seats: it is not excused.
    peeked = cut.assign(**{"proposal rules-v2": ["hold", "buy", "hold"]})
    assert lookahead.by_the_gate(_analysis(peeked, full, compared - pd.Timedelta(hours=13))) == {"entries": 0, "exits": 0}


def test_only_a_strategy_behind_the_gate_is_excused_and_the_report_says_what_moved(data, instruments, tmp_path):  # noqa: F811
    (tmp_path / "Peeker.py").write_text(PEEKER)
    found = lookahead.check("Peeker", data=data, instruments=instruments, folder=tmp_path)
    assert found["looks_ahead"] and found["by_the_gate"] == {"entries": 0, "exits": 0}
    found = lookahead.check("AgentStrategy", data=data, instruments=instruments)
    assert not found["looks_ahead"] and set(found["by_the_gate"]) == {"entries", "exits"}
    said = lookahead.report(found | {"by_the_gate": {"entries": 1, "exits": 0}})
    assert said.startswith("CLEAN") and "1 openings or closings fall at another hour" in said and "nothing the strategy worked out changed" in said


SNEAK = """
from freqtrade.strategy import IStrategy


class Sneak(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1h"
    can_short = False
    startup_candle_count = 400
    minimal_roi = {}
    stoploss = -0.5
    use_custom_exit = True
    later = {}

    def populate_indicators(self, dataframe, metadata):
        # The cheat leaves no column behind: the prices are put aside, and read ahead when the trade is open.
        self.later[metadata["pair"]] = dataframe.set_index("date")["close"]
        return dataframe

    def populate_entry_trend(self, dataframe, metadata):
        dataframe.loc[dataframe.index % 12 == 0, "enter_long"] = 1
        return dataframe

    def populate_exit_trend(self, dataframe, metadata):
        return dataframe

    def custom_exit(self, pair, trade, current_time, current_rate, current_profit, **kwargs):
        ahead = self.later[pair][self.later[pair].index > current_time]
        return "knows" if len(ahead) >= 3 and ahead.iloc[2] < ahead.iloc[0] else None
"""


def test_reading_ahead_that_leaves_no_column_is_caught_because_the_strategy_is_not_behind_the_gate(tmp_path, data, instruments, monkeypatch):  # noqa: F811
    (tmp_path / "Sneak.py").write_text(SNEAK)
    seen, start = [], lookahead.LookaheadAnalysis.start
    monkeypatch.setattr(lookahead.LookaheadAnalysis, "start", lambda self, progress: (seen.append(self), start(self, progress))[1])
    found = lookahead.check("Sneak", data=data, instruments=instruments, folder=tmp_path)
    assert found["enough"] and found["looks_ahead"] and found["changed"]["columns"] == [], found
    assert found["changed"]["entries"] + found["changed"]["exits"] > 0 and found["by_the_gate"] == {"entries": 0, "exits": 0}
    # The columns are the same in both runs, so only the rule "behind the gate, or not excused" caught it.
    excused = lookahead.by_the_gate(seen[0])
    assert excused["entries"] + excused["exits"] == found["changed"]["entries"] + found["changed"]["exits"]


def test_the_gate_puts_the_whole_proposal_beside_the_candles_for_the_check_to_compare(data, instruments, monkeypatch):  # noqa: F811
    seen, start = [], lookahead.LookaheadAnalysis.start
    monkeypatch.setattr(lookahead.LookaheadAnalysis, "start", lambda self, progress: (seen.append(self), start(self, progress))[1])
    lookahead.check("AgentStrategy", data=data, instruments=instruments)
    frame = next(iter(seen[0].full_varHolder.indicators.values()))
    names = {name.split(" ")[0] for name in frame.columns}
    assert {"proposal", "confidence", "evidence"} <= names
    assert frame["confidence rules-v1"].between(0, 1).all() and frame["evidence rules-v1"].str.startswith("[").all()
