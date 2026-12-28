"""Rehearses the first live run: stored candles go through the live code of the gate, one hour at a time.

Paper trading against OKX runs code that no backtest runs: prices that arrive hour by hour, the watchdog
that switches buying off when candles stop coming, the kill switch pressed in the middle, an order that is
approved and never filled, the program closed and opened again. Here the strategy is loaded as Freqtrade
loads it and told that it runs live. Each rehearsed hour does what one hour of Freqtrade's own loop does,
in its order, with the strategy's own callbacks, Freqtrade's own data provider and its own database of
trades. Only three things are stand-ins: the exchange (candles come from the stored files, and an order is
filled or given up by the script), the clock (the rehearsal's own), and the wallet (none is kept).

Nothing of the owner's is written: the journal, the kill switch, the limits and the trades are files of a
temporary folder that is removed at the end. No network, no model, no money, pretend or real: a strategy
that reads funding rates or swap prices beside the candles reads them from the stored files here, as a
backtest does, and the live feed is closed for as long as the rehearsal runs.
"""

import argparse
import shutil
import sqlite3
import sys
import tempfile
from collections import Counter
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import freqtrade.strategy.interface as engine
import pandas as pd
from freqtrade.data.dataprovider import DataProvider
from freqtrade.data.history import get_datahandler
from freqtrade.enums import CandleType, ExitType, RunMode, TradingMode
from freqtrade.persistence import LocalTrade, Order, Trade
from freqtrade.persistence.models import PairLock, WalletHistory, _CustomData, _KeyValueStoreModel, init_db
from freqtrade.resolvers import StrategyResolver

from okx_agent import adviser, gated, journal, live_feed, risk, safety
from okx_agent.analyst import WINDOW
from okx_agent.backtest import COST
from okx_agent.market_data import OKX_DATA


HOUR = timedelta(hours=1)
# Live, Freqtrade asks every few seconds. Two questions inside each hour are enough to meet what repeats:
# the first right after the candle closed, the second after the orders of the first were filled or given up.
FIRST, AGAIN = timedelta(seconds=5), timedelta(minutes=5)
# The candles the engine hands the strategy each hour: its own history and one request of OKX (300 candles).
SEEN = WINDOW + 300
OFF = "buying is switched off"  # the words of the risk layer for a purchase refused by the kill switch
PRESSED = "rehearsal: the owner pressed stop"
EVENTS = ("silence", "kill", "resume", "unfilled", "restart")
MISSING = object()


class _Exchange:
    """Stands where the exchange stands for Freqtrade's data provider: it hands out the candles that have arrived."""

    id = "okx"

    def __init__(self, frames: dict[str, pd.DataFrame]) -> None:
        self.frames, self.newest = frames, None  # newest: the opening time of the last candle that has arrived

    def klines(self, pair_interval: tuple, copy: bool = True) -> pd.DataFrame:
        frame = self.frames[pair_interval[0]]
        end = int(frame["date"].searchsorted(self.newest, side="right"))
        return frame.iloc[max(0, end - SEEN) : end].reset_index(drop=True)


def _no_network(*arguments, **how):
    """Stands where the live feed reaches OKX: a rehearsal that asked the network would not be a rehearsal."""
    raise OSError("the rehearsal does not use the network")


class _Kept:
    """Remembers what was changed outside this module's own objects, and puts all of it back."""

    def __init__(self) -> None:
        self.before: list[tuple] = []

    def set(self, owner, name: str, value) -> None:
        self.before.append((owner, name, vars(owner).get(name, MISSING)))
        setattr(owner, name, value)

    def restore(self) -> None:
        for owner, name, value in reversed(self.before):
            if value is MISSING:
                delattr(owner, name)
            else:
                setattr(owner, name, value)
        self.before.clear()


def _script(events: dict | None, hours: int) -> dict:
    """The troubles as they were asked for, or a ValueError that says what is wrong with them."""
    events = dict(events or {})
    for name, value in events.items():
        if name not in EVENTS:
            raise ValueError(f"unknown event {name!r}: use {', '.join(EVENTS)}")
        numbers = list(value) if name == "silence" and isinstance(value, (list, tuple)) else [value]
        whole = all(type(number) is int and number >= 0 for number in numbers)
        if not whole or len(numbers) != (2 if name == "silence" else 1) or numbers[0] >= hours or (name == "silence" and numbers[1] < 1):
            raise ValueError(f"event {name!r}: {value!r} is not an hour of this rehearsal (0 to {hours - 1})")
        events[name] = numbers if name == "silence" else numbers[0]
    return events


def drill(hours: int, buying: list[int] | tuple = ()) -> dict:
    """All five troubles, spread over the hours: the switch first, the silence last, because nothing is bought after it.

    The switch is pressed at an hour in which a purchase is proposed, when `buying` names one in the first
    half: a switch that nothing is put to has shown nothing.
    """
    early = [hour for hour in buying if hours // 8 <= hour < hours // 2 - 3]
    kill = early[0] if early else hours // 8
    return {
        "kill": kill,
        "resume": kill + 2,
        "unfilled": kill + 2,
        "restart": hours // 2,
        "silence": [hours * 3 // 4, 5],
    }


def buying_hours(strategy: str, hours: int, data: Path | None = None) -> list[int]:
    """The hours of a rehearsal at whose beginning an analyst of the strategy proposes a purchase. Empty when that cannot be told.

    Only the analysts are asked, as a backtest asks them: no gate, no journal, no trade. A strategy that reads
    the adviser is not asked at all, because its analyst could ask a model.
    """
    if "adviser" in gated.needs(strategy) or gated.ungated(strategy):
        return []
    analysts = [make() for make in getattr(sys.modules[strategy], strategy).analysts]
    frames, moments = _candles(data or OKX_DATA, safety.effective_config()["exchange"]["pair_whitelist"], hours)
    found = set()
    for pair, frame in frames.items():
        for hour, moment in enumerate(moments):
            end = int(frame["date"].searchsorted(pd.Timestamp(moment)))  # the candles that have closed when the hour begins
            if any(analyst.propose(pair, frame.iloc[max(0, end - WINDOW) : end]).action == "buy" for analyst in analysts):
                found.add(hour)
    return sorted(found)


def _candles(folder: Path, pairs: list[str], hours: int) -> tuple[dict[str, pd.DataFrame], list[datetime]]:
    """The stored candles of every pair that has a file, and the opening hours that are rehearsed."""
    frames = {}
    for pair in pairs:
        # As live: an hour that is missing is filled with a candle without volume, which the gate reads as a gap.
        frame = get_datahandler(folder, "feather").ohlcv_load(
            pair, "1h", candle_type=CandleType.SPOT, fill_missing=True, drop_incomplete=False, warn_no_data=False
        )
        if len(frame):
            frames[pair] = frame.reset_index(drop=True)
    if not frames:
        raise FileNotFoundError(f"No 1h candles of {', '.join(pairs)} in {folder}")
    # The last stored candle of all pairs is the hour that "runs" at the end: its opening price is the last price.
    last = min(frame["date"].iloc[-1] for frame in frames.values()).to_pydatetime()
    moments = [last - HOUR * (hours - 1 - n) for n in range(hours)]
    for pair, frame in frames.items():
        frames[pair] = frame = frame[frame["date"] <= last].reset_index(drop=True)
        if int((frame["date"] < moments[0]).sum()) < WINDOW + 1:
            raise ValueError(f"{pair}: {len(frame)} stored candles are too few to rehearse {hours} hours after {WINDOW} of history")
    return frames, moments


class _Rehearsal:
    """One rehearsal: the strategy, its trades, the script of troubles and what was seen."""

    def __init__(self, name: str, hours: int, data: Path | None, events: dict, say: Callable, folder: Path, clock: SimpleNamespace) -> None:
        self.name, self.hours, self.events, self.say, self.folder, self.clock = name, hours, events, say, folder, clock
        self.config = safety.effective_config()
        self.config |= {
            "strategy": name, "user_data_dir": safety.DEFAULT_CONFIG.parent,
            "runmode": RunMode.DRY_RUN, "candle_type_def": CandleType.SPOT,
        }  # fmt: skip
        listed = self.config["exchange"]["pair_whitelist"]
        frames, self.moments = _candles(data or OKX_DATA, listed, hours)
        self.pairs = [pair for pair in listed if pair in frames]
        self.exchange = _Exchange(frames)
        self.prices = {pair: frame.set_index("date") for pair, frame in frames.items()}
        self.instances: list = []  # every strategy instance that ran: their journals are closed at the end
        self.begun: list[datetime] = []  # when each of them started: the watchdog counts a silence from there at the earliest
        self.orders: list[dict] = []  # orders that wait for the next question: filled then, or given up
        self.asked: list[tuple] = []  # every question to the gate: (moment, pair, was the switch on, the answer)
        self.errors: list[str] = []  # callbacks that raised: Freqtrade would have gone on, the rehearsal says so
        self.cursed: tuple | None = None  # the purchase whose orders are never filled: (pair, candle)
        self.withdrawn: list[tuple] = []  # purchases the gate withdrew while they waited, because buying was switched off
        self.seen = {name: {"at": None, "acted": False, "what": "its hour never came"} for name in events}
        self.count = 0
        self.url = f"sqlite:///{(folder / 'trades.sqlite').as_posix()}"

    # --- the program: started, closed and opened again -------------------------------------------------

    def start(self) -> None:
        """What Freqtrade does when it starts: the database of trades, the strategy, its data provider, bot_start."""
        init_db(self.url)
        strategy = StrategyResolver.load_strategy(self.config)
        strategy.dp = DataProvider(self.config, self.exchange, SimpleNamespace(whitelist=list(self.pairs)))
        # bot_start reads the clock for `self.started`. The rehearsal has put its own clock where the gate
        # reads it (`gated.datetime`, see `run`), so the watchdog and `_resume` count from the rehearsed hour.
        strategy.bot_start()
        # The gate has just opened the live feed, as it does for paper trading. The rehearsal promises no
        # network, so the feed is closed again: funding rates and swap prices come from the stored files alone.
        live_feed.live = False
        self.strategy = strategy
        self.instances.append(strategy)
        self.begun.append(self.clock.now)

    def shut(self) -> None:
        for journal_ in self.strategy.journals.values():
            journal_.db.close()
        Trade.session.remove()
        Trade.session.get_bind().dispose()

    def restart(self, hour: int) -> None:
        """The program is closed in the middle of the hour, with whatever order waits, and opened again."""
        open_before = len(Trade.get_trades_proxy(is_open=True))
        results = self.results()
        self.shut()
        self.start()
        tied = self.untied() == [] and self.results() == results
        runs = self.rows("SELECT run FROM runs")
        self.note("restart", hour, tied and len(runs) == 1, f"a new instance took over {open_before} open trades and {len(self.rows('SELECT 1 FROM decisions'))} decisions of the same run")

    # --- reading the journal and the trades ---------------------------------------------------------------

    def rows(self, sql: str, *values) -> list[tuple]:
        if not journal.JOURNAL.exists():
            return []
        with closing(sqlite3.connect(journal.JOURNAL)) as db:
            return db.execute(sql, values).fetchall()

    def results(self) -> list[tuple]:
        return self.rows("SELECT id, trade_id, profit_usdt FROM decisions WHERE profit_usdt IS NOT NULL ORDER BY id")

    def untied(self) -> list[int]:
        """The trades whose first order was filled and whose number no decision carries."""
        numbers = {number for (number,) in self.rows("SELECT trade_id FROM decisions WHERE trade_id IS NOT NULL")}
        return [trade.id for trade in Trade.get_trades_proxy() if trade.nr_of_successful_entries and trade.id not in numbers]

    def note(self, name: str, hour: int, acted: bool, what: str) -> None:
        self.seen[name] = {"at": self.clock.now.isoformat(), "acted": acted, "what": what}
        self.say(hour, f"{name}: {what}")

    # --- one hour ---------------------------------------------------------------------------------------------

    def call(self, name: str, default, **arguments):
        """A callback of the strategy, as Freqtrade calls it: an error becomes the default answer. Here it is also kept."""
        try:
            return getattr(self.strategy, name)(**arguments)
        except Exception as error:
            self.errors.append(f"{name} at {self.clock.now:%F %H:%M}: {error!r}")
            return default

    def play(self) -> dict:
        self.clock.now = self.moments[0] + FIRST
        self.start()
        for hour, opened in enumerate(self.moments):
            self.clock.now = opened + FIRST
            self.before(hour)
            # The candle that closed when this hour began arrives, unless the feed is silent.
            start, length = self.events.get("silence", (self.hours, 0))
            self.quiet = start <= hour < start + length
            self.exchange.newest = pd.Timestamp(self.moments[start] - 2 * HOUR if self.quiet else opened - HOUR)
            self.loop(hour, opened + FIRST, first=True)
            if self.events.get("restart") == hour:
                self.restart(hour)
            self.loop(hour, opened + AGAIN, first=False)
            if hour % max(1, self.hours // 10) == 0 or hour == self.hours - 1:
                self.say(hour, f"hour {hour + 1}/{self.hours}")
        return self.report()

    def before(self, hour: int) -> None:
        """The troubles a person causes, at the beginning of their hour."""
        if self.events.get("kill") == hour:
            risk.stop(PRESSED)
            self.note("kill", hour, bool(risk.stopped()), "the switch was pressed")
        if self.events.get("resume") == hour:
            was = risk.stopped()
            risk.STOP.unlink(missing_ok=True)
            self.note("resume", hour, not risk.stopped(), f"the switch was removed (it said: {was or 'nothing, buying was on'})")

    def loop(self, hour: int, now: datetime, first: bool) -> None:
        """What FreqtradeBot.process does once, in its order."""
        self.clock.now = now
        was_off = bool(risk.stopped())
        self.call("bot_loop_start", None, current_time=now)
        if not was_off and risk.stopped() and "silence" in self.events and not self.seen["silence"]["at"]:
            self.note("silence", hour, self.quiet, f"the watchdog switched buying off: {risk.stopped()}")
        self.strategy.analyze(self.pairs)
        self.settle(hour, now)
        self.exits(hour, now, first)
        self.entries(hour, now)
        Trade.commit()

    def price(self, pair: str, hour: int) -> float:
        """The price now: the opening price of the hour that is running. The candle feed may be silent, the price is not."""
        return float(self.prices[pair].at[pd.Timestamp(self.moments[hour]), "open"])

    def order(self, pair: str, side: str, amount: float, rate: float, now: datetime) -> tuple[dict, Order]:
        self.count += 1
        sent = {
            "id": f"rehearsal-{self.count}", "symbol": pair, "type": "limit", "side": side, "price": rate, "amount": amount,
            "filled": 0.0, "remaining": amount, "cost": 0.0, "status": "open", "timestamp": int(now.timestamp() * 1000),
        }  # fmt: skip
        return sent, Order.parse_from_ccxt_object(sent, pair, side, amount, rate)

    def settle(self, hour: int, now: datetime) -> None:
        """Orders of an earlier question: filled at their price, or given up as Freqtrade gives up one that timed out."""
        waiting, self.orders = self.orders, []
        for sent in waiting:
            trade = Trade.session.get(Trade, sent["trade"])
            stamp = int(now.timestamp() * 1000)
            # A purchase that still waits is put to the strategy first, as Freqtrade does at every question: while
            # buying is switched off the gate withdraws it. An error counts as "let it wait", as in Freqtrade.
            withdrawn = sent["order"]["side"] == "buy" and not sent["never"] and bool(self.call(
                "check_entry_timeout", False, pair=trade.pair, trade=trade,
                order=trade.select_order_by_order_id(sent["order"]["id"]), current_time=now,
            ))  # fmt: skip
            if withdrawn:
                self.withdrawn.append((trade.pair, now))
            if sent["never"] or withdrawn:
                trade.update_order(sent["order"] | {"status": "canceled", "timestamp": stamp})
                trade.delete()  # a trade whose only order was cancelled in full is removed from the database
                continue
            answer = sent["order"] | {
                "status": "closed", "filled": sent["order"]["amount"], "remaining": 0.0, "average": sent["order"]["price"],
                "cost": sent["order"]["amount"] * sent["order"]["price"], "lastTradeTimestamp": stamp,
            }  # fmt: skip
            trade.update_order(answer)
            filled = trade.select_order_by_order_id(sent["order"]["id"])
            trade.update_trade(filled)
            self.call("order_filled", None, pair=trade.pair, trade=trade, order=filled, current_time=now)
            Trade.commit()

    def exits(self, hour: int, now: datetime, first: bool) -> None:
        for trade in Trade.get_open_trades():
            if trade.has_open_orders:
                continue
            rate, low, high = self.price(trade.pair, hour), None, None
            before = pd.Timestamp(self.moments[hour] - HOUR)
            # The hour that has just ended is looked at once, when its candle has arrived, for a trade that was open in it.
            if first and self.exchange.newest >= before and trade.date_last_filled_utc < self.moments[hour]:
                low, high = (float(self.prices[trade.pair].at[before, side]) for side in ("low", "high"))
            try:
                # Freqtrade's own decision to leave: it asks custom_exit and holds the price against the stop loss.
                found = self.strategy.should_exit(trade, rate, now, enter=False, exit_=False, low=low, high=high)
            except Exception as error:
                self.errors.append(f"should_exit at {now:%F %H:%M}: {error!r}")
                continue
            if not found:
                continue
            stopped = found[0].exit_type == ExitType.STOP_LOSS
            trade.exit_reason = found[0].exit_reason
            sent, order = self.order(trade.pair, "sell", trade.amount, trade.stop_loss if stopped else rate, now)
            trade.orders.append(order)
            Trade.commit()
            self.orders.append({"trade": trade.id, "order": sent, "never": False})

    def entries(self, hour: int, now: datetime) -> None:
        holding = Trade.get_open_trades()
        free = self.config["max_open_trades"] - len(holding)
        for pair in self.pairs:
            if free <= 0:
                return  # every seat is taken: Freqtrade drops the signals without asking the strategy
            if pair in {trade.pair for trade in holding}:
                continue
            frame, _ = self.strategy.dp.get_analyzed_dataframe(pair, self.strategy.timeframe)
            # Freqtrade's own reading of the newest candle, with its rule against a candle that is too old.
            signal, tag = self.strategy.get_entry_signal(pair, self.strategy.timeframe, frame)
            if not signal:
                continue
            rate = self.price(pair, hour)
            wanted = float(self.config["stake_amount"])
            stake = self.call(
                "custom_stake_amount", wanted, pair=pair, current_time=now, current_rate=rate, proposed_stake=wanted,
                min_stake=None, max_stake=float(self.config["dry_run_wallet"]), leverage=1.0, entry_tag=tag, side="long",
            )  # fmt: skip
            if not stake:
                continue
            amount, off = stake / rate, bool(risk.stopped())
            # An exception in confirm_trade_entry is a yes for Freqtrade, so it is one here too.
            yes = self.call(
                "confirm_trade_entry", True, pair=pair, order_type="limit", amount=amount, rate=rate,
                time_in_force="GTC", current_time=now, entry_tag=tag, side="long",
            )  # fmt: skip
            self.asked.append((now, pair, off, bool(yes)))
            if yes:
                self.buy(hour, now, pair, tag, stake, amount, rate)
                free -= 1

    def buy(self, hour: int, now: datetime, pair: str, tag: str | None, stake: float, amount: float, rate: float) -> None:
        """The trade and its order, written as Freqtrade's execute_entry writes them. The order is filled at the next question."""
        candle = now.replace(minute=0, second=0, microsecond=0) - HOUR
        if self.cursed is None and hour >= self.events.get("unfilled", self.hours):
            self.cursed = (pair, candle)
            self.note("unfilled", hour, False, f"the purchase of {pair} approved for the candle of {candle:%F %H:%M} will not be filled")
        sent, order = self.order(pair, "buy", amount, rate, now)
        order.ft_order_tag = tag
        fee = float(COST)
        trade = Trade(
            pair=pair, base_currency=pair.split("/")[0], stake_currency=self.config["stake_currency"], stake_amount=stake,
            amount=0, is_open=True, amount_requested=amount, fee_open=fee, fee_close=fee, open_rate=rate,
            open_rate_requested=rate, open_date=now, exchange=self.exchange.id, strategy=self.name, enter_tag=tag,
            timeframe=60, leverage=1.0, is_short=False, trading_mode=TradingMode.SPOT,
        )  # fmt: skip
        trade.adjust_stop_loss(trade.open_rate, self.strategy.stoploss, initial=True)
        trade.orders.append(order)
        trade.recalc_trade_from_orders()
        Trade.session.add(trade)
        Trade.commit()
        self.orders.append({"trade": trade.id, "order": sent, "never": (pair, candle) == self.cursed})

    # --- what was seen ----------------------------------------------------------------------------------------

    def judge(self, decisions: list[tuple], trades: list, incidents: list[tuple], end: datetime) -> None:
        """What each scripted trouble did, read from the journal and the trades."""
        marked = {(pair, candle): (state, number, usdt) for _, pair, candle, _, _, number, state, usdt in decisions}
        if "silence" in self.events:
            start, length = self.events["silence"]
            last_heard = self.moments[start] - HOUR  # when the last candle before the silence closed
            due = any(
                moment - max(last_heard, *(began for began in self.begun if began <= moment)) > self.strategy.limits.max_silence
                for n in range(start, min(start + length, self.hours)) for moment in (self.moments[n] + FIRST, self.moments[n] + AGAIN)
            )  # fmt: skip
            found, written = self.seen["silence"], [what for source, what in incidents if source == "watchdog"]
            if found["at"]:
                switched = datetime.fromisoformat(found["at"])
                later = [answer for moment, _, off, answer in self.asked if moment >= switched and off]
                found["acted"] = bool(due and found["acted"] and written and not any(later))
                found["what"] += f"; its incident {'was' if written else 'was NOT'} written; {len(later)} purchases were refused after it"
            elif due:
                off = "buying was already off, so the watchdog did not look" if risk.stopped() else "buying stayed on"
                self.seen["silence"] = {"at": self.moments[start].isoformat(), "acted": False, "what": f"no candle for {length} hours and the watchdog did not act: {off}"}
            else:
                self.seen["silence"] = {"at": self.moments[start].isoformat(), "acted": not written, "what": f"{length} hours without a candle are within the limit of {self.strategy.limits.max_silence}, and the watchdog stayed quiet"}
        if self.seen.get("kill", {}).get("at"):
            pressed = datetime.fromisoformat(self.seen["kill"]["at"])
            resumed = self.seen.get("resume", {}).get("at")
            until = datetime.fromisoformat(resumed) if resumed and datetime.fromisoformat(resumed) > pressed else end + HOUR
            during = [answer for moment, _, _, answer in self.asked if pressed <= moment < until]
            worded = sum(1 for row in decisions if not row[3] and OFF in row[4].split("; ") and pressed - HOUR <= datetime.fromisoformat(row[2]) < until)
            shown = not any(during) and worded > 0
            self.seen["kill"] |= {"acted": shown, "what": f"{len(during)} purchases were put to the gate while the switch was on, {sum(during)} approved, {worded} recorded as refused with '{OFF}', {len(self.withdrawn)} waiting purchases withdrawn" + ("" if worded else ": nothing was proposed in that time, so the switch was not put to the test")}
        if self.seen.get("resume", {}).get("at"):
            since = datetime.fromisoformat(self.seen["resume"]["at"])
            bought = sum(1 for moment, _, off, answer in self.asked if moment >= since and answer and not off)
            self.seen["resume"]["what"] += f"; the gate said yes {bought} times after it"
        if "unfilled" in self.events:
            if not self.cursed:
                self.seen["unfilled"] = {"at": self.moments[self.events["unfilled"]].isoformat(), "acted": False, "what": "no purchase was approved from that hour on, so no order could be left unfilled"}
            else:
                pair, candle = self.cursed
                state, number, usdt = marked.get((pair, candle.isoformat()), (None, None, None))
                waited = end.replace(minute=0, second=0, microsecond=0) - candle >= gated.UNFILLED_AFTER
                own = [trade for trade in trades if trade.pair == pair and not trade.is_open]
                self.seen["unfilled"]["acted"] = bool(waited and state == "unfilled" and number is None and usdt is None)
                self.seen["unfilled"]["what"] += (
                    f"; three hours later its decision {'is marked unfilled and has no result' if self.seen['unfilled']['acted'] else f'has state {state!r}, trade {number!r}, result {usdt!r}'}"
                    if waited else "; the rehearsal ended before three hours had passed"
                ) + f"; {len(own)} later trades of {pair} closed, each on its own decision" * bool(own)

    def report(self) -> dict:
        end = self.clock.now
        run = f"{journal.LIVE} {self.name}"
        decisions = self.rows("SELECT id, pair, candle, approved, risk_reasons, trade_id, state, profit_usdt FROM decisions WHERE run=? ORDER BY id", run)
        incidents = self.rows("SELECT source, what FROM incidents ORDER BY id")
        trades = Trade.get_trades_proxy()
        closed = [trade for trade in trades if not trade.is_open]
        self.judge(decisions, trades, incidents, end)
        by_number = {number: usdt for _, _, _, _, _, number, _, usdt in decisions if number is not None}
        tied = all(trade.id in by_number and by_number[trade.id] is not None for trade in closed)
        hour = end.replace(minute=0, second=0, microsecond=0)
        late = [
            f"{pair} {candle[:16]}" for _, pair, candle, approved, _, number, state, _ in decisions
            if approved and number is None and state != "unfilled" and hour - datetime.fromisoformat(candle) >= gated.UNFILLED_AFTER
        ]  # fmt: skip
        loose = [f"{pair} {candle[:16]}" for _, pair, candle, _, _, number, _, usdt in decisions if usdt is not None and number is None]
        ghosts = sorted({number for number in by_number if number not in {trade.id for trade in trades}})
        while_off = [f"{pair} {moment:%F %H:%M}" for moment, pair, off, answer in self.asked if off and answer]
        runs = [name for (name,) in self.rows("SELECT run FROM runs")] + [name for (name,) in self.rows("SELECT DISTINCT run FROM decisions")]
        # During a scripted silence two safeguards speak as they should: the watchdog, and the gate that buys nothing on an old candle.
        # What the script itself calls for is no failure: a silence makes the watchdog speak, and while buying is
        # off (pressed, or switched off by the watchdog) the gate says that it withdrew a purchase that still waited.
        scripted = ({"watchdog", "market data"} if "silence" in self.events else set()) | (
            {"kill switch"} if {"silence", "kill"} & set(self.events) else set()
        )
        unexpected = [f"{source}: {what}" for source, what in incidents if source not in scripted]
        untied = self.untied()
        twice = sorted(number for number, times in Counter(row[5] for row in decisions if row[5] is not None).items() if times > 1)

        def check(name: str, wrong: list, fine: str) -> dict:
            return {"name": name, "ok": not wrong, "what": "; ".join(str(one) for one in wrong[:5]) + (f" and {len(wrong) - 5} more" if len(wrong) > 5 else "") if wrong else fine}

        checks = [
            check("no purchase was approved while the switch was on", while_off, f"{sum(1 for _, _, off, _ in self.asked if off)} were put to the gate while it was on, none approved"),
            check("every approved decision has a trade number, is marked unfilled, or is younger than three hours", late, f"{sum(1 for row in decisions if row[3])} approved decisions"),
            check("no result was written onto a decision without the trade's number", loose, f"{len(self.results())} results, each with its trade's number"),
            check("every closed trade's result sits on the decision that carries its number", [] if tied else [trade.id for trade in closed if by_number.get(trade.id) is None], f"{len(closed)} closed trades"),
            check("every trade whose order was filled has a decision that carries its number", untied, f"{len(trades)} trades"),
            check("every trade number in the journal is a trade of the database", ghosts, f"{len(by_number)} numbers"),
            check("no two decisions carry the same trade number", twice, f"{len(by_number)} numbers, each on one decision"),
            check(f"the journal has one run, {run}", [] if set(runs) == {run} and len(self.rows("SELECT 1 FROM runs")) == 1 else [f"runs found: {sorted(set(runs))}"], "one run"),
            check("no callback of the strategy raised", self.errors, "none raised"),
            check("no safeguard had to report a failure", unexpected, f"{len(incidents)} incidents, all of them about the scripted troubles" if incidents else "no incident"),
        ]
        checks += [{"name": f"the scripted {name} was put to the test and had its effect", "ok": found["acted"], "what": found["what"]} for name, found in self.seen.items()]
        refusals = Counter(reason for row in decisions if not row[3] for reason in row[4].split("; "))
        return {
            "strategy": self.name, "hours": self.hours,
            "first": self.moments[0].isoformat(), "last": self.moments[-1].isoformat(),
            "proposals": len(decisions), "approved": sum(1 for row in decisions if row[3]), "refused": sum(1 for row in decisions if not row[3]),
            "refusals": dict(refusals.most_common()),
            "trades": {"opened": len(trades), "closed": len(closed), "open": len(trades) - len(closed)},
            "unfilled": sum(1 for row in decisions if row[6] == "unfilled"),
            "tied": tied,
            "incidents": [{"source": source, "what": what} for source, what in incidents],
            "events": self.seen,
            "checks": checks,
            "ok": all(one["ok"] for one in checks),
        }  # fmt: skip


def run(strategy: str, *, hours: int = 72, data: Path | None = None, events: dict | None = None, say: Callable[[int, str], None] = lambda hour, what: None) -> dict:
    """Passes the last `hours` hours of the stored candles through the live code of a gated strategy.

    `events` scripts the troubles by hour, counted from 0: `silence: [from, hours]`, `kill`, `resume`,
    `unfilled` and `restart`. The answer says what happened and holds the checks the rehearsal makes
    every time. ValueError: the strategy is not gated, the script names no hour of the rehearsal, or the
    candles are too few. FileNotFoundError: no stored candles.
    """
    if type(hours) is not int or hours < 1:
        raise ValueError(f"hours={hours!r}: a rehearsal has at least one hour")
    events = _script(events, hours)
    reasons = gated.ungated(strategy)
    if reasons:
        raise ValueError("; ".join(reasons))
    kept, folder = _Kept(), Path(tempfile.mkdtemp(prefix="okx-rehearsal-"))
    clock, rehearsal = SimpleNamespace(now=datetime.now(UTC)), None

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock.now

    try:
        # The same limits as the owner's, read from a copy: the rehearsal writes nothing where the owner's files are.
        if risk.LOCAL.exists():
            shutil.copyfile(risk.LOCAL, folder / "risk.local.json")
        kept.set(journal, "JOURNAL", folder / "decisions.sqlite")
        kept.set(journal, "EXPERIMENTS", folder / "experiments.sqlite")
        kept.set(risk, "STOP", folder / "STOP")
        kept.set(risk, "LOCAL", folder / "risk.local.json")
        # Nothing of the rehearsal may reach OKX: the feed stays closed, a question to it is an error, and its
        # refresher is never started. What the program held before the rehearsal comes back at the end.
        kept.set(live_feed, "live", False)
        kept.set(live_feed, "read", _no_network)
        kept.set(live_feed, "_start", lambda: None)
        if hasattr(adviser, "budget"):
            kept.set(adviser, "budget", 0)  # no model is asked: an analyst that would ask gets no answer
        # The two places that read the real clock: the gate when it starts, and Freqtrade when it asks whether a candle is too old.
        kept.set(gated, "datetime", Clock)
        kept.set(engine, "dt_now", lambda: clock.now)
        # init_db puts a database of its own behind these classes. Whatever was there comes back at the end.
        for model in (Trade, Order, PairLock, _KeyValueStoreModel, _CustomData, WalletHistory):
            kept.set(model, "session", None)
        kept.set(LocalTrade, "use_db", True)
        kept.set(Trade, "use_db", True)
        rehearsal = _Rehearsal(strategy, hours, data, events, say, folder, clock)
        return rehearsal.play()
    finally:
        try:
            if rehearsal:
                for instance in rehearsal.instances:
                    for journal_ in instance.journals.values():
                        journal_.db.close()
            if Trade.session is not None:
                Trade.session.remove()
                if _CustomData.session is not None:
                    _CustomData.session.remove()
                Trade.session.get_bind().dispose()
        finally:
            kept.restore()
            shutil.rmtree(folder, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--strategy", required=True, help="the gated strategy to rehearse")
    parser.add_argument("--hours", type=int, default=72, help="how many of the last stored hours are rehearsed")
    parser.add_argument("--drill", action="store_true", help="with all five troubles: kill, resume, an unfilled order, a restart, a silence")
    wanted = parser.parse_args()
    name = wanted.strategy

    def say(hour: int, what: str) -> None:
        print(f"STAGE {name} {what}" if what.startswith("hour ") else f"EVENT hour {hour}: {what}", flush=True)

    try:
        events = drill(wanted.hours, buying_hours(name, wanted.hours)) if wanted.drill else None
        found = run(name, hours=wanted.hours, events=events, say=say)
    except (FileNotFoundError, ValueError) as error:
        print(f"STOPPED: {error}", flush=True)
        print(f"REHEARSAL FAILED: {error}", flush=True)
        return 1
    trades = found["trades"]
    print(
        f"{found['first'][:16]} to {found['last'][:16]} UTC: {found['proposals']} proposals, {found['approved']} approved,"
        f" {found['refused']} refused; {trades['opened']} trades, {trades['closed']} closed, {trades['open']} open; {found['unfilled']} unfilled"
    )
    for reason, count in found["refusals"].items():
        print(f"  refused {count} times: {reason}")
    for one in found["incidents"]:
        print(f"  incident ({one['source']}): {one['what']}")
    for one in found["checks"]:
        print(f"{'OK    ' if one['ok'] else 'WRONG '} {one['name']}: {one['what']}", flush=True)
    failed = [one["name"] for one in found["checks"] if not one["ok"]]
    if failed:
        print(f"FAILED {name}: {len(failed)} of {len(found['checks'])} checks do not hold", flush=True)
        print(f"REHEARSAL FAILED: {'; '.join(failed)}", flush=True)
        return 1
    print(f"DONE {name}: {wanted.hours} hours rehearsed, {len(found['checks'])} checks hold", flush=True)
    print("REHEARSAL OK", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
