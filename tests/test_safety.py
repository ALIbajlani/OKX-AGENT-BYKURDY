import json
import os

import pytest

from okx_agent import safety, ui_setup


LOGIN = {
    "enabled": True,
    "listen_ip_address": "127.0.0.1",
    "password": "x" * 16,
    "jwt_secret_key": "x" * 16,
}


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    monkeypatch.setattr("sys.argv", ["safety"])
    for name in list(os.environ):
        if name.upper().startswith("FREQTRADE__"):
            monkeypatch.delenv(name)


def base():
    return safety.effective_config()


def test_project_config_is_safe():
    assert safety.violations(base()) == []


@pytest.mark.parametrize("value", [False, None, "true", 1])
def test_dry_run_must_be_exactly_true(value):
    assert safety.violations(base() | {"dry_run": value})


def test_missing_dry_run_is_refused():
    config = base()
    del config["dry_run"]
    assert safety.violations(config)


@pytest.mark.parametrize(
    "change",
    [
        {"trading_mode": "futures"},
        {"force_entry_enable": True},
        {"exchange": {"name": "binance"}},
        {"api_server": LOGIN | {"listen_ip_address": "0.0.0.0"}},
        {"api_server": LOGIN | {"password": "short"}},
        {"api_server": LOGIN | {"jwt_secret_key": ""}},
    ],
)
def test_unsafe_settings_are_refused(change):
    assert safety.violations(base() | change)


@pytest.mark.parametrize(
    "extra",
    [
        {"key": "SENTINEL"},
        {"api_key": "SENTINEL"},
        {"password": "SENTINEL"},
        {"ccxt_config": {"apiKey": "SENTINEL"}},
        {"ccxt_config": {"options": [{"privateKey": "SENTINEL"}]}},
    ],
)
def test_credentials_are_refused_without_printing_them(extra):
    config = base()
    config["exchange"] |= extra
    found = safety.violations(config)
    assert found and "SENTINEL" not in str(found)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("FREQTRADE__DRY_RUN", "false"),
        ("FREQTRADE__EXCHANGE__SECRET", "SENTINEL"),
        ("FREQTRADE__EXCHANGE__NAME", "binance"),
    ],
)
def test_environment_overrides_are_refused(monkeypatch, name, value, capsys):
    monkeypatch.setenv(name, value)
    assert safety.main() == 1
    assert "SENTINEL" not in capsys.readouterr().out


def test_included_config_files_are_checked(tmp_path):
    (tmp_path / "extra.json").write_text(json.dumps({"dry_run": False}))
    main = json.loads(safety.DEFAULT_CONFIG.read_text()) | {"add_config_files": ["extra.json"]}
    del main["dry_run"]
    (tmp_path / "config.json").write_text(json.dumps(main))
    assert safety.violations(safety.effective_config(tmp_path / "config.json"))


def test_a_later_config_file_cannot_turn_dry_run_off(tmp_path):
    (tmp_path / "late.json").write_text(json.dumps({"dry_run": False}))
    assert safety.violations(safety.effective_config(safety.DEFAULT_CONFIG, tmp_path / "late.json"))


def test_generated_login_is_safe_private_and_never_replaced(tmp_path, monkeypatch, capsys):
    path = tmp_path / "ui.local.json"
    monkeypatch.setattr(ui_setup, "UI_CONFIG", path)
    ui_setup.main()
    first = path.read_text()
    ui_setup.main()
    assert path.read_text() == first
    assert json.loads(first)["api_server"]["password"] not in capsys.readouterr().out
    assert safety.violations(safety.effective_config(safety.DEFAULT_CONFIG, path)) == []
