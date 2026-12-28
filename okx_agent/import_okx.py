"""Turns OKX candle files (.csv or .zip) in user_data/data/okx_raw into Freqtrade data.

Every run rebuilds the 1h candles from all raw files, which are never changed. An hour that was stored
before and that the raw files no longer cover stays as it was: an import never makes the history shorter.
Candles of a perpetual swap (BTC-USDT-SWAP) are kept apart, in Freqtrade's folder for futures: they are
never a pair to trade, only what `basis` compares the coin with.
Other OKX downloads in the folder (trades, order books, funding rates) are left alone.
"""

import sys
import zipfile
from collections.abc import Callable, Iterator
from pathlib import Path

import numpy as np
import pandas as pd
from freqtrade.data.history import get_datahandler
from freqtrade.enums import CandleType

from okx_agent.market_data import OKX_DATA, gaps


RAW = OKX_DATA.parent / "okx_raw"
HOUR = pd.Timedelta(hours=1)
PRICES = ["open", "high", "low", "close"]
SWAP = "-SWAP"
# Our name -> the names accepted in the file's header.
COLUMNS = {
    "instrument": ("instrument_name", "instId"),
    "time": ("open_time", "ts"),
    "volume": ("vol",),
    "confirm": ("confirm",),
} | {name: (name,) for name in PRICES}


def _market(instrument: str) -> tuple[str, CandleType]:
    """Freqtrade's name for an OKX instrument, and its market: BTC-USDT-SWAP is the perpetual swap BTC/USDT:USDT."""
    if not instrument.endswith(SWAP):
        return instrument.replace("-", "/"), CandleType.SPOT
    base, quote = instrument.removesuffix(SWAP).split("-")
    return f"{base}/{quote}:{base if quote == 'USD' else quote}", CandleType.FUTURES


def _candles(opened: Callable) -> pd.DataFrame | None:
    """None for a file with no price column of a candle. Only its header is read: it can be a gigabyte."""
    with opened() as file:
        header = pd.read_csv(file, encoding="utf-8-sig", nrows=0).columns
    if not set(PRICES) & set(header):
        return None
    with opened() as file:
        return pd.read_csv(file, encoding="utf-8-sig")


def _csv_files(folder: Path, skipped: list[str]) -> Iterator[tuple[str, pd.DataFrame]]:
    for path in sorted(folder.rglob("*")):
        if path.suffix.lower() == ".csv":
            found = [(path.name, _candles(lambda: path.open("rb")))]
        elif path.suffix.lower() == ".zip":
            with zipfile.ZipFile(path) as archive:
                found = [
                    (f"{path.name}/{member}", _candles(lambda: archive.open(member)))
                    for member in archive.namelist()
                    if member.lower().endswith(".csv")
                ]
        else:
            continue
        for name, frame in found:
            if frame is None:
                skipped.append(name)
            else:
                yield name, frame


def _normalise(name: str, raw: pd.DataFrame) -> pd.DataFrame:
    found = {ours: next((n for n in names if n in raw), None) for ours, names in COLUMNS.items()}
    missing = [ours for ours, column in found.items() if column is None and ours != "confirm"]
    if missing:
        raise ValueError(f"{name}: no column for {missing}. The file has {list(raw.columns)}")
    frame = pd.DataFrame({ours: raw[column] for ours, column in found.items() if column})
    numbers = [*PRICES, "volume"]
    frame[numbers] = frame[numbers].apply(pd.to_numeric, errors="coerce")  # text becomes "not a number"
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
    faults = {
        # First, because every comparison with a missing number is false and would let it through.
        "a value that is not a number": ~np.isfinite(frame[[*PRICES, "volume"]]).all(axis=1),
        "a price of zero or less": (frame[PRICES] <= 0).any(axis=1),
        "a negative volume": frame["volume"] < 0,
        "a high below or a low above the other prices": (frame["high"] < frame[PRICES].max(axis=1))
        | (frame["low"] > frame[PRICES].min(axis=1)),
        "a time in the future": frame["date"] > pd.Timestamp.now("UTC"),
    }
    for fault, rows in faults.items():
        if rows.any():
            first = frame.loc[rows, "date"].iloc[0]
            raise ValueError(f"{instrument}: {fault} at {first:%Y-%m-%d %H:%M} UTC ({int(rows.sum())} candles)")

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


def import_folder(
    raw: Path = RAW, target: Path = OKX_DATA, skipped: list[str] | None = None, held: dict[str, int] | None = None
) -> dict[str, pd.DataFrame]:
    """`skipped` receives the names of the files that are not candles. A swap comes back under Freqtrade's name for it.

    `held` receives, by pair, how many stored hours were kept because no raw file covers them any more.
    """
    skipped = [] if skipped is None else skipped
    frames = [_normalise(name, frame) for name, frame in _csv_files(raw, skipped)]
    if not frames:
        other = f" {len(skipped)} files there are not candles, such as {skipped[0]}." if skipped else ""
        raise FileNotFoundError(f"No candle files (.csv or .zip) in {raw}.{other}")
    everything = pd.concat(frames)
    # Every instrument is checked before anything is written: one bad file stops the whole import.
    hourly = {str(instrument): _hourly(str(instrument), group) for instrument, group in everything.groupby("instrument")}
    target.mkdir(parents=True, exist_ok=True)
    handler = get_datahandler(target, "feather")
    result = {}
    for instrument, candles in hourly.items():
        pair, market = _market(instrument)
        # A raw file that is gone (too large to copy, on the other computer) must not cost its hours:
        # fewer hours would move the periods of the evaluation. Where both have an hour, the raw files decide.
        stored = handler.ohlcv_load(pair, "1h", candle_type=market, fill_missing=False, drop_incomplete=False, warn_no_data=False)
        lost = stored[~stored["date"].isin(candles["date"])] if len(stored) else stored
        if len(lost):
            candles = pd.concat([lost[candles.columns], candles]).sort_values("date").reset_index(drop=True)
            if held is not None:
                held[pair] = len(lost)
        handler.ohlcv_store(pair, "1h", candles, market)
        result[pair] = candles
    return result


def main() -> int:
    skipped: list[str] = []
    held: dict[str, int] = {}
    try:
        result = import_folder(skipped=skipped, held=held)
    except FileNotFoundError as error:
        if any(OKX_DATA.glob("*-1h.feather")):
            # Candles that were downloaded, or whose raw files stayed on the other computer, are used as they are.
            print(f"Nothing to import ({error}) The stored candles stay as they are.")
            return 0
        print(f"STOPPED: {error}")
        return 1
    except ValueError as error:
        print(f"STOPPED: {error}")
        return 1
    for pair, candles in result.items():
        first, last = candles["date"].iloc[0], candles["date"].iloc[-1]
        missing = (last - first) // HOUR + 1 - len(candles)
        print(f"{pair}: {len(candles)} hours, {first:%Y-%m-%d} to {last:%Y-%m-%d}, {missing} missing")
        for start, end in gaps(candles):
            print(f"    no candles from {start:%Y-%m-%d %H:%M} to {end:%Y-%m-%d %H:%M} UTC")
        if pair in held:
            print(f"    {held[pair]} of these hours were stored before and are in no raw file now. They were kept as they were")
    if skipped:
        print(f"Ignored {len(skipped)} files that are not candles, such as {skipped[0]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
