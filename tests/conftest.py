import socket
import sys
import urllib.request
from contextlib import contextmanager

import pytest

from okx_agent import adviser, compare, evaluate, gated, journal, live_feed, paper, risk


LOCAL = {None, "", "localhost", "127.0.0.1", "::1", "0.0.0.0", "::"}

PLAIN = """from freqtrade.strategy import IStrategy


class Plain(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1h"
    can_short = False
    startup_candle_count = 400
    minimal_roi = {}
    stoploss = -0.05

    def populate_indicators(self, dataframe, metadata):
        return dataframe

    def populate_entry_trend(self, dataframe, metadata):
        return dataframe

    def populate_exit_trend(self, dataframe, metadata):
        return dataframe
"""


@pytest.fixture
def plain(tmp_path, monkeypatch):
    """A strategy that buys without asking the risk layer. The project keeps none, so the tests bring their own.

    `with plain() as name:` makes its folder the strategies folder for as long as the block lasts.
    """
    folder = tmp_path / "outside the gate"
    folder.mkdir()
    (folder / "Plain.py").write_text(PLAIN)

    @contextmanager
    def planted():
        with monkeypatch.context() as patch:
            patch.setattr(gated, "STRATEGIES", folder)
            patch.delitem(sys.modules, "Plain", raising=False)
            yield "Plain"
        sys.modules.pop("Plain", None)

    return planted


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """No test may reach another computer, whatever code it runs. This computer's own address stays open."""
    real = socket.getaddrinfo

    def only_here(host, *more, **how):
        name = host.decode() if isinstance(host, bytes) else host
        if name not in LOCAL and name != socket.gethostname():
            raise AssertionError(f"a test tried to reach {name!r} over the network")
        return real(host, *more, **how)

    monkeypatch.setattr(socket, "getaddrinfo", only_here)
    # Nor through a proxy of this computer, which would be reached at a local address and ask on the test's behalf.
    monkeypatch.setattr(urllib.request, "getproxies", dict)
    monkeypatch.setattr(urllib.request, "_opener", None)


@pytest.fixture(autouse=True)
def no_paper_trading(monkeypatch):
    """No test takes a real run on this computer for one of its own: whatever runs here, the tests see none.

    Whether OKX is reachable is asked over the network, and `no_network` makes that an error: a start that
    asked the real OKX once started a real `freqtrade trade` wherever OKX answered.
    """
    monkeypatch.setattr(paper, "others", lambda: [])


@pytest.fixture(autouse=True)
def own_files(tmp_path, monkeypatch):
    """No test may read or write the real journal, experiments, kill switch, local limits or kept answers of the adviser."""
    monkeypatch.setattr(journal, "JOURNAL", tmp_path / "decisions.sqlite")
    monkeypatch.setattr(journal, "EXPERIMENTS", tmp_path / "experiments.sqlite")
    monkeypatch.setattr(evaluate, "KEPT", tmp_path / "kept_aside.json")
    monkeypatch.setattr(compare, "TRIALS", tmp_path / "trials.json")
    monkeypatch.setattr(paper, "STATE", tmp_path / "paper.json")
    monkeypatch.setattr(paper, "LOGS", tmp_path / "logs")
    monkeypatch.setattr(risk, "STOP", tmp_path / "STOP")
    monkeypatch.setattr(risk, "LOCAL", tmp_path / "risk.local.json")
    monkeypatch.setattr(adviser, "ANSWERS", tmp_path / "advice.sqlite")
    monkeypatch.setattr(adviser, "asked", 0)
    monkeypatch.setattr(adviser, "quiet_until", 0.0)
    monkeypatch.setattr(adviser, "told", set())
    monkeypatch.setattr(adviser, "unusable", set())
    # The tests put their own `send` in place, and `no_model` keeps the real one out: the cost needs no yes here.
    monkeypatch.setattr(adviser, "budget", 10**6)
    monkeypatch.setattr(adviser, "tally", {"kept": 0, "new": 0, "unheard": 0})
    monkeypatch.setattr(adviser, "counting", None)


@pytest.fixture(autouse=True)
def no_okx(monkeypatch):
    """No test may ask the real OKX for funding or swap prices. A test that needs an answer puts its own `read` in place."""

    def refuse(*_, **__):
        raise AssertionError("a test tried to reach OKX")

    live_feed.reset()
    monkeypatch.setattr(live_feed, "read", refuse)
    monkeypatch.setattr(live_feed, "wait", lambda _: None)
    monkeypatch.setattr(live_feed, "_start", lambda: None)
    yield
    live_feed.reset()


@pytest.fixture(autouse=True)
def no_model(monkeypatch):
    """No test may ask the real model: it costs money. A test that needs an answer puts its own `send` in place."""

    def refuse(*_):
        raise AssertionError("a test tried to ask the real model")

    monkeypatch.setattr(adviser, "send", refuse)
    # Nor through Claude Code, whatever the window that runs the tests has switched on.
    monkeypatch.delenv(adviser.ROUTE, raising=False)
    monkeypatch.setattr(adviser, "program", lambda: None)
