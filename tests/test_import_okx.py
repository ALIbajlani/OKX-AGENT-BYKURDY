import zipfile

import pandas as pd
import pytest

from okx_agent.import_okx import import_folder
from okx_agent.market_data import LocalOkxCandles


START = 1_767_225_600_000  # 2026-01-01 00:00 UTC
HEADER = "instrument_name,open,high,low,close,vol,vol_ccy,vol_quote,open_time,confirm\n"


def minute(number, price=100.0, volume=1.0, confirm=1):
    values = (price, price + 1, price - 1, price + 0.5, volume, 0, 0, START + number * 60_000, confirm)
    return "BTC-USDT," + ",".join(map(str, values)) + "\n"


def write(folder, name, rows):
    folder.mkdir(exist_ok=True)
    (folder / name).write_text(HEADER + "".join(rows))


def test_minutes_become_hours_across_csv_and_zip(tmp_path):
    raw, target = tmp_path / "raw", tmp_path / "okx"
    write(raw, "a.csv", [minute(n, 100 + n) for n in range(60)])
    with zipfile.ZipFile(raw / "b.zip", "w") as archive:
        archive.writestr("b.csv", HEADER + "".join(minute(n, 200.0, 2.0) for n in range(60, 120)))
    import_folder(raw, target)

    candles = LocalOkxCandles(target).candles("BTC/USDT", "1h")
    assert candles["date"].tolist() == list(pd.date_range("2026-01-01", periods=2, freq="h", tz="UTC"))
    assert candles.iloc[0][["open", "high", "low", "close", "volume"]].tolist() == [100, 160, 99, 159.5, 60]
    assert candles.iloc[1]["volume"] == 120


def test_incomplete_and_unconfirmed_hours_are_left_out(tmp_path):
    rows = [minute(n) for n in range(60)]
    rows += [minute(n) for n in range(60, 119)]  # one minute missing
    rows += [minute(n, confirm=int(n != 179)) for n in range(120, 180)]  # still open
    write(tmp_path / "raw", "a.csv", rows)
    assert len(import_folder(tmp_path / "raw", tmp_path / "okx")["BTC/USDT"]) == 1


def test_the_same_file_twice_is_harmless(tmp_path):
    rows = [minute(n) for n in range(60)]
    write(tmp_path / "raw", "a.csv", rows)
    write(tmp_path / "raw", "copy.csv", rows)
    assert import_folder(tmp_path / "raw", tmp_path / "okx")["BTC/USDT"]["volume"].tolist() == [60]


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (HEADER + minute(0) + minute(0, 500.0) + minute(1), "disagree"),
        (HEADER + minute(0).replace("101.0", "50.0") + minute(1), "a high below .* at 2026-01-01 00:00 UTC .1 candles"),
        (HEADER + minute(0) + minute(1).replace("100.5", ""), "not a number at 2026-01-01 00:01"),
        (HEADER + minute(0) + minute(1).replace("100.5", "abc"), "not a number"),
        (HEADER + minute(0, 0.0).replace("-1.0", "0.0") + minute(1), "zero or less"),
        (HEADER + minute(0, volume=-2.0) + minute(1), "negative volume"),
        (HEADER + minute(0) + minute(600_000), "in the future at 2027-02"),
        (HEADER + minute(0).replace("00000,1\n", "00,1\n"), "milliseconds"),
        ("instrument_name,open,high,low,vol,open_time\nBTC-USDT,1,1,1,1,1\n", "no column"),
    ],
)
def test_bad_files_are_refused(tmp_path, text, message):
    (tmp_path / "bad.csv").write_text(text)
    with pytest.raises(ValueError, match=message):
        import_folder(tmp_path, tmp_path / "okx")


OTHER = {
    "BTC-USDT-trades-2026-07.csv": "instrument_name,trade_id,side,price,size,created_time,source\n"
    "BTC-USDT,1,buy,1,1,1782835200041,0\n",
    "allswap-fundingrates-2026-12-19.csv": "instrument_name,funding_rate,funding_time\n"
    "BTC-USDT-SWAP,0.00005,1797609600000\n",
    "BTC-USDT-L2orderbook-5000lv-2026-12-18.data": '{"instId":"BTC-USDT","action":"snapshot"}\n',
}


def test_other_okx_downloads_are_ignored_and_named(tmp_path):
    raw, skipped = tmp_path / "raw", []
    write(raw, "a.csv", [minute(n) for n in range(60)])
    for name, text in OTHER.items():
        (raw / name).write_text(text)
    with zipfile.ZipFile(raw / "trades.zip", "w") as archive:
        archive.writestr("t.csv", OTHER["BTC-USDT-trades-2026-07.csv"])
    result = import_folder(raw, tmp_path / "okx", skipped)
    assert list(result) == ["BTC/USDT"] and len(result["BTC/USDT"]) == 1
    assert sorted(skipped) == [
        "BTC-USDT-trades-2026-07.csv", "allswap-fundingrates-2026-12-19.csv", "trades.zip/t.csv",
    ]  # fmt: skip


def test_a_folder_without_candles_is_an_error_that_names_what_it_found(tmp_path):
    with pytest.raises(FileNotFoundError, match="No candle files"):
        import_folder(tmp_path, tmp_path / "okx")
    (tmp_path / "trades.csv").write_text(OTHER["BTC-USDT-trades-2026-07.csv"])
    with pytest.raises(FileNotFoundError, match="1 files there are not candles, such as trades.csv"):
        import_folder(tmp_path, tmp_path / "okx")
