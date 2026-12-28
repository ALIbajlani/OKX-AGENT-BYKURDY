import pytest

from okx_agent import adviser, compare, evaluate, journal, paper, risk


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


@pytest.fixture(autouse=True)
def no_model(monkeypatch):
    """No test may ask the real model: it costs money. A test that needs an answer puts its own `send` in place."""

    def refuse(*_):
        raise AssertionError("a test tried to ask the real model")

    monkeypatch.setattr(adviser, "send", refuse)
    # Nor through Claude Code, whatever the window that runs the tests has switched on.
    monkeypatch.delenv(adviser.ROUTE, raising=False)
    monkeypatch.setattr(adviser, "program", lambda: None)
