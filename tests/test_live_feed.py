"""Funding rates and swap prices asked from OKX while paper trading runs. A pretended OKX, an invented clock, no waiting."""

import io
import json
import sqlite3
import sys
import threading
import urllib.error
from urllib.parse import parse_qs, urlsplit

import numpy as np
import pandas as pd
import pytest
from freqtrade.data.history import get_datahandler
from freqtrade.enums import CandleType

from okx_agent import basis, funding, journal, live_feed, safety
from okx_agent.analyst import Proposal


sys.path.append(str(safety.DEFAULT_CONFIG.parent / "strategies"))
import BasisTrend  # noqa: E402
import FundingTrend  # noqa: E402


START = live_feed._start  # the real one: every test but one runs without the thread
NOW = pd.Timestamp("2026-12-20 12:00:30", tz="UTC")
CANDLE = pd.Timestamp("2026-12-20 11:00", tz="UTC")  # the hour that closed half a minute ago
HOUR = pd.Timedelta(hours=1)
BUY = Proposal("BTC/USDT", CANDLE.to_pydatetime(), "buy", 1.0, "price above EMA200; a new week high", {"close": 100.0})


def ms(moment) -> int:
    return int(pd.Timestamp(moment).value // 1_000_000)


class Okx:
    """What OKX would answer: settlements every eight hours and candles every hour, newest first, in pages."""

    def __init__(self, days=40, now=NOW, rate=0.0001, above=0.0002):
        self.now, self.asked, self.down, self.instead = now, [], False, None
        self.rates = {"BTC-USDT-SWAP": {ms(at): rate for at in pd.date_range(end=now.floor("8h"), periods=days * 3, freq="8h")}}
        hours = pd.date_range(end=now.floor("h"), periods=days * 24, freq="h")  # the last one is still running
        self.closes = {
            "BTC-USDT": {ms(at): 100.0 for at in hours},
            "BTC-USDT-SWAP": {ms(at): 100.0 * (1 + above) for at in hours},
        }

    def __call__(self, url, timeout):
        assert url.startswith("https://www.okx.com/api/v5/") and timeout == live_feed.TIMEOUT
        self.asked.append(url)
        if self.down:
            raise urllib.error.URLError("no route to host")
        if self.instead is not None:
            return io.BytesIO(self.instead)
        asked = parse_qs(urlsplit(url).query)
        inst, after, limit = asked["instId"][0], int(asked.get("after", ["0"])[0]) or None, int(asked["limit"][0])
        funding_asked = "funding-rate-history" in url
        rows = (self.rates if funding_asked else self.closes).get(inst, {})
        times = [at for at in sorted(rows, reverse=True) if after is None or at < after][:limit]
        if funding_asked:
            data = [{"instId": inst, "fundingRate": "0.5", "realizedRate": repr(rows[at]), "fundingTime": str(at)} for at in times]
        else:
            running = ms(self.now.floor("h"))
            data = [[str(at), "1", "2", "0.5", repr(rows[at]), "9", "9", "9", "0" if at >= running else "1"] for at in times]
        return io.BytesIO(json.dumps({"code": "0", "msg": "", "data": data}).encode())

    def about(self, word):
        return [url for url in self.asked if word in url]


@pytest.fixture(autouse=True)
def quiet(monkeypatch, tmp_path):
    """No test reaches OKX, waits, starts the refresher or reads the owner's files."""

    def refuse(*_, **__):
        raise AssertionError("a test tried to reach OKX")

    live_feed.reset()
    waited = []
    monkeypatch.setattr(live_feed, "read", refuse)
    monkeypatch.setattr(live_feed, "wait", waited.append)
    monkeypatch.setattr(live_feed, "clock", lambda: NOW.to_pydatetime())
    monkeypatch.setattr(live_feed, "_start", lambda: None)
    monkeypatch.setattr(funding, "FUNDING", tmp_path / "funding")
    monkeypatch.setattr(basis, "OKX_DATA", tmp_path / "okx")
    yield waited
    live_feed.reset()


@pytest.fixture
def okx(monkeypatch):
    found = Okx()
    monkeypatch.setattr(live_feed, "read", found)
    monkeypatch.setattr(live_feed, "live", True)
    return found


def keep_rates(folder, rows: dict):
    """The file `funding.build` would have made."""
    folder.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        {"instrument_name": "BTC-USDT-SWAP", "date": pd.DatetimeIndex(list(rows)), "rate": list(rows.values())}
    ).to_feather(folder / funding.KEPT)


def keep_candles(folder, last, count, coin=100.0, swap=101.0):
    """Candle files of the coin and its swap as `import_okx` writes them, the newest hour opening at `last`."""
    folder.mkdir(parents=True, exist_ok=True)
    dates = pd.date_range(end=last, periods=count, freq="h", tz="UTC")
    for name, close, market in (("BTC/USDT", coin, CandleType.SPOT), ("BTC/USDT:USDT", swap, CandleType.FUTURES)):
        frame = pd.DataFrame({"date": dates, "open": close, "high": close, "low": close, "close": close, "volume": 1.0})
        get_datahandler(folder, "feather").ohlcv_store(name, "1h", frame, market)


def incidents():
    db = sqlite3.connect(journal.JOURNAL)
    try:
        return [row[0] for row in db.execute("SELECT what FROM incidents WHERE source = 'live feed'")]
    except sqlite3.OperationalError:
        return []
    finally:
        db.close()


def test_the_numbers_the_check_speaks_of_are_the_analysts_own():
    assert live_feed.FEWEST == {"funding": FundingTrend.FEWEST, "basis": BasisTrend.FEWEST}
    assert live_feed.FRESH == FundingTrend.FRESH and live_feed.BACK == FundingTrend.MONTH == BasisTrend.MONTH
    assert live_feed.MONTH == ms(pd.Timestamp(0) + live_feed.BACK) and live_feed.RECENT == ms(pd.Timestamp(0) + live_feed.FRESH)
    assert funding.swap("BTC/USDT") == "BTC-USDT-SWAP"


def test_the_first_question_pages_back_thirty_days_and_waits_between_the_pages(okx, quiet):
    found = live_feed.funding("BTC/USDT")
    assert found.name == "rate" and str(found.index.tz) == "UTC" and found.index.is_monotonic_increasing
    # The realised rate, not the announced one, and nothing that had not happened yet.
    assert set(found) == {0.0001} and found.index[-1] == pd.Timestamp("2026-12-20 08:00", tz="UTC")
    # A hundred settlements reach back more than thirty days: one question is enough.
    asked = okx.about("funding-rate-history")
    assert len(asked) == 1 and found.index[0] <= NOW - live_feed.BACK and "after" not in asked[0] and "instId=BTC-USDT-SWAP" in asked[0]
    hours = live_feed.basis("BTC/USDT")
    assert hours.name == "basis" and hours.tolist() == pytest.approx([0.0002] * len(hours))
    # Thirty days of hours are eight pages, each beginning before the oldest row of the one before.
    # Only closed hours: the one that is running is in OKX's answer and in nobody's basis.
    assert hours.index[-1] == CANDLE and hours.index[0] <= NOW - live_feed.BACK and len(hours) >= 720
    coin = [url for url in okx.asked if "instId=BTC-USDT&" in url]
    assert len(coin) == 8 and "/market/candles?" in coin[0] and all("/market/history-candles?" in url for url in coin[1:])
    assert f"after={ms(NOW.floor('h') - 99 * HOUR)}" in coin[1]
    assert len(okx.about("instId=BTC-USDT-SWAP&bar=1H")) == 8
    assert quiet == [live_feed.GAP] * len(okx.asked) and live_feed.stamp == 2
    # Asked again, nothing is fetched: the refresher does that.
    live_feed.funding("BTC/USDT"), live_feed.basis("BTC/USDT")
    assert len(okx.asked) == 17


def test_while_it_is_off_the_files_are_read_as_ever_and_okx_is_never_asked(tmp_path):
    first = pd.Timestamp("2026-12-01", tz="UTC")
    keep_rates(tmp_path / "funding", {first: 0.0003, first + 8 * HOUR: 0.0004})
    keep_candles(tmp_path / "okx", first + 2 * HOUR, 3)
    assert live_feed.live is False
    rates, hours = funding.load("BTC/USDT"), basis.load("BTC/USDT")
    # Exactly what the files hold, by the very function that reads them.
    assert rates.equals(funding.stored("BTC/USDT")) and rates.tolist() == [0.0003, 0.0004] and rates.name == "rate"
    assert hours.equals(basis.stored("BTC/USDT")) and hours.tolist() == pytest.approx([0.01] * 3) and hours.name == "basis"
    assert funding.fingerprint({"BTC/USDT": rates}) == funding.fingerprint({"BTC/USDT": funding.stored("BTC/USDT", tmp_path / "funding")})
    assert funding.load("ETH/USDT").empty and basis.load("ETH/USDT").empty and live_feed.stamp == 0


def test_live_rows_fill_what_the_files_lack_and_the_file_wins_where_both_have_one(tmp_path, okx):
    # The files end two days ago. Their last settlement and their last hours are also in OKX's answer, with other numbers.
    last = pd.Timestamp("2026-12-18 08:00", tz="UTC")
    keep_rates(tmp_path / "funding", {last - 8 * HOUR: 0.0007, last: 0.0009})
    keep_candles(tmp_path / "okx", last, 5)
    before = sorted(path.name for path in tmp_path.rglob("*") if path.is_file())
    rates, hours = funding.load("BTC/USDT"), basis.load("BTC/USDT")
    assert rates[last] == 0.0009 and rates[last - 8 * HOUR] == 0.0007 and rates[last + 8 * HOUR] == 0.0001
    assert rates.index.is_unique and rates.index.is_monotonic_increasing and rates.name == "rate"
    assert rates.index[-1] == pd.Timestamp("2026-12-20 08:00", tz="UTC")
    assert hours[last] == pytest.approx(0.01) and hours[last + HOUR] == pytest.approx(0.0002) and hours.index[-1] == CANDLE
    assert hours.index.is_unique and hours.index.is_monotonic_increasing and hours.name == "basis"
    # A given folder is joined the same way, and nothing that was fetched is written anywhere.
    assert funding.load("BTC/USDT", tmp_path / "funding").equals(rates)
    assert sorted(path.name for path in tmp_path.rglob("*") if path.is_file() and "sqlite" not in path.name) == before
    # Switched off again, the files alone answer.
    live_feed.live = False
    assert funding.load("BTC/USDT").index[-1] == last and basis.load("BTC/USDT").index[-1] == last


def test_only_hours_that_both_markets_closed_have_a_basis(okx):
    gone = ms(CANDLE - 3 * HOUR)
    del okx.closes["BTC-USDT-SWAP"][gone]
    hours = live_feed.basis("BTC/USDT")
    assert CANDLE - 3 * HOUR not in hours.index and CANDLE - 2 * HOUR in hours.index and CANDLE - 4 * HOUR in hours.index
    assert NOW.floor("h") not in hours.index


def test_a_broken_answer_is_dropped_and_written_down_once(okx):
    live_feed.funding("BTC/USDT")
    known, stamp = live_feed.funding("BTC/USDT"), live_feed.stamp
    for broken in (b"<html>Just a moment...</html>", b'{"code":"50011","msg":"Too Many Requests","data":[]}', b'{"code":"0"}', b"[1, 2]"):
        okx.instead = broken
        live_feed.refresh(), live_feed.refresh()
        assert live_feed.funding("BTC/USDT").equals(known) and live_feed.stamp == stamp
    said = incidents()
    # One for an answer that cannot be read, one for a refusal: not one for each of the eight failures.
    assert len(said) == 2 and all("funding rates of BTC/USDT" in line and "kept" in line for line in said)
    assert sum("code 50011: Too Many Requests" in line for line in said) == 1
    # Rows without a time, with words for numbers, with an absurd rate, of another swap or from the future are dropped one by one.
    later = ms(NOW.floor("8h") + 8 * HOUR)
    okx.instead = json.dumps({"code": "0", "data": [
        {"instId": "BTC-USDT-SWAP", "fundingRate": "0.0003", "realizedRate": "", "fundingTime": str(ms(NOW) - 5)},
        {"instId": "BTC-USDT-SWAP", "fundingRate": "0.0002"},
        {"instId": "BTC-USDT-SWAP", "realizedRate": "high", "fundingTime": str(ms(NOW) - 6)},
        {"instId": "BTC-USDT-SWAP", "realizedRate": "5", "fundingTime": str(ms(NOW) - 7)},
        {"instId": "ETH-USDT-SWAP", "realizedRate": "0.0002", "fundingTime": str(ms(NOW) - 8)},
        {"instId": "BTC-USDT-SWAP", "realizedRate": "0.0002", "fundingTime": str(later)},
        "a row that is no row", None,
    ]}).encode()  # fmt: skip
    live_feed.refresh(), live_feed.refresh()
    found = live_feed.funding("BTC/USDT")
    # Only the one settled row came in, with the announced rate where no realised one is named.
    assert len(found) == len(known) + 1 and found.iloc[-1] == 0.0003 and live_feed.stamp == stamp + 1
    assert len(incidents()) == 3 and "rows of OKX's answer could not be read" in incidents()[-1]
    # Once everything answers again, the next trouble is a new one.
    okx.instead = None
    live_feed.refresh()
    okx.down = True
    live_feed.refresh(), live_feed.refresh()
    assert len(incidents()) == 4 and "could not be reached" in incidents()[-1]
    assert live_feed.funding("BTC/USDT").equals(found)


def test_candle_rows_that_cannot_be_read_are_dropped(okx):
    hour = ms(CANDLE)
    okx.instead = json.dumps({"code": "0", "data": [
        [str(hour), "1", "1", "1", "100", "1", "1", "1", "1"],
        [str(hour - 3_600_000), "1", "1", "1", "100", "1", "1", "1", "0"],  # not closed, says OKX
        [str(hour - 2 * 3_600_000), "1", "1", "1", "many", "1", "1", "1", "1"],
        [str(hour - 3 * 3_600_000 + 5), "1", "1", "1", "100", "1", "1", "1", "1"],  # no full hour
        [str(hour + 9 * 3_600_000), "1", "1", "1", "100", "1", "1", "1", "1"],  # the future
        [str(hour - 4 * 3_600_000), "1", "1", "1", "-3", "1", "1", "1", "1"],
        ["soon"], {"ts": hour},
        [str(hour - 5 * 3_600_000), "1", "1", "1", "100"],  # no word on whether it closed: its hour is over
    ]}).encode()  # fmt: skip
    hours = live_feed.basis("BTC/USDT")
    assert hours.index.tolist() == [CANDLE - 5 * HOUR, CANDLE] and hours.tolist() == [0.0, 0.0]
    assert len(incidents()) == 1 and "rows of OKX's answer could not be read" in incidents()[0]


def test_a_first_fetch_that_broke_half_way_is_finished_later_without_a_hole(okx):
    whole = okx.__call__
    count = []

    def cut(url, timeout):
        count.append(url)
        if len(count) == 3:
            return io.BytesIO(b"<html>Just a moment...</html>")
        return whole(url, timeout)

    live_feed.read = cut
    first = live_feed.basis("BTC/USDT")
    # The coin's third page failed: its 200 newest hours are kept, and the swap was fetched whole.
    assert len(first) == 199 and first.index[-1] == CANDLE and len(incidents()) == 1
    live_feed.refresh()
    again = live_feed.basis("BTC/USDT")
    assert len(again) >= 720 and (again.index.to_series().diff().dropna() == HOUR).all() and live_feed.stamp == 2


def test_after_a_long_sleep_new_rows_are_only_taken_when_they_reach_the_old_ones(okx, monkeypatch):
    live_feed.basis("BTC/USDT")
    held = live_feed.basis("BTC/USDT")
    # Ten days later OKX answers one page and then fails: the page would stand alone above a hole of nine days.
    later = NOW + pd.Timedelta(days=10)
    woken = Okx(days=60, now=later)
    count = []

    def cut(url, timeout):
        count.append(url)
        if len(count) == 2:
            raise urllib.error.URLError("reset")
        return woken(url, timeout)

    monkeypatch.setattr(live_feed, "clock", lambda: later.to_pydatetime())
    monkeypatch.setattr(live_feed, "read", cut)
    live_feed.refresh()
    assert live_feed.basis("BTC/USDT").equals(held)
    live_feed.refresh()
    found = live_feed.basis("BTC/USDT")
    assert found.index[-1] == later.floor("h") - HOUR and (found.index.to_series().diff().dropna() == HOUR).all()


def test_the_check_names_one_reason_when_okx_cannot_be_reached():
    okx = Okx()
    okx.down = True
    for need in ("funding", "basis"):
        okx.asked.clear()
        found = live_feed.ready(need, ["BTC/USDT", "ETH/USDT", "SOL/USDT"], read=okx, now=NOW, wait=lambda _: None)
        assert len(found) == 1 and found[0].startswith("OKX cannot be reached from this network") and "no route to host" in found[0]
        assert len(okx.asked) == 1  # the other pairs are not made to wait for the same silence
    # Nothing was kept and nothing written down: this is a question, not the feed.
    assert live_feed.stamp == 0 and incidents() == []


def test_the_check_names_each_pair_whose_history_is_too_short():
    okx, quiet, now = Okx(days=4), lambda _: None, NOW + pd.Timedelta(minutes=5)
    okx.rates["ETH-USDT-SWAP"] = {}
    found = live_feed.ready("funding", ["BTC/USDT", "ETH/USDT"], read=okx, now=now, wait=quiet)
    assert found == [
        "BTC/USDT: OKX and the files together gave 12 settlements of the last 30 days, and 60 are needed",
        "ETH/USDT: OKX and the files together gave 0 settlements of the last 30 days, and 60 are needed",
    ]
    found = live_feed.ready("basis", ["BTC/USDT", "ETH/USDT"], read=okx, now=now, wait=quiet)
    assert len(found) == 2 and found[0].startswith("BTC/USDT: OKX and the files together gave 95 hours of the last 30 days")
    assert found[0].endswith("and 360 are needed") and found[1].startswith("ETH/USDT: OKX and the files together gave 0 hours")
    # Enough history that ends too early is said as what it is.
    stale = Okx()
    for at in sorted(stale.rates["BTC-USDT-SWAP"])[-2:]:
        del stale.rates["BTC-USDT-SWAP"][at]
    del stale.closes["BTC-USDT"][ms(CANDLE)]
    assert live_feed.ready("funding", ["BTC/USDT"], read=stale, now=now, wait=quiet) == [
        "BTC/USDT: the newest settlement is from 2026-12-19 16:00 UTC, more than 8 hours before the hour to decide"
    ]
    assert live_feed.ready("basis", ["BTC/USDT"], read=stale, now=now, wait=quiet) == [
        "BTC/USDT: the hour that closed last (2026-12-20 11:00 UTC) has no closed swap candle and coin candle"
    ]
    # In the first two minutes of an hour OKX may not have closed the last one yet: the hour before it is asked for.
    assert live_feed.ready("basis", ["BTC/USDT"], read=stale, now=NOW, wait=quiet) == []


def test_the_check_is_content_when_one_pair_can_be_decided_and_never_raises(tmp_path):
    okx, quiet = Okx(), lambda _: None
    assert live_feed.ready("funding", ["ETH/USDT", "BTC/USDT", "SOL/USDT"], read=okx, now=NOW, wait=quiet) == []
    assert not okx.about("SOL-USDT")  # it stops at the first pair that can be decided
    okx.asked.clear()
    assert live_feed.ready("basis", ["BTC/USDT", "ETH/USDT"], read=okx, now=NOW.to_pydatetime(), wait=quiet) == []
    assert 0 < len(okx.asked) <= 2 * live_feed.READY_PAGES
    # With files that reach near today, a page of each is enough.
    keep_candles(tmp_path / "okx", CANDLE - 30 * HOUR, 700)
    okx.asked.clear()
    assert live_feed.ready("basis", ["BTC/USDT"], read=okx, now=NOW, wait=quiet) == [] and len(okx.asked) == 2
    # Whatever goes wrong comes back as a reason.
    okx.instead = b"<html>"
    assert live_feed.ready("funding", ["BTC/USDT"], read=okx, now=NOW, wait=quiet) == [
        "BTC/USDT: OKX answered with something that is not its usual answer"
    ]

    def burst(url, timeout):
        raise RuntimeError("something nobody thought of")

    found = live_feed.ready("funding", ["BTC/USDT"], read=burst, now=NOW, wait=quiet)
    assert len(found) == 1 and "could not be checked" in found[0] and "something nobody thought of" in found[0]
    assert live_feed.ready("weather", ["BTC/USDT"], read=okx, now=NOW) == ["there is no live feed called 'weather'"]
    assert len(live_feed.ready("basis", [], read=okx, now=NOW)) == 1
    assert live_feed.ready("basis", ["btc usdt&x=1"], read=okx, now=NOW, wait=quiet) == ["btc usdt&x=1: it is not a pair such as BTC/USDT"]


def test_with_the_feed_both_analysts_know_their_source_for_the_hour_that_just_closed(okx):
    found = FundingTrend.decide(BUY, funding.load("BTC/USDT"))
    assert found.confidence == 1.0 and found.reason.endswith("funding is known; the bet on a rise is not crowded")
    assert found.evidence["funding_settlements"] == 90.0
    found = BasisTrend.decide(BUY, basis.load("BTC/USDT"))
    assert found.confidence == 1.0 and found.reason.endswith("basis is known; the swap is not dearer than usual")
    assert found.evidence["basis_hours"] == 720.0
    # Without it, the same hour is refused by both: this is what paper trading did before.
    live_feed.live = False
    assert FundingTrend.decide(BUY, funding.load("BTC/USDT")).reason.endswith("funding: not known for this hour")
    assert BasisTrend.decide(BUY, basis.load("BTC/USDT")).reason.endswith("basis: not known for this hour")


def rising(last=CANDLE):
    close = 1000 + np.arange(500) * 0.5
    dates = pd.date_range(end=last, periods=len(close), freq="h", tz="UTC")
    return pd.DataFrame({"date": dates, "open": close, "high": close + 1, "low": close - 1, "close": close, "volume": 10.0})


@pytest.mark.parametrize(("module", "need"), [(FundingTrend, "funding"), (BasisTrend, "basis")])
def test_an_analyst_loads_again_when_the_stamp_changed_and_not_otherwise(module, need, okx, monkeypatch):
    files, asked = getattr(sys.modules["okx_agent"], need), []
    whole = files.load
    monkeypatch.setattr(files, "load", lambda pair: asked.append(pair) or whole(pair))
    analyst = getattr(module, f"{module.__name__}Analyst")()
    first = analyst.propose("BTC/USDT", rising())
    assert first.action == "buy" and first.confidence == 1.0 and f"{need} is known" in first.reason
    analyst.propose("BTC/USDT", rising())
    assert asked == ["BTC/USDT"]
    # A refresh that brought nothing changes nothing; one that brought a row is loaded.
    live_feed.refresh()
    analyst.propose("BTC/USDT", rising())
    assert asked == ["BTC/USDT"]
    okx.rates["BTC-USDT-SWAP"][ms(NOW) - 1000] = 0.0002
    live_feed._rows.get(("spot", "BTC/USDT"), {}).pop(ms(CANDLE - 5 * HOUR), None)  # an hour the feed did not have yet
    live_feed.refresh()
    analyst.propose("BTC/USDT", rising())
    assert len(asked) == 2
    # In a backtest the feed is off: one load for each pair, whatever the stamp does, and OKX is not asked.
    live_feed.live = False
    seen, calm = len(okx.asked), getattr(module, f"{module.__name__}Analyst")()
    for _ in range(3):
        live_feed.stamp += 1
        calm.propose("BTC/USDT", rising())
    assert len(asked) == 3 and len(okx.asked) == seen


def test_the_hour_that_just_closed_is_fetched_for_the_decision_and_asked_again_when_okx_is_late(okx, monkeypatch, quiet):
    live_feed.basis("BTC/USDT")
    # An hour passes with no refresh in between; OKX closes the new hour only at the second question.
    later, new = NOW + HOUR, CANDLE + HOUR
    late = Okx(now=later)
    calls = []

    def slow(url, timeout):
        calls.append(url)
        return (okx if len(calls) <= 2 else late)(url, timeout)

    monkeypatch.setattr(live_feed, "read", slow)
    monkeypatch.setattr(live_feed, "clock", lambda: later.to_pydatetime())
    quiet.clear()
    stamp = live_feed.stamp
    assert live_feed.caught_up("basis", "BTC/USDT", new.to_pydatetime()) == stamp + 1
    assert live_feed.basis("BTC/USDT").index[-1] == new and len(calls) == 4 and quiet.count(live_feed.PAUSE) == 1
    assert BasisTrend.decide(Proposal("BTC/USDT", new.to_pydatetime(), "buy", 1.0, "up", {}), basis.load("BTC/USDT")).confidence == 1.0
    # It is there now: nothing more is asked. Nor for a candle of long ago, nor twice within seconds while OKX is down.
    live_feed.caught_up("basis", "BTC/USDT", new.to_pydatetime())
    live_feed.caught_up("basis", "BTC/USDT", (new - 50 * HOUR).to_pydatetime())
    assert len(calls) == 4
    okx.down = late.down = True
    for moment in (later + HOUR, later + HOUR + pd.Timedelta(seconds=5)):
        monkeypatch.setattr(live_feed, "clock", lambda moment=moment: moment.to_pydatetime())
        assert live_feed.caught_up("basis", "BTC/USDT", (new + HOUR).to_pydatetime()) == stamp + 1
    assert len(calls) == 5 and len(incidents()) == 1

    def burst(url, timeout):
        raise RuntimeError("something nobody thought of")

    # Whatever happens, the analyst gets its stamp back and decides on what is known.
    monkeypatch.setattr(live_feed, "read", burst)
    assert live_feed.caught_up("funding", "ETH/USDT", new.to_pydatetime()) == stamp + 1
    assert live_feed.caught_up("basis", "BTC/USDT", "no time at all") == stamp + 1


def test_the_refresher_never_raises_out_of_its_thread_and_ends_when_told(okx, monkeypatch):
    live_feed.funding("BTC/USDT")

    def burst():
        raise RuntimeError("something nobody thought of")

    monkeypatch.setattr(live_feed, "refresh", burst)
    live_feed._round(), live_feed._round()
    assert len(incidents()) == 1 and "something nobody thought of" in incidents()[0]
    # Off, it asks nothing at all.
    asked = []
    monkeypatch.setattr(live_feed, "refresh", lambda: asked.append(1))
    live_feed.live = False
    live_feed._round()
    live_feed.live = True
    live_feed._round()
    assert asked == [1]
    # The real thread: it turns as often as it is let, and `stop` ends it at once though its wait is ten minutes.
    monkeypatch.setattr(live_feed, "_start", START)
    turned = threading.Event()
    monkeypatch.setattr(live_feed, "EVERY", 0)
    monkeypatch.setattr(live_feed, "_round", turned.set)
    live_feed._start()
    thread = live_feed._thread
    assert thread.daemon and turned.wait(5)
    live_feed._start()
    assert live_feed._thread is thread
    monkeypatch.setattr(live_feed, "EVERY", 600)
    live_feed.stop()
    assert not thread.is_alive() and live_feed._thread is None


def test_the_question_about_the_hour_before_does_not_use_up_the_pause_of_the_hour_decided(okx, monkeypatch):
    live_feed.basis("BTC/USDT")
    # An hour passes with no refresh in between. The gate walks its candles oldest first: it asks about the
    # hour before the decided one, which is known already, and a moment later about the hour to decide.
    later, new = NOW + HOUR, CANDLE + HOUR
    now_okx, calls = Okx(now=later), []

    def answered(url, timeout):
        calls.append(url)
        return now_okx(url, timeout)

    monkeypatch.setattr(live_feed, "read", answered)
    monkeypatch.setattr(live_feed, "clock", lambda: later.to_pydatetime())
    live_feed.caught_up("basis", "BTC/USDT", CANDLE.to_pydatetime())
    assert calls == []  # nothing of that hour is missing, so nothing is asked
    # The pause was once kept for the pair alone: the first question used it up, the decided hour was never
    # fetched, and BasisTrend answered "not known" for every purchase that followed another one.
    live_feed.caught_up("basis", "BTC/USDT", new.to_pydatetime())
    assert len(calls) == 2 and live_feed.basis("BTC/USDT").index[-1] == new
    assert BasisTrend.decide(Proposal("BTC/USDT", new.to_pydatetime(), "buy", 1.0, "up", {}), basis.load("BTC/USDT")).confidence == 1.0
    # The same hour of the same pair is still not asked twice within the pause, while OKX is down.
    now_okx.down = True
    for _ in range(3):
        live_feed.caught_up("basis", "BTC/USDT", (new + HOUR).to_pydatetime())
    assert len(calls) == 3
    # Hours too old to be fetched for are forgotten, so what is remembered never grows with the hours.
    monkeypatch.setattr(live_feed, "clock", lambda: (later + 9 * HOUR).to_pydatetime())
    live_feed.caught_up("basis", "BTC/USDT", (new + 9 * HOUR).to_pydatetime())
    assert [candle for _, _, candle in live_feed._chased] == [ms(new + 9 * HOUR)]
