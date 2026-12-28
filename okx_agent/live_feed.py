"""Funding rates and swap prices while paper trading runs, asked from OKX's public, keyless API.

Two analysts read something beside the candles: funding rates and the basis (swap over coin). Both come
from files, and in paper trading the files end days or months before the hour that is decided, so both
analysts would refuse every purchase. This module asks OKX for what the files lack and keeps it in memory.

Nothing here is used while `live` is False: backtests, experiments and their fingerprints never see a live
row. Nothing fetched is ever written beside the candles, because that would change the mark of the prices
and make every measurement old. Where a file and OKX both name a settlement or an hour, the file's word stands.

The first question about a pair fetches the last 30 days at once, in pages. After that a background thread
asks again every `EVERY` seconds, and an analyst that is about to decide a candle has the newest page
fetched right then (`caught_up`), because the hour that just closed is not there ten minutes earlier.
A failure keeps what is known, is tried again, and is written down once per cause, not once per failure.
"""

import json
import math
import re
import threading
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from functools import partial

import pandas as pd

from okx_agent import journal


# OKX's v5 public API. No key is sent and nothing that names the owner.
FUNDING_HISTORY = "https://www.okx.com/api/v5/public/funding-rate-history?instId={inst}&limit={limit}"
CANDLES = "https://www.okx.com/api/v5/market/candles?instId={inst}&bar=1H&limit={limit}"  # the newest hours
HISTORY_CANDLES = "https://www.okx.com/api/v5/market/history-candles?instId={inst}&bar=1H&limit={limit}"  # older ones
LIMIT = 100  # rows in one answer
TIMEOUT = 6  # seconds for one question
LARGEST = 2_000_000  # bytes: a hundred rows are a few thousand
GAP = 0.15  # seconds after every question: OKX allows about 20 in 2 seconds per endpoint
PAIR = re.compile(r"[A-Z0-9]{1,12}/[A-Z]{3,5}")

EVERY = 600  # seconds between two refreshes in the background
BACK = pd.Timedelta(days=30)  # how far back the first fetch goes: the month both analysts compare with
PAGES = 12  # answers at most for one series in one go: 720 hours are 8
READY_PAGES = 8  # the same for the check before the start
HOUR = 3_600_000  # milliseconds
MONTH, RECENT = 30 * 24 * HOUR, 8 * HOUR  # BACK and FRESH in milliseconds
SOON = 20_000  # milliseconds before the same pair is fetched again for the same decision
CHASED = 3 * HOUR  # a candle older than this is not fetched for: it is not the one being decided
TRIES, PAUSE = 3, 2.0  # the hour that just closed can be seconds late at OKX: asked again after 2 seconds
GRACE = pd.Timedelta(minutes=2)  # the check before the start does not ask for an hour that closed this moment

# What the analysts ask of their source, repeated here so that the check can say it in words.
# A test holds these equal to the constants of FundingTrend.py and BasisTrend.py.
FEWEST = {"funding": 60, "basis": 360}
FRESH = pd.Timedelta(hours=8)
KINDS = {"funding": ("funding",), "basis": ("spot", "swap")}  # the series each need is made of
WORDS = {"funding": "funding rates", "basis": "swap prices"}

live: bool = False  # the gate sets it in the Freqtrade process when the run is paper trading
stamp: int = 0  # goes up whenever a fetch brought something new
read = urllib.request.urlopen
wait = time.sleep


def clock() -> datetime:
    return datetime.now(UTC)


_lock = threading.RLock()  # the shared state below: the trading loop reads while the refresher writes
_net = threading.Lock()  # one series is fetched at a time
_rows: dict[tuple[str, str], dict[int, float]] = {}  # (kind, pair) -> time in ms -> rate or closing price
_whole: set[tuple[str, str]] = set()  # series whose first fetch reached 30 days back
_asked: dict[str, set[str]] = {need: set() for need in KINDS}
_chased: dict[tuple[str, str, int], int] = {}  # (need, pair, candle) -> when it was last fetched for that decision
_told: set[str] = set()  # causes already written down as an incident
_thread: threading.Thread | None = None
_halt = threading.Event()


class _Broken(Exception):
    """One question to OKX brought no usable answer. `cause` is what is written down once."""

    def __init__(self, cause: str, what: str) -> None:
        super().__init__(what)
        self.cause = cause


def _ms(moment) -> int:
    moment = pd.Timestamp(moment)
    return int((moment.tz_localize("UTC") if moment.tzinfo is None else moment).value // 1_000_000)


def _ask(url: str, reader=None, waiter=None) -> list:
    """The one place that reaches the network: one question, and the rows of its answer."""
    try:
        with (reader or read)(url, timeout=TIMEOUT) as answer:
            body = answer.read(LARGEST + 1)
    except urllib.error.HTTPError as error:
        raise _Broken("refused", f"OKX refused the question (HTTP {error.code})") from None
    except (OSError, ValueError) as error:
        raise _Broken("unreachable", f"OKX could not be reached ({error})") from None
    finally:
        (waiter or wait)(GAP)
    try:
        found = json.loads(body.decode("utf-8", "replace") if isinstance(body, bytes) else body)
    except (ValueError, TypeError, AttributeError):
        found = None
    if not isinstance(found, dict):
        raise _Broken("unreadable", "OKX answered with something that is not its usual answer")
    if found.get("code") != "0":
        raise _Broken("refused", f"OKX refused the question (code {str(found.get('code'))[:20]}: {str(found.get('msg'))[:80]})")
    if not isinstance(found.get("data"), list):
        raise _Broken("unreadable", "OKX answered without any rows")
    return found["data"]


def _url(address: str, inst: str, after: int | None) -> str:
    return address.format(inst=inst, limit=LIMIT) + (f"&after={after}" if after is not None else "")


def _settlements(data: list, inst: str, now: int) -> tuple[dict[int, float], int | None, int]:
    """The settlements of one answer, the oldest time it names, and how many rows were dropped."""
    from okx_agent import funding as files  # here, not above: that module reads this one

    rows, times, bad = {}, [], 0
    for row in data:
        try:
            at = int(row["fundingTime"])
            times.append(at)
            # What was really paid, where OKX says it; otherwise the rate that was announced.
            rate = float(row.get("realizedRate") or row["fundingRate"])
            if row.get("instId", inst) != inst or not math.isfinite(rate) or abs(rate) >= files.ABSURD or not 0 < at <= now:
                raise ValueError
        except (TypeError, ValueError, KeyError, AttributeError):
            bad += 1
            continue
        rows[at] = rate
    if data and not times:
        raise _Broken("unreadable", "OKX answered with rows that have no time")
    return rows, min(times, default=None), bad


def _closed(data: list, now: int) -> tuple[dict[int, float], int | None, int]:
    """The closing prices of the closed hours of one answer, the oldest time it names, and how many rows were dropped."""
    rows, times, bad = {}, [], 0
    for row in data:
        try:
            if not isinstance(row, list | tuple):
                raise TypeError
            at, close = int(row[0]), float(row[4])
            times.append(at)
            if at <= 0 or at % HOUR or at > now or not math.isfinite(close) or close <= 0:
                raise ValueError
        except (TypeError, ValueError, IndexError):
            bad += 1
            continue
        # The hour that is still running is in the answer too: it is no fault, and it is never counted.
        if (len(row) < 9 or row[8] == "1") and at + HOUR <= now:
            rows[at] = close
    if data and not times:
        raise _Broken("unreadable", "OKX answered with rows that have no time")
    return rows, min(times, default=None), bad


def _page(kind: str, pair: str, now: int, ask, after: int | None) -> tuple[dict[int, float], int | None, int]:
    """One answer of one series, newest first: everything before `after`, or the newest rows."""
    if not PAIR.fullmatch(pair):
        raise _Broken("pair", "it is not a pair such as BTC/USDT")
    inst = pair.replace("/", "-") + ("" if kind == "spot" else "-SWAP")
    if kind == "funding":
        return _settlements(ask(_url(FUNDING_HISTORY, inst, after)), inst, now)
    if after is not None:
        return _closed(ask(_url(HISTORY_CANDLES, inst, after)), now)
    try:
        return _closed(ask(_url(CANDLES, inst, None)), now)
    except _Broken as broken:
        if broken.cause == "unreachable":
            raise
        # The history has the same rows, only later: better an hour late than none.
        return _closed(ask(_url(HISTORY_CANDLES, inst, None)), now)


def _down(page, stop: int, pages: int, after: int | None = None) -> tuple[dict[int, float], bool, int, _Broken | None]:
    """Pages back in time until `stop` is reached. Says the rows, whether it got there, the rows dropped, and what broke."""
    rows, bad = {}, 0
    for _ in range(pages):
        try:
            found, oldest, dropped = page(after)
        except _Broken as broken:
            return rows, False, bad, broken
        rows |= found
        bad += dropped
        # An empty answer is the end of what OKX has. One that does not go further back would be asked for ever.
        if oldest is None or oldest <= stop or (after is not None and oldest >= after):
            return rows, True, bad, None
        after = oldest
    return rows, False, bad, None


def _fill(key: tuple[str, str], ask, now: int) -> tuple[bool, int, _Broken | None]:
    """Fetches what one series lacks: the newest rows, and on the first fetch the 30 days before them."""
    with _net:
        with _lock:
            have, whole = dict(_rows.get(key, {})), key in _whole
        page, horizon = partial(_page, key[0], key[1], now, ask), now - MONTH
        fresh, done, bad, broken = _down(page, max(horizon, max(have, default=0)), PAGES)
        if have and not done:
            # New rows that do not reach down to the ones held would leave a hole nobody finds again: next time.
            fresh = {}
        if not whole and broken is None and (done or not have):
            lowest = min(have | fresh, default=None)
            if lowest is None or lowest <= horizon or (done and not have):
                whole = True
            else:
                older, whole, dropped, broken = _down(page, horizon, PAGES, lowest)
                fresh |= older
                bad += dropped
        with _lock:
            kept = _rows.setdefault(key, {})
            new = {at: value for at, value in fresh.items() if kept.get(at) != value}
            kept |= new
            if whole:
                _whole.add(key)
    return bool(new), bad, broken


def _tell(cause: str, what: str) -> None:
    """One incident per cause. The journal may be busy: the feed goes on either way."""
    with _lock:
        if cause in _told:
            return
        _told.add(cause)
    try:
        journal.incident("live feed", what)
    except Exception:
        pass


def _update(need: str, pair: str) -> bool:
    """Fetches one pair's series now. Says whether everything answered and could be read."""
    global stamp
    ask, now, clean, changed = partial(_ask), _ms(clock()), True, False
    for kind in KINDS[need]:
        new, bad, broken = _fill((kind, pair), ask, now)
        changed = changed or new
        if broken is not None:
            clean = False
            _tell(broken.cause, f"{WORDS[need]} of {pair}: {broken}. What is known is kept, and it is asked again")
            if broken.cause == "unreachable":
                break  # the other market would only wait for the same silence
        if bad:
            clean = False
            _tell("rows", f"{WORDS[need]} of {pair}: {bad} rows of OKX's answer could not be read and were dropped")
    if changed:
        with _lock:
            stamp += 1
    return clean


def refresh() -> None:
    """Asks again for every pair asked about so far."""
    with _lock:
        wanted = [(need, pair) for need in KINDS for pair in sorted(_asked[need])]
    clean = [_update(need, pair) for need, pair in wanted]
    if all(clean):
        # Everything answered: the next trouble is a new one, and is written down again.
        with _lock:
            _told.clear()


def _round() -> None:
    """One turn of the refresher. Nothing may end the thread: paper trading would go on without its feed."""
    try:
        if live:
            refresh()
    except Exception as error:
        _tell("fault", f"a refresh failed and is tried again: {error!r}")


def _run(halt: threading.Event) -> None:
    while not halt.wait(EVERY):
        _round()


def _start() -> None:
    global _thread, _halt
    with _lock:
        if _thread is not None and _thread.is_alive():
            return
        _halt = threading.Event()
        _thread = threading.Thread(target=_run, args=(_halt,), name="okx-live-feed", daemon=True)
        _thread.start()


def _ensure(need: str, pair: str) -> None:
    """The first question about a pair fetches at once, and from then on the refresher keeps it."""
    with _lock:
        known = pair in _asked[need]
        _asked[need].add(pair)
    if not known:
        try:
            _update(need, pair)
        except Exception as error:
            _tell("fault", f"the first fetch of {pair} failed and is tried again: {error!r}")
        _start()


def _series(rows: dict[int, float], name: str) -> pd.Series:
    times = sorted(rows)
    return pd.Series([rows[at] for at in times], index=pd.to_datetime(times, unit="ms", utc=True), name=name, dtype=float)


def _basis(coin: dict[int, float], perpetual: dict[int, float]) -> pd.Series:
    """As `basis.load` works it out, and only for hours that both have."""
    return _series({at: perpetual[at] / coin[at] - 1 for at in coin.keys() & perpetual.keys()}, "basis")


def _held(need: str, pair: str) -> pd.Series:
    with _lock:
        if need == "funding":
            return _series(_rows.get(("funding", pair), {}), "rate")
        return _basis(_rows.get(("spot", pair), {}), _rows.get(("swap", pair), {}))


def funding(pair: str) -> pd.Series:
    """The settlements OKX gave for a pair's swap: by their time (UTC), the rate paid then."""
    _ensure("funding", pair)
    return _held("funding", pair)


def basis(pair: str) -> pd.Series:
    """The basis of the closed hours OKX gave for both the coin and its swap, by the hour's opening time (UTC)."""
    _ensure("basis", pair)
    return _held("basis", pair)


def joined(stored: pd.Series, fetched: pd.Series) -> pd.Series:
    """What the files hold, with what OKX gave for the times the files lack."""
    extra = fetched[~fetched.index.isin(stored.index)]
    if extra.empty:
        return stored
    if len(stored):
        extra.index = extra.index.as_unit(stored.index.unit)
    return pd.concat([stored, extra]).sort_index().rename(stored.name if len(stored) else fetched.name)


def _lacks(need: str, pair: str, candle: int) -> bool:
    """Whether what was fetched cannot answer for this candle."""
    with _lock:
        if need == "funding":
            return not any(candle - RECENT <= at <= candle for at in _rows.get(("funding", pair), {}))
        return any(candle not in _rows.get((kind, pair), {}) for kind in KINDS["basis"])


def caught_up(need: str, pair: str, candle) -> int:
    """Called by an analyst before it decides `candle`: fetches now what that candle needs, and answers with `stamp`.

    The refresher asks every ten minutes, and a decision falls seconds after its hour closed. Without this
    the basis of the decided hour would never be there in time. It never raises, and it does not ask again
    for the same candle of the same pair within twenty seconds. The pause is kept by candle: the gate asks
    about the candle before the decided one a moment earlier, and that question must not use up the pause
    of the decided one.
    """
    try:
        _ensure(need, pair)
        at, now = _ms(candle), _ms(clock())
        with _lock:
            due = now - at <= CHASED and now - _chased.get((need, pair, at), -SOON) >= SOON
            if due:
                # Candles too old to be fetched for are forgotten, so this never grows with the hours.
                for old in [key for key in _chased if now - key[2] > CHASED]:
                    del _chased[old]
                _chased[need, pair, at] = now
        if due and _lacks(need, pair, at):
            # Only an hour's close can be seconds late; a settlement that is missing is missing.
            for attempt in range(TRIES if need == "basis" else 1):
                if attempt:
                    wait(PAUSE)
                if not _update(need, pair) or not _lacks(need, pair, at):
                    break
    except Exception as error:
        _tell("fault", f"fetching for a decision on {pair} failed: {error!r}")
    return stamp


def _stored(need: str, pair: str) -> pd.Series:
    """What the files hold, for the check before the start. A file that cannot be read counts as none."""
    try:
        if need == "funding":
            from okx_agent import funding as files
        else:
            from okx_agent import basis as files
        return files.stored(pair)
    except Exception:
        return pd.Series(dtype=float, index=pd.DatetimeIndex([], tz="UTC"))


def _missing(need: str, known: pd.Series, candle: pd.Timestamp) -> str | None:
    """Why an analyst could not decide `candle` on these rows, by its own rules. None when it could."""
    past = known[(known.index <= candle) & (known.index > candle - BACK)]
    if need == "funding":
        if len(past) < FEWEST[need]:
            return f"OKX and the files together gave {len(past)} settlements of the last 30 days, and {FEWEST[need]} are needed"
        if candle - past.index[-1] > FRESH:
            return f"the newest settlement is from {past.index[-1]:%Y-%m-%d %H:%M} UTC, more than 8 hours before the hour to decide"
        return None
    if len(past) < FEWEST[need]:
        return (
            f"OKX and the files together gave {len(past)} hours of the last 30 days that have both"
            f" a swap price and a coin price, and {FEWEST[need]} are needed"
        )
    if past.index[-1] != candle:
        return f"the hour that closed last ({candle:%Y-%m-%d %H:%M} UTC) has no closed swap candle and coin candle"
    return None


def _ready(need: str, pairs: list[str], ask, now: pd.Timestamp) -> list[str]:
    if need not in KINDS:
        return [f"there is no live feed called {need!r}"]
    if not pairs:
        return [f"no pair is traded, so there is nothing to fetch {WORDS[need]} for"]
    candle, at, reasons, answered = (now - GRACE).floor("h") - pd.Timedelta(hours=1), _ms(now), [], False
    for pair in pairs:
        stored, parts, broken = _stored(need, pair), {}, None
        stop = max(at - MONTH, _ms(stored.index[-1]) if len(stored) else 0)
        for kind in KINDS[need]:
            parts[kind], _, _, broken = _down(partial(_page, kind, pair, at, ask), stop, READY_PAGES)
            answered = answered or broken is None or bool(parts[kind])
            if broken is not None:
                break
        if broken is not None and broken.cause == "unreachable" and not answered:
            # Nothing has answered yet: the other pairs would only wait for the same silence.
            return [f"OKX cannot be reached from this network, so the live {WORDS[need]} this strategy reads would not arrive: {broken}"]
        fetched = _series(parts["funding"], "rate") if need == "funding" else _basis(parts.get("spot", {}), parts.get("swap", {}))
        missing = _missing(need, joined(stored, fetched), candle)
        if missing is None:
            return []
        reasons.append(f"{pair}: {broken or missing}")
    return reasons


def ready(need: str, pairs: list[str], *, read=None, now: datetime | None = None, wait=None) -> list[str]:
    """Why a strategy that reads this feed could not decide on ANY pair right now. Empty when one pair could be decided.

    `need` is "funding" or "basis". Asked before paper trading starts: it fetches for itself, keeps nothing,
    stops at the first pair that can be decided, and never raises.
    """
    try:
        moment = pd.Timestamp(now or clock())
        moment = moment.tz_localize("UTC") if moment.tzinfo is None else moment
        return _ready(need, list(pairs), partial(_ask, reader=read, waiter=wait), moment)
    except Exception as error:
        return [f"the live {WORDS.get(need, need)} could not be checked: {error!r}"]


def stop() -> None:
    """Ends the refresher."""
    global _thread
    with _lock:
        thread, _thread = _thread, None
        _halt.set()
    if thread is not None and thread is not threading.current_thread():
        thread.join(timeout=5)


def reset() -> None:
    """Forgets everything, as if the program had just started."""
    global live, stamp
    stop()
    with _lock:
        _rows.clear()
        _whole.clear()
        _chased.clear()
        _told.clear()
        for pairs in _asked.values():
            pairs.clear()
        live, stamp = False, 0
