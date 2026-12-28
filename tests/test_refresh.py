import io
import json
import urllib.error
import zipfile
from datetime import date

import pandas as pd
import pytest
from test_import_okx import HEADER

from okx_agent import compare, fetch_okx, import_okx, market_data, paper, refresh
from okx_agent.import_okx import import_folder
from okx_agent.risk import Limits


TODAY = date(2026, 12, 4)  # November is the last complete month, 1 to 3 December are complete days


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(fetch_okx, "wait", lambda seconds: None)


@pytest.fixture
def one_coin(monkeypatch):
    monkeypatch.setattr(refresh, "load_limits", lambda: Limits(pairs=("BTC/USDT",)))


@pytest.fixture
def two_coins(monkeypatch):
    monkeypatch.setattr(refresh, "load_limits", lambda: Limits(pairs=("BTC/USDT", "ETH/USDT")))


def candles(instrument: str, first: str, hours: int) -> str:
    """1-minute candles for whole hours from `first` (UTC), as OKX writes them."""
    start = int(pd.Timestamp(first, tz="UTC").timestamp() * 1000)
    rows = [f"{instrument},100,101,99,100.5,1,0,0,{start + n * 60_000},1\n" for n in range(hours * 60)]
    return HEADER + "".join(rows)


def packed(name: str, text: str) -> bytes:
    held = io.BytesIO()
    with zipfile.ZipFile(held, "w") as archive:
        archive.writestr(f"{name}.csv", text)
    return held.getvalue()


def day_file(instrument: str, day: str) -> bytes:
    # OKX's days and months begin at 16:00 UTC the day before (they are counted in UTC+8).
    first = pd.Timestamp(day) - pd.Timedelta(hours=8)
    return packed(f"{instrument}-candlesticks-{day}", candles(instrument, str(first), 24))


def month_file(instrument: str, month: str, hours: int = 24) -> bytes:
    """Only the last hours of the month, to stay small."""
    end = pd.Timestamp(f"{month}-01") + pd.offsets.MonthBegin() - pd.Timedelta(hours=8)
    return packed(f"{instrument}-candlesticks-{month}", candles(instrument, str(end - pd.Timedelta(hours=hours)), hours))


class Server:
    """Answers with the files it was given; anything else is a 404."""

    def __init__(self, files: dict[str, bytes], broken: tuple[str, ...] = ()) -> None:
        self.files, self.broken, self.asked = files, broken, []

    def __call__(self, address, timeout):
        name = address.rsplit("/", 1)[1]
        self.asked.append(name)
        if any(name.startswith(part) for part in self.broken):
            raise ConnectionResetError("cut")
        if name not in self.files:
            raise urllib.error.HTTPError(address, 404, "Not Found", None, None)
        return io.BytesIO(self.files[name])


def server(instruments=("BTC-USDT",), days=("2026-12-01", "2026-12-02", "2026-12-03"), months=("2026-11",), **more):
    files = {f"{i}-candlesticks-{d}.zip": day_file(i, d) for i in instruments for d in days}
    files |= {f"{i}-candlesticks-{m}.zip": month_file(i, m) for i in instruments for m in months}
    return Server(files, **more)


def stored(tmp_path, instrument="BTC-USDT", first="2026-11-29 16:00", hours=24):
    """Candles that were imported earlier and whose raw files are not on this computer."""
    seed = tmp_path / f"seed-{instrument}"
    seed.mkdir()
    (seed / "a.csv").write_text(candles(instrument, first, hours))
    import_folder(seed, tmp_path / "okx")


def update(tmp_path, read, today=TODAY, **more):
    return refresh.run(today=today, raw=tmp_path / "raw", target=tmp_path / "okx", read=read, **more)


def newest(tmp_path, pair="BTC_USDT"):
    return pd.read_feather(tmp_path / "okx" / f"{pair}-1h.feather")["date"].iloc[-1]


def test_the_months_up_to_the_last_complete_one_and_then_the_days_up_to_yesterday_are_fetched(tmp_path, one_coin):
    stored(tmp_path, first="2026-10-30 16:00")  # the newest stored hour is in October
    read = server()
    stages = []
    found = update(tmp_path, read, say=lambda name, stage: stages.append((name, stage)))

    assert read.asked == [
        "BTC-USDT-candlesticks-2026-10.zip", "BTC-USDT-candlesticks-2026-11.zip",
        "BTC-USDT-candlesticks-2026-12-01.zip", "BTC-USDT-candlesticks-2026-12-02.zip", "BTC-USDT-candlesticks-2026-12-03.zip",
    ]  # fmt: skip
    (one,) = found["instruments"]
    assert one["months"] == {"fetched": ["2026-11"], "kept": 0, "none": ["2026-10"]}
    assert one["days"] == {"fetched": 3, "kept": 0, "none": 0} and one["error"] is None
    assert (one["instrument"], one["pair"], one["kind"]) == ("BTC-USDT", "BTC/USDT", "spot")
    assert stages == [("BTC-USDT", "fetch"), ("all", "import"), ("all", "check")]
    assert found["ok"] and found["why"] is None
    coin = found["coins"]["BTC/USDT"]
    assert coin["after"] == "2026-12-03T15:00:00+00:00" and coin["before"] == "2026-10-31T15:00:00+00:00"
    assert coin["added"] == 96  # 24 hours of November's small file and three days
    assert (tmp_path / "raw" / "daily" / "BTC-USDT-candlesticks-2026-12-01.zip").exists()


def test_candles_that_are_already_current_ask_for_nothing_older_and_import_nothing(tmp_path, one_coin, monkeypatch):
    stored(tmp_path, first="2026-11-30 16:00", hours=72)  # up to 3 December 15:00 UTC: yesterday is complete
    read = server()
    monkeypatch.setattr(import_okx, "import_folder", lambda *a, **k: pytest.fail("nothing arrived"))
    found = update(tmp_path, read)
    assert read.asked == []
    assert found["ok"] and found["coins"]["BTC/USDT"]["added"] == 0


def test_just_after_a_month_ends_its_days_are_fetched_while_its_monthly_file_is_not_there(tmp_path, one_coin):
    stored(tmp_path, first="2026-10-30 16:00")  # up to 31 October 15:00
    days = tuple(f"2026-11-{day:02}" for day in range(1, 31))
    found = update(tmp_path, server(days=days, months=()), today=date(2026, 12, 1))
    (one,) = found["instruments"]
    # October has no monthly file here either, so its days that are not stored (1 to 30) are asked for as well.
    assert one["months"]["none"] == ["2026-10", "2026-11"] and one["days"] == {"fetched": 30, "kept": 0, "none": 30}
    assert found["coins"]["BTC/USDT"]["after"] == "2026-11-30T15:00:00+00:00"


def test_a_day_that_is_there_is_never_fetched_again_and_is_still_imported(tmp_path, one_coin):
    stored(tmp_path)
    folder = tmp_path / "raw" / "daily"
    folder.mkdir(parents=True)
    kept = folder / "BTC-USDT-candlesticks-2026-12-01.zip"
    kept.write_bytes(day_file("BTC-USDT", "2026-12-01"))
    mine = kept.read_bytes()
    read = server(days=("2026-12-02",))
    (one,) = update(tmp_path, read)["instruments"]
    assert "BTC-USDT-candlesticks-2026-12-01.zip" not in read.asked and kept.read_bytes() == mine
    assert one["days"] == {"fetched": 1, "kept": 1, "none": 1}  # OKX has nothing for the 3rd yet
    assert newest(tmp_path) == pd.Timestamp("2026-12-02 15:00", tz="UTC")


def test_an_unreachable_server_gives_a_reason_and_still_writes_the_report(tmp_path, two_coins):
    stored(tmp_path)
    stored(tmp_path, "ETH-USDT")
    asked = []

    def never(address, timeout):
        asked.append(address)
        raise urllib.error.URLError("no route")

    found = update(tmp_path, never)
    assert not found["ok"] and "file server" in found["why"] and "no route" in found["why"]
    assert all(one["error"] for one in found["instruments"])
    assert refresh.load() == found and json.loads((paper.LOGS / "update.json").read_text(encoding="utf-8")) == found


def test_a_server_that_never_answers_is_not_asked_for_every_coin(tmp_path, monkeypatch):
    stored_pairs = ("BTC/USDT", "ETH/USDT", "SOL/USDT", "XRP/USDT")
    monkeypatch.setattr(refresh, "load_limits", lambda: Limits(pairs=stored_pairs))
    for pair in stored_pairs:
        stored(tmp_path, pair.replace("/", "-"))
    asked = []

    def never(address, timeout):
        asked.append(address)
        raise urllib.error.URLError("no route")

    found = update(tmp_path, never)
    assert len(asked) == refresh.GIVE_UP * fetch_okx.TRIES and all(one["error"] for one in found["instruments"])


def test_one_failing_instrument_does_not_stop_the_others(tmp_path, two_coins):
    stored(tmp_path)
    stored(tmp_path, "ETH-USDT")
    found = update(tmp_path, server(("BTC-USDT", "ETH-USDT"), broken=("BTC-USDT",)))
    btc, eth = found["instruments"]
    assert "BTC-USDT" in btc["error"] and eth["error"] is None and found["ok"]
    assert newest(tmp_path, "ETH_USDT") == pd.Timestamp("2026-12-03 15:00", tz="UTC")
    assert newest(tmp_path) == pd.Timestamp("2026-11-30 15:00", tz="UTC")


def test_a_coin_without_stored_candles_is_not_given_a_short_history(tmp_path, one_coin):
    read = server()
    found = update(tmp_path, read)
    assert read.asked == [] and "no stored candles" in found["instruments"][0]["error"]
    assert found["coins"]["BTC/USDT"] == {"before": None, "after": None, "added": 0, "gaps": []}


def test_a_swap_is_fetched_only_where_swap_candles_are_already_stored(tmp_path, two_coins):
    stored(tmp_path)
    stored(tmp_path, "ETH-USDT")
    stored(tmp_path, "BTC-USDT-SWAP")
    found = update(tmp_path, server(("BTC-USDT", "ETH-USDT", "BTC-USDT-SWAP")))
    assert [(o["instrument"], o["kind"], o["pair"]) for o in found["instruments"]] == [
        ("BTC-USDT", "spot", "BTC/USDT"), ("ETH-USDT", "spot", "ETH/USDT"), ("BTC-USDT-SWAP", "swap", "BTC/USDT"),
    ]  # fmt: skip
    swap = pd.read_feather(tmp_path / "okx" / "futures" / "BTC_USDT_USDT-1h-futures.feather")
    assert swap["date"].iloc[-1] == pd.Timestamp("2026-12-03 15:00", tz="UTC")


def test_daily_files_go_once_their_monthly_archive_is_there_and_nothing_else_does(tmp_path, one_coin):
    stored(tmp_path, first="2026-11-30 16:00", hours=72)
    folder = tmp_path / "raw" / "daily"
    folder.mkdir(parents=True)
    names = ["BTC-USDT-candlesticks-2026-11-29.zip", "BTC-USDT-candlesticks-2026-12-01.zip", "notes.txt"]
    for name in names:
        (folder / name).write_bytes(b"x")
    (tmp_path / "raw" / "BTC-USDT-candlesticks-2026-11.zip").write_bytes(month_file("BTC-USDT", "2026-11"))
    update(tmp_path, server())
    assert sorted(path.name for path in folder.iterdir()) == sorted(names[1:])


def test_gaps_of_the_last_ninety_days_are_listed(tmp_path, one_coin):
    stored(tmp_path, first="2026-05-01 00:00", hours=2)
    stored_again = tmp_path / "seed-BTC-USDT"
    (stored_again / "b.csv").write_text(candles("BTC-USDT", "2026-05-02 00:00", 2))  # an old hole, outside the window
    (stored_again / "c.csv").write_text(candles("BTC-USDT", "2026-11-29 16:00", 2))
    (stored_again / "d.csv").write_text(candles("BTC-USDT", "2026-11-29 20:00", 20))  # two hours missing
    import_folder(stored_again, tmp_path / "okx")
    found = update(tmp_path, server(months=()), today=date(2026, 12, 1))
    gaps = found["coins"]["BTC/USDT"]["gaps"]
    assert ["2026-11-29T18:00:00+00:00", "2026-11-29T19:00:00+00:00"] in gaps
    assert all(end > "2026-09-01" for _, end in gaps)


def trial(data):
    return {"when": "2026-12-01T00:00:00+00:00", "version": "v", "data": data, "pairs": [], "seconds": 1,
            "train": {"trades": 40, "profit": 1.0, "drawdown": 1.0}, "weeks": [1.0]}  # fmt: skip


def test_strategies_measured_on_older_prices_are_named(tmp_path, one_coin, monkeypatch):
    stored(tmp_path)
    old, new = compare.names()[:2]
    compare.TRIALS.write_text(json.dumps({old: trial("before"), new: trial("now")}))
    asked = []
    monkeypatch.setattr(compare, "prices_now", lambda data=None: asked.append(data) or "now")
    found = update(tmp_path, server())
    assert found["stale"] == [old] and found["measured"] == 2 and asked == [tmp_path / "okx"]
    assert "not fetched" in found["funding"]


def test_prices_that_cannot_be_marked_make_every_measurement_old(tmp_path, one_coin, monkeypatch):
    stored(tmp_path)
    name = compare.names()[0]
    compare.TRIALS.write_text(json.dumps({name: trial("before")}))
    monkeypatch.setattr(compare, "prices_now", lambda data=None: None)
    assert update(tmp_path, server())["stale"] == [name]


def test_candles_that_disagree_stop_the_import_with_a_reason(tmp_path, one_coin):
    stored(tmp_path)
    (tmp_path / "raw").mkdir()
    other = candles("BTC-USDT", "2026-11-30 16:00", 1).replace("100.5", "100.7")
    (tmp_path / "raw" / "theirs.csv").write_text(other)
    found = update(tmp_path, server())
    assert not found["ok"] and "disagree" in found["why"]
    assert newest(tmp_path) == pd.Timestamp("2026-11-30 15:00", tz="UTC")


def test_a_report_that_cannot_be_read_counts_as_none():
    assert refresh.load() is None
    paper.LOGS.mkdir(parents=True)
    (paper.LOGS / "update.json").write_text("{half", encoding="utf-8")
    assert refresh.load() is None


@pytest.fixture
def own_folders(tmp_path, monkeypatch):
    monkeypatch.setattr(import_okx, "RAW", tmp_path / "raw")
    monkeypatch.setattr(market_data, "OKX_DATA", tmp_path / "okx")


def test_main_prints_the_lines_the_dashboard_follows(tmp_path, two_coins, own_folders, capsys):
    stored(tmp_path)
    stored(tmp_path, "ETH-USDT")
    read = server(("BTC-USDT", "ETH-USDT"), broken=("ETH-USDT",))
    assert refresh.main(today=TODAY, read=read) == 1
    out = capsys.readouterr().out.splitlines()
    assert out[:4] == ["STAGE BTC-USDT fetch", "STAGE ETH-USDT fetch", "STAGE all import", "STAGE all check"]
    assert "DONE BTC-USDT: fetched 1 month and 3 days" in out[4]
    assert out[5].startswith("FAILED ETH-USDT: ")
    assert not any(line.startswith("STOPPED") for line in out)


def test_main_answers_zero_when_nothing_failed_and_stopped_when_nothing_could_be_done(tmp_path, one_coin, own_folders, capsys):
    stored(tmp_path)
    assert refresh.main(today=TODAY, read=server()) == 0

    def never(address, timeout):
        raise urllib.error.URLError("no route")

    assert refresh.main(today=date(2026, 12, 10), read=never) == 1
    assert "STOPPED: " in capsys.readouterr().out
