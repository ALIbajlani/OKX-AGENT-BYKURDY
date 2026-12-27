import os

import pandas as pd
import pytest

from okx_agent import flow


START = 1_782_864_000_000  # 2026-07-01 00:00 UTC
HEADER = "instrument_name,trade_id,side,price,size,created_time,source\n"


def trade(hour, side, price, size, minute=5):
    return f"BTC-USDT,1,{side},{price},{size},{START + hour * 3_600_000 + minute * 60_000},0\n"


def write(raw, name, rows):
    raw.mkdir(exist_ok=True)
    (raw / name).write_text(HEADER + "".join(rows))


def test_trades_are_boiled_down_to_hours_once(tmp_path):
    raw, kept = tmp_path / "raw", tmp_path / "flow"
    rows = [trade(0, "buy", 100.0, 2.0), trade(0, "sell", 100.0, 1.0, minute=50), trade(1, "sell", 200.0, 0.5)]
    write(raw, "BTC-USDT-trades-2026-07.csv", rows)
    write(raw, "ETH-USDT-candlesticks-2026-07.csv", [])
    assert flow.build(raw, kept) == ["BTC-USDT-trades-2026-07.csv"]
    hours = flow.load("BTC/USDT", kept)
    assert hours["date"].tolist() == [pd.Timestamp("2026-07-01 00:00", tz="UTC"), pd.Timestamp("2026-07-01 01:00", tz="UTC")]
    assert hours[["trades", "usdt", "bought"]].to_numpy().tolist() == [[2, 300.0, 200.0], [1, 100.0, 0.0]]
    assert flow.build(raw, kept) == [] and flow.load("ETH/USDT", kept).empty
    # A file that changed is boiled down again, and an hour shared by two files is counted once whole.
    write(raw, "BTC-USDT-trades-2026-08.csv", [trade(1, "buy", 200.0, 1.0)])
    later = (raw / "BTC-USDT-trades-2026-07.csv").stat().st_mtime + 5
    os.utime(raw / "BTC-USDT-trades-2026-07.csv", (later, later))
    assert len(flow.build(raw, kept)) == 2
    assert flow.load("BTC/USDT", kept)[["trades", "usdt", "bought"]].to_numpy().tolist()[1] == [2, 300.0, 200.0]


def test_pressure_needs_a_whole_day_and_never_uses_later_hours(tmp_path):
    raw, kept = tmp_path / "raw", tmp_path / "flow"
    rows = [trade(hour, "buy", 100.0, 3.0) + trade(hour, "sell", 100.0, 1.0) for hour in range(30)]
    write(raw, "BTC-USDT-trades-2026-07.csv", rows + [trade(30, "sell", 100.0, 500.0)])
    flow.build(raw, kept)
    hours, start = flow.load("BTC/USDT", kept), pd.Timestamp("2026-07-01", tz="UTC")
    found = flow.pressure(hours, start + pd.Timedelta(hours=30))  # hour 30 has not ended yet
    assert found == {"trades_24h": 48, "average_trade_usdt": 200.0, "bought_share_24h": 0.75}
    assert flow.pressure(hours, start + pd.Timedelta(hours=30, minutes=59)) == found
    assert flow.pressure(hours, start + pd.Timedelta(hours=31))["bought_share_24h"] == pytest.approx(6900 / 59200, abs=1e-4)
    assert flow.pressure(hours, start + pd.Timedelta(hours=20)) is None  # only 20 hours had ended
    assert flow.pressure(hours, start + pd.Timedelta(days=9)) is None
