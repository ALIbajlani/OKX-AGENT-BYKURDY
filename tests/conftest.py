import pytest

from okx_agent import journal, risk


@pytest.fixture(autouse=True)
def own_files(tmp_path, monkeypatch):
    """No test may read or write the real journal, kill switch or local limits."""
    monkeypatch.setattr(journal, "JOURNAL", tmp_path / "decisions.sqlite")
    monkeypatch.setattr(risk, "STOP", tmp_path / "STOP")
    monkeypatch.setattr(risk, "LOCAL", tmp_path / "risk.local.json")
