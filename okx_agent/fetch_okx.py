"""Fetches OKX's own monthly candle archives into user_data/data/okx_raw. Public files, no keys.

OKX publishes one archive of 1-minute candles for every instrument and month. They lie on its file
server, which also answers on networks where the trading site itself does not. A file that is already
there is never fetched again or replaced, and nothing is imported here: `import_okx` reads the folder.
"""

import argparse
import re
import sys
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

from okx_agent.import_okx import PRICES, RAW


SOURCE = "https://static.okx.com/cdn/okex/traderecords/candlesticks/monthly/{y}{m}/{name}"
INSTRUMENT = re.compile(r"[A-Z0-9]{2,12}-[A-Z]{3,5}(-SWAP)?")
MONTH = re.compile(r"(20\d\d)-(0[1-9]|1[0-2])")
LARGEST = 50_000_000  # bytes: a month of 1-minute candles is about one million
TRIES, WAIT = 4, 3  # a cut connection is tried again, after 3, 6 and 9 seconds
wait = time.sleep


def months(first: str, last: str) -> list[tuple[str, str]]:
    """Every month from `first` to `last`, both as 2024-01."""
    if not (MONTH.fullmatch(first) and MONTH.fullmatch(last)) or first > last:
        raise ValueError(f"months are written as 2024-01, the first no later than the last: {first} {last}")
    (year, month), found = map(int, first.split("-")), []
    while f"{year}-{month:02}" <= last:
        found.append((str(year), f"{month:02}"))
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return found


def checked(path: Path) -> None:
    """Raises unless the file is an intact archive that holds candle files and nothing else."""
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if not names or not all(name.lower().endswith(".csv") and "/" not in name and "\\" not in name for name in names):
            raise ValueError("it does not hold candle files only")
        if archive.testzip():
            raise ValueError("it is damaged")
        for name in names:
            with archive.open(name) as file:
                header = file.readline().decode("utf-8-sig").strip().split(",")
            if not set(PRICES) <= set(header):
                raise ValueError(f"{name} has no price columns")


def fetch(instrument: str, year: str, month: str, raw: Path | None = None, read=urllib.request.urlopen) -> str:
    """One month of one instrument. Answers "kept", "fetched" or "none" (OKX has no such file)."""
    raw = raw or RAW
    if not INSTRUMENT.fullmatch(instrument):
        raise ValueError(f"{instrument} is not an OKX instrument such as SOL-USDT")
    name = f"{instrument}-candlesticks-{year}-{month}"
    if any((raw / f"{name}{ending}").exists() for ending in (".zip", ".csv")):
        return "kept"
    raw.mkdir(parents=True, exist_ok=True)
    part = raw / f"{name}.part"
    for attempt in range(TRIES):
        try:
            with read(SOURCE.format(y=year, m=month, name=f"{name}.zip"), timeout=60) as answer:
                content = answer.read(LARGEST + 1)
            break
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return "none"
            raise OSError(f"OKX answered {error.code} for {name}") from None
        except OSError as error:  # a connection that was cut passes by itself, so it is tried again
            if attempt == TRIES - 1:
                raise OSError(f"{name} could not be fetched after {TRIES} tries: {error}") from None
            wait(WAIT * (attempt + 1))
    if len(content) > LARGEST:
        raise ValueError(f"{name}: larger than a month of candles can be")
    try:
        part.write_bytes(content)
        checked(part)
        part.replace(raw / f"{name}.zip")
    except (ValueError, zipfile.BadZipFile) as error:
        raise ValueError(f"{name}: {error}") from None
    finally:
        part.unlink(missing_ok=True)
    return "fetched"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("instruments", nargs="+", help="OKX names, such as SOL-USDT XRP-USDT DOGE-USDT")
    parser.add_argument("--from", dest="first", required=True, metavar="2024-01")
    parser.add_argument("--to", dest="last", required=True, metavar="2026-11")
    wanted = parser.parse_args()
    try:
        span = months(wanted.first, wanted.last)
        for instrument in wanted.instruments:
            found = {"kept": 0, "fetched": 0, "none": []}
            for year, month in span:
                answer = fetch(instrument, year, month)
                if answer == "none":
                    found["none"].append(f"{year}-{month}")
                else:
                    found[answer] += 1
            print(
                f"{instrument}: fetched {found['fetched']} months, {found['kept']} were already there"
                + (f", OKX has no file for {', '.join(found['none'])}" if found["none"] else "")
            )
    except (OSError, ValueError) as error:
        print(f"STOPPED: {error}")
        return 1
    print("Nothing was imported. Next:  scripts\\join.ps1 SOL/USDT   (it imports, then says whether the pair may join)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
