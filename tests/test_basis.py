"""The swap's candles beside the coin's: kept apart by the import, and compared hour by hour. Invented numbers."""

import pandas as pd
import pytest
from test_import_okx import HEADER, minute, write

from okx_agent import basis
from okx_agent.import_okx import import_folder
from okx_agent.market_data import LocalOkxCandles


SWAP = "BTC-USDT-SWAP"


def hours(numbers, price, instrument="BTC-USDT"):
    """Every minute of the hours named, at one price: the hour closes half a unit above it."""
    return [minute(60 * hour + n, price).replace("BTC-USDT", instrument, 1) for hour in numbers for n in range(60)]


def date(hour):
    return pd.Timestamp("2026-01-01", tz="UTC") + pd.Timedelta(hours=hour)


def test_a_swap_is_never_taken_for_a_coin(tmp_path):
    raw, target = tmp_path / "raw", tmp_path / "okx"
    write(raw, "BTC-USDT-candlesticks-2026-01.csv", hours(range(3), 100.0))
    alone = import_folder(raw, target)["BTC/USDT"]
    write(raw, "BTC-USDT-SWAP-candlesticks-2026-01.csv", hours(range(3), 500.0, SWAP))
    write(raw, "BTC-USD-SWAP-candlesticks-2026-01.csv", hours(range(1), 700.0, "BTC-USD-SWAP"))
    result = import_folder(raw, target)

    assert sorted(result) == ["BTC/USD:BTC", "BTC/USDT", "BTC/USDT:USDT"]
    # The coin's candles are what they were without the swap, in memory and on disk.
    assert result["BTC/USDT"].equals(alone) and LocalOkxCandles(target).candles("BTC/USDT", "1h")["close"].tolist() == [100.5] * 3
    assert sorted(path.relative_to(target).as_posix() for path in target.rglob("*.feather")) == [
        "BTC_USDT-1h.feather", "futures/BTC_USDT_USDT-1h-futures.feather", "futures/BTC_USD_BTC-1h-futures.feather",
    ]  # fmt: skip


def test_the_basis_is_the_swap_over_the_coin_in_the_hours_both_have(tmp_path):
    raw, target = tmp_path / "raw", tmp_path / "okx"
    write(raw, "coin.csv", hours(range(4), 100.0))
    # The swap has no hour 3, and one minute of its hour 1 is missing, so that hour is no candle.
    rows = hours([0, 1, 2], 101.0, SWAP)
    write(raw, "swap.csv", rows[:70] + rows[71:])
    import_folder(raw, target)

    found = basis.load("BTC/USDT", target)
    assert found.index.tolist() == [date(0), date(2)] and found.name == "basis"
    assert found.tolist() == pytest.approx([101.5 / 100.5 - 1] * 2)
    assert basis.lacking("BTC/USDT", target).to_dict() == {"2026-01": 2}
    # A coin without a swap, and a folder without anything, have no basis and no error.
    assert basis.load("ETH/USDT", target).empty and basis.load("BTC/USDT", tmp_path / "nothing").empty


def test_a_swap_that_is_cheaper_than_the_coin_has_a_basis_below_zero_and_nothing_lacks(tmp_path):
    raw, target = tmp_path / "raw", tmp_path / "okx"
    write(raw, "coin.csv", hours(range(2), 100.0))
    write(raw, "swap.csv", hours(range(2), 99.0, SWAP))
    import_folder(raw, target)
    assert basis.load("BTC/USDT", target).tolist() == pytest.approx([99.5 / 100.5 - 1] * 2)
    assert basis.lacking("BTC/USDT", target).empty


def test_a_broken_swap_file_stops_the_import_before_anything_is_written(tmp_path):
    raw, target = tmp_path / "raw", tmp_path / "okx"
    write(raw, "coin.csv", hours(range(1), 100.0))
    (raw / "swap.csv").write_text(HEADER + minute(0, volume=-2.0).replace("BTC-USDT", SWAP, 1) + minute(1).replace("BTC-USDT", SWAP, 1))
    with pytest.raises(ValueError, match="BTC-USDT-SWAP: a negative volume"):
        import_folder(raw, target)
    assert not list(target.rglob("*.feather"))


def test_the_report_names_the_months_without_a_swap_and_prints_no_basis(tmp_path, monkeypatch, capsys):
    raw, target = tmp_path / "raw", tmp_path / "okx"
    write(raw, "coin.csv", hours(range(3), 100.0))
    write(raw, "eth.csv", hours(range(3), 50.0, "ETH-USDT"))
    write(raw, "swap.csv", hours(range(2), 101.0, SWAP))
    import_folder(raw, target)
    monkeypatch.setattr(basis, "OKX_DATA", target)
    monkeypatch.setattr(basis.safety, "effective_config", lambda: {"exchange": {"pair_whitelist": ["BTC/USDT", "ETH/USDT"]}})

    assert basis.main() == 1
    said = capsys.readouterr().out
    assert "BTC/USDT: the basis of 2 hours, 2026-01-01 to 2026-01-01" in said
    assert "1 hours of the coin have no swap candle: 2026-01 (1)" in said
    assert "ETH/USDT: no swap candles. Put OKX's ETH-USDT-SWAP candlestick files" in said
    assert "INCOMPLETE" in said and "0.0099" not in said  # 101.5 / 100.5 - 1

    # Every coin has a swap now, but one hour of one coin still lacks it: that is not complete.
    write(raw, "ethswap.csv", hours(range(3), 50.0, "ETH-USDT-SWAP"))
    import_folder(raw, target)
    assert basis.main() == 1 and "INCOMPLETE" in capsys.readouterr().out

    write(raw, "swap.csv", hours(range(3), 101.0, SWAP))
    import_folder(raw, target)
    assert basis.main() == 0 and "COMPLETE: every hour" in capsys.readouterr().out

    # An older coin has hours that no study reaches, before the youngest coin begins: they need no swap.
    write(raw, "eth.csv", hours(range(-2, 3), 50.0, "ETH-USDT"))
    import_folder(raw, target)
    assert basis.lacking("ETH/USDT", target).to_dict() == {"2025-12": 2}
    assert basis.main() == 0
    said = capsys.readouterr().out
    assert "Counted from 2026-01-01 00:00 UTC" in said and "COMPLETE" in said
    # But an hour that every coin has, and the swap lacks, still counts. The import never takes away an hour
    # it stored before, so the swap's stored candles go first.
    write(raw, "ethswap.csv", hours(range(1, 3), 50.0, "ETH-USDT-SWAP"))
    (target / "futures" / "ETH_USDT_USDT-1h-futures.feather").unlink()
    import_folder(raw, target)
    assert basis.main() == 1 and "1 hours of the coin have no swap candle: 2026-01 (1)" in capsys.readouterr().out
