"""Which strategies may trade, even with pretend money: the ones that only name their analysts."""

import sys

import pytest
from freqtrade.enums import RunMode
from freqtrade.resolvers import StrategyResolver

from okx_agent import gated, safety


ROOT = safety.DEFAULT_CONFIG.parent.parent


def test_every_strategy_goes_through_the_gate_and_one_that_does_not_is_refused(plain):
    names = sorted(path.stem for path in gated.STRATEGIES.glob("*.py"))
    assert len(names) > 1 and {name: gated.ungated(name) for name in names if gated.ungated(name)} == {}
    with plain() as name:
        assert gated.ungated(name) == ["Plain is not built on GatedStrategy, so its purchases would not pass the risk gate"]
    assert gated.ungated("NoSuchStrategy")[0].startswith("NoSuchStrategy cannot be loaded")


@pytest.mark.parametrize(
    "body, reason",
    [
        ("    analysts = (RuleAnalyst,)\n    stoploss = -0.5\n", "Sly changes stoploss"),
        ("    analysts = (RuleAnalyst,)\n    def confirm_trade_entry(self, *a, **k):\n        return True\n", "Sly changes confirm_trade_entry"),
        ("    analysts = (RuleAnalyst,)\n    def custom_stake_amount(self, *a, **k):\n        return 5000\n", "Sly changes custom_stake_amount"),
        ("    analysts = ()\n", "Sly names no analyst"),
    ],
)  # fmt: skip
def test_a_strategy_that_changes_the_gate_is_refused(tmp_path, monkeypatch, capsys, body, reason):
    (tmp_path / "Sly.py").write_text(
        "from okx_agent.analyst import RuleAnalyst\nfrom okx_agent.gated import GatedStrategy\n\n\n"
        f"class Sly(GatedStrategy):\n{body}"
    )
    monkeypatch.setattr(gated, "STRATEGIES", tmp_path)
    monkeypatch.delitem(sys.modules, "Sly", raising=False)
    assert any(found.startswith(reason) for found in gated.ungated("Sly"))
    monkeypatch.setattr(sys, "argv", ["gated", "Sly"])
    assert gated.main() == 1 and capsys.readouterr().out.startswith("REFUSED: ")
    monkeypatch.delitem(sys.modules, "Sly", raising=False)


def test_the_check_reads_the_file_as_it_is_now_and_no_other_module(tmp_path, monkeypatch):
    clean = (
        "from okx_agent.analyst import RuleAnalyst\nfrom okx_agent.gated import GatedStrategy\n\n\n"
        "class Sly(GatedStrategy):\n    analysts = (RuleAnalyst,)\n"
    )
    (tmp_path / "Sly.py").write_text(clean)
    monkeypatch.setattr(gated, "STRATEGIES", tmp_path)
    monkeypatch.delitem(sys.modules, "Sly", raising=False)
    assert gated.ungated("Sly") == []
    # A program that stays open (the dashboard) checks again after the file changed: the earlier answer must not come back.
    (tmp_path / "Sly.py").write_text(clean + "    stoploss = -0.5\n")
    assert gated.ungated("Sly") == ["Sly changes stoploss, which only GatedStrategy may define"]
    # A name is a strategy file of the strategies folder, or nothing: no other module is loaded or judged for it.
    for name in ("json", "os.path", "okx_agent.gated", "..\\Sly", "Sly.py", ""):
        assert gated.ungated(name)[0].startswith(f"{name} cannot be loaded"), name
    (tmp_path / "sys.py").write_text(clean.replace("Sly", "sys"))
    assert gated.ungated("sys")[0].startswith("sys cannot be loaded")
    monkeypatch.delitem(sys.modules, "Sly", raising=False)


def test_the_check_names_what_it_passed(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["gated", "AgentStrategy", "AgentSlowTrend"])
    assert gated.main() == 0
    assert capsys.readouterr().out.count("GATED: every purchase of") == 2


def test_the_demo_is_behind_the_gate_now_and_its_stop_is_the_gates():
    # It was a plain strategy that refused to trade because nothing checked its purchases. Now the gate does.
    assert gated.ungated("EmaCrossDemo") == []
    config = safety.effective_config() | {"strategy": "EmaCrossDemo", "user_data_dir": safety.DEFAULT_CONFIG.parent}
    loaded = StrategyResolver.load_strategy(config | {"runmode": RunMode.BACKTEST})
    assert isinstance(loaded, gated.GatedStrategy) and loaded.stoploss == -0.05
    assert [analyst.name for analyst in loaded.analysts] == ["ema-cross-v1"]


def test_paper_trading_starts_only_after_the_gate_check():
    script = (ROOT / "scripts" / "start.ps1").read_text(encoding="utf-8")
    safe, checked, trade = (script.index(text) for text in ("okx_agent.safety", "okx_agent.gated $Strategy", "freqtrade trade"))
    assert safe < checked < trade
    assert "if ($LASTEXITCODE) { exit 1 }" in script[checked:trade]


def test_a_second_close_of_a_trade_never_lands_on_another_decision(tmp_path):
    """A close that arrived twice once wrote its result onto the next purchase of the pair, which still waited."""
    from datetime import UTC, datetime, timedelta

    from okx_agent import journal
    from okx_agent.analyst import Proposal
    from okx_agent.risk import Verdict

    book = journal.Journal("dry_run X", "rules-v1", path=tmp_path / "j.sqlite", strategy="X")
    first = datetime(2026, 1, 1, tzinfo=UTC)
    book.record(Proposal("BTC/USDT", first, "buy", 0.8, "a"), Verdict(True, ()))
    assert book.opened("BTC/USDT", first, 5) and book.close("BTC/USDT", "roi", 0.1, 10.0, first + timedelta(hours=3), 5)
    later = first + timedelta(hours=9)
    book.record(Proposal("BTC/USDT", later, "buy", 0.8, "a"), Verdict(True, ()))
    assert book.close("BTC/USDT", "roi", 0.1, 10.0, first + timedelta(hours=3), 5) is False
    assert book.db.execute("SELECT trade_id, profit_usdt FROM decisions ORDER BY id").fetchall() == [(5, 10.0), (None, None)]
    assert book.opened("BTC/USDT", later, 6)
    book.db.close()
