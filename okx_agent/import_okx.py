"""Turns OKX candle files (.csv or .zip) in user_data/data/okx_raw into Freqtrade data.

Every run rebuilds the 1h candles from all raw files, which are never changed.
"""

import sys
import zipfile
from collections.abc import Iterator
from pathlib import Path

import pandas as pd
from freqtrade.data.history import get_datahandler
from freqtrade.enums import CandleType

from okx_agent.market_data import OKX_DATA


RAW = OKX_DATA.parent / "okx_raw"
HOUR = pd.Timedelta(hours=1)
PRICES = ["open", "high", "low", "close"]
# Our name -> the names accepted in the file's header.
COLUMNS = {
    "instrument": ("instrument_name", "instId"),
    "time": ("open_time", "ts"),
    "volume": ("vol",),
    "confirm": ("confirm",),
} | {name: (name,) for name in PRICES}


def _csv_files(folder: Path) -> Iterator[tuple[str, pd.DataFrame]]:
    for path in sorted(folder.rglob("*")):
        if path.suffix.lower() == ".csv":
            yield path.name, pd.read_csv(path, encoding="utf-8-sig")
        elif path.suffix.lower() == ".zip":
            with zipfile.ZipFile(path) as archive:
                for member in archive.namelist():
                    if member.lower().endswith(".csv"):
                        with archive.open(member) as file:
                            yield f"{path.name}/{member}", pd.read_csv(file, encoding="utf-8-sig")


def _normalise(name: str, raw: pd.DataFrame) -> pd.DataFrame:
    found = {ours: next((n for n in names if n in raw), None) for ours, names in COLUMNS.items()}
    missing = [ours for ours, column in found.items() if column is None and ours != "confirm"]
    if missing:
        raise ValueError(f"{name}: no column for {missing}. The file has {list(raw.columns)}")
    frame = pd.DataFrame({ours: raw[column] for ours, column in found.items() if column})
    if "confirm" in frame:
        frame = frame[frame["confirm"] == 1].drop(columns="confirm")
    if not frame["time"].between(1e12, 1e13).all():
        raise ValueError(f"{name}: times are not in milliseconds")
    frame["date"] = pd.to_datetime(frame.pop("time"), unit="ms", utc=True)
    return frame


def _hourly(instrument: str, frame: pd.DataFrame) -> pd.DataFrame:
    frame = frame.drop(columns="instrument").drop_duplicates().sort_values("date")
    if frame["date"].duplicated().any():
        raise ValueError(f"{instrument}: files disagree about the same candle")
    bad = (frame["high"] < frame[PRICES].max(axis=1)) | (frame["low"] > frame[PRICES].min(axis=1))
    if bad.any() or (frame[PRICES] <= 0).any(axis=None) or (frame["volume"] < 0).any():
        raise ValueError(f"{instrument}: impossible prices or volumes")

    step = frame["date"].diff().min()
    if pd.isna(step) or step > HOUR or HOUR % step:
        raise ValueError(f"{instrument}: cannot build 1h candles from a step of {step}")
    hours = frame.groupby(frame["date"].dt.floor("h"))
    result = hours.agg(
        open=("open", "first"),
        high=("high", "max"),
        low=("low", "min"),
        close=("close", "last"),
        volume=("volume", "sum"),
    )
    # An hour with missing minutes would be a wrong candle, so leave a visible gap instead.
    return result[hours.size() == HOUR // step].astype(float).reset_index()


def import_folder(raw: Path = RAW, target: Path = OKX_DATA) -> dict[str, pd.DataFrame]:
    frames = [_normalise(name, frame) for name, frame in _csv_files(raw)]
    if not frames:
        raise FileNotFoundError(f"No .csv or .zip files in {raw}")
    everything = pd.concat(frames)
    result = {
        str(instrument).replace("-", "/"): _hourly(str(instrument), group)
        for instrument, group in everything.groupby("instrument")
    }
    target.mkdir(parents=True, exist_ok=True)
    handler = get_datahandler(target, "feather")
    for pair, candles in result.items():
        handler.ohlcv_store(pair, "1h", candles, CandleType.SPOT)
    return result


def main() -> int:
    try:
        result = import_folder()
    except (FileNotFoundError, ValueError) as error:
        print(f"STOPPED: {error}")
        return 1
    for pair, candles in result.items():
        first, last = candles["date"].iloc[0], candles["date"].iloc[-1]
        missing = (last - first) // HOUR + 1 - len(candles)
        print(f"{pair}: {len(candles)} hours, {first:%Y-%m-%d} to {last:%Y-%m-%d}, {missing} missing")
    return 0


if __name__ == "__main__":
    sys.exit(main())
