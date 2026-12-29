"""The one way a strategy may trade: its analysts propose, the risk gate decides, the journal records.

A strategy built on this names its analysts and nothing else. It cannot change the gate, the size
of a trade, the stop loss or the journal, and `python -m okx_agent.gated <Strategy>` checks that.
"""

import ast
import importlib
import logging
import os
import re
import sys
import threading
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

from freqtrade.enums import RunMode
from freqtrade.enums.runmode import TRADE_MODES
from freqtrade.persistence import Trade
from freqtrade.strategy import IStrategy
from pandas import DataFrame, Series

from okx_agent import journal, live_feed, regime, safety
from okx_agent.analyst import WINDOW, Proposal
from okx_agent.risk import ClosedTrade, Verdict, account, load_limits, review, room, silent, stop, stopped, written


logger = logging.getLogger(__name__)
STRATEGIES = safety.DEFAULT_CONFIG.parent / "strategies"
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]*")  # a strategy is named like its file: no dot, no path
# What a strategy may read beside the candles. Each is a module of this package, and each can be missing where
# paper trading runs: `needs` says which ones a strategy reads, so that it is not started without them.
FEEDS = ("funding", "basis", "adviser")
# An order of a purchase is given up after minutes. A purchase approved for a candle that has no trade three
# hours later never became one.
UNFILLED_AFTER = timedelta(hours=3)
INCIDENT_TRIES = 3  # how often one incident is tried on a busy journal before it is left to the log
LOADING = threading.Lock()  # the dashboard asks from several threads, and loading changes what Python remembers
# What Python itself writes into every class. Anything else a strategy defines beside its analysts is a
# change to the gate, also a method with two underscores: an __init__ of its own could loosen the limits.
PYTHONS_OWN = {
    "__module__", "__qualname__", "__doc__", "__firstlineno__", "__static_attributes__", "__annotations__",
    "__annotate__", "__annotate_func__", "__annotations_cache__", "__abstractmethods__", "__parameters__",
    "__orig_bases__", "__dict__", "__weakref__",
}  # fmt: skip


class GatedStrategy(IStrategy):
    """Connects analysts to Freqtrade through the risk gate. Experimental, not proven profitable."""

    INTERFACE_VERSION = 3
    analysts: tuple[type, ...] = ()  # the first one that proposes a purchase gets the trade, and closes it
    # False: the first purchase the engine asks about takes the seat, and the first analyst of the team the trade.
    # True: where more purchases could be made than seats are free, the better ones go first (see _ahead), and of
    # two analysts that want the same coin the surer one gets the trade. It can only make a purchase step aside:
    # nothing the risk layer refuses is bought because of it.
    compares = False
    timeframe = "1h"
    can_short = False
    process_only_new_candles = True
    position_adjustment_enable = False
    startup_candle_count = WINDOW
    minimal_roi = {}

    def __init__(self, config: dict) -> None:
        # Read afresh for every strategy that is loaded, so a looser local file stops it right here.
        try:
            self.limits = load_limits()
        except ValueError as refused:
            journal.incident("risk.local.json", str(refused))
            raise
        super().__init__(config)

    @property
    def stoploss(self) -> float:
        # A plain attribute would be silently replaced by a "stoploss" in the configuration.
        return -self.limits.stop_loss

    @stoploss.setter
    def stoploss(self, value: float) -> None:
        # Freqtrade writes the value back while loading; anything else is a change to refuse.
        if value != -self.limits.stop_loss:
            journal.incident("stop loss", f"something tried to set it to {value}")
            raise ValueError("The stop loss is set in okx_agent/risk.py only")

    def _unsafe(self, mode) -> list[str]:
        """Why this run may not trade at all. Empty for a backtest, and for paper trading on a safe configuration.

        The checks before the start are outside the strategy (scripts/start.ps1, paper.py), and somebody who
        runs Freqtrade by hand goes past them. So the gate asks for itself: real money is never traded here,
        and what the safety check refuses is refused here too, on the configuration Freqtrade really uses.
        """
        if mode not in TRADE_MODES:
            return []
        if mode != RunMode.DRY_RUN or self.config.get("dry_run") is not True:
            return ["this is not a dry run, and real money is never traded here"]
        return safety.violations(self.config)

    def _incident(self, source: str, what: str, key: tuple) -> None:
        """Writes an incident once for `key`: the engine asks every few seconds, and one failure would fill the journal."""
        said = self.__dict__.setdefault("said", {})
        if said.get(key, 0) >= INCIDENT_TRIES:
            return
        try:
            journal.incident(source, what, self.patience)
            said[key] = INCIDENT_TRIES  # written: it is not said again
        except Exception:
            # The journal was busy. It is tried again at the next questions, but not for ever: each try waits.
            said[key] = said.get(key, 0) + 1
            logger.exception("An incident could not be recorded: %s", what)

    patience = journal.PATIENCE  # how long a write to the journal waits for another writer: shorter in paper trading

    def bot_start(self, **kwargs) -> None:
        mode = self.dp.runmode if self.dp else RunMode.OTHER
        refused = self._unsafe(mode)
        if refused:
            # Nothing of the strategy is set up, so every callback that follows fails, and a failure is a refusal.
            self._incident("safety", f"{type(self).__name__} was not started: {'; '.join(refused)}", ("safety",))
            raise ValueError(f"{type(self).__name__} may not trade: {'; '.join(refused)}")
        self.team = [make() for make in self.analysts]
        self.proposals = {analyst.name: {} for analyst in self.team}
        self.complete, self.market = {}, {}
        # For the look back at purchases the engine never asked about: the hour that is running,
        # the pairs held when it began, and what the gate was asked in it.
        self.hour, self.held, self.asked = None, set(), set()
        self.live, self.started = mode == RunMode.DRY_RUN, datetime.now(UTC)
        self.patience = journal.LIVE_PATIENCE if self.live else journal.PATIENCE
        # Only a live run may hear what OKX says now about funding and swap prices. A backtest reads the files alone.
        live_feed.live = self.live
        # Every strategy has a paper-trading run of its own, so two of them never share decisions.
        name = type(self).__name__
        run = f"{journal.LIVE} {name}" if self.live else f"{journal.label or mode.value} {self.started:%F %T.%f}"
        self.journals = {
            analyst.name: journal.Journal(run, analyst.name, strategy=name, patience=self.patience) for analyst in self.team
        }
        self.journal = self.journals[self.team[0].name]
        # Purchases the gate approved whose order has not been filled yet: (pair, candle) -> the analyst.
        self.pending: dict[tuple, str] = {}
        # Candles that had not arrived when the engine asked about them, and the hour the journal was last swept in.
        self.late: set[tuple] = set()
        self.swept = None
        # Purchases that stepped aside for better ones (only where the strategy compares): (pair, candle) -> those pairs.
        self.aside: dict[tuple, set[str]] = {}
        # What decided in this run, for whoever reads its decisions later: the code and the limits.
        # A mark that cannot be worked out is left empty: it describes the run and decides nothing.
        self.marks, self.ranked = {"code": _code(name)}, set()
        try:
            self.marks["limits"] = written(self.limits)
        except Exception:
            logger.exception("The limits of %s could not be written beside its run", name)
        if self.live:
            self.journal.period(self.started)
            self.journal.mark(self.started, **self.marks)
            self._resume()

    def _resume(self) -> None:
        """After a restart: trades still open are tied to their decisions, and what never became a trade is marked."""
        try:
            for trade in Trade.get_trades_proxy(is_open=True):
                if not trade.nr_of_successful_entries:
                    continue  # its order is not filled yet: order_filled ties it, or it is given up and removed
                candle = trade.open_date_utc.replace(minute=0, second=0, microsecond=0) - timedelta(hours=1)
                self.journals.get(trade.enter_tag, self.journal).opened(trade.pair, candle, trade.id)
            hour = self.started.replace(minute=0, second=0, microsecond=0)
            self.journal.unfilled(before=hour - UNFILLED_AFTER)
        except Exception:
            logger.exception("The decisions of the run before could not be tied to its trades")

    def _unfilled(self, current_time: datetime) -> None:
        """Marks the approved purchases whose order was given up: none of them ever receives a result."""
        hour = current_time.replace(minute=0, second=0, microsecond=0)
        for (pair, candle), analyst in list(self.pending.items()):
            if candle <= hour - UNFILLED_AFTER:
                del self.pending[pair, candle]
                self.journals.get(analyst, self.journal).unfilled(pair, candle)
        # By the journal too, not only by what this instance remembers: a purchase approved shortly before a
        # restart is in no memory. Live only: a backtest never restarts, and this would cost it a question an hour.
        if self.live and hour != self.swept:
            self.swept = hour
            self.journal.unfilled(before=hour - UNFILLED_AFTER)

    def bot_loop_start(self, current_time: datetime, **kwargs) -> None:
        try:
            self._left_out(current_time)
        except Exception:
            logger.exception("Purchases that were never put to the gate could not be recorded")
        try:
            self._unfilled(current_time)
        except Exception:
            logger.exception("Purchases whose order was never filled could not be marked")
        # Live only: a market that has gone quiet switches buying off until a person resumes it.
        if not self.live or stopped():
            return
        newest = [self._newest(pair) for pair in self.dp.current_whitelist()]
        if silent(newest, self.started, current_time, self.limits):
            reason = f"no new OKX candle for {self.limits.max_silence}"
            stop(reason)
            journal.incident("watchdog", reason, self.patience)

    def _newest(self, pair: str) -> datetime | None:
        """Opening time of the newest candle that has arrived for a pair. None when none has.

        Both the candles analysed in the loop before and the ones the engine fetched a moment ago are read.
        After the computer slept for hours the analysed ones are old while fresh ones are already here, and
        judging by them alone switched buying off with "no new candle" although the candles had come.
        """
        found = []
        for read in (lambda: self.dp.get_analyzed_dataframe(pair, self.timeframe)[0], lambda: self.dp.ohlcv(pair, self.timeframe)):
            try:
                frame = read()
            except Exception:
                continue  # a source that cannot be read has brought no candle
            if frame is not None and len(frame):
                found.append(frame["date"].iloc[-1].to_pydatetime())
        return max(found, default=None)

    def _failed(self, analyst, pair: str, candles: DataFrame, error: Exception) -> Proposal:
        """What stands in for the proposal of an analyst that raised, in paper trading: nothing is proposed.

        It is written down once for the analyst, the pair and the kind of error. The other analysts and the
        other pairs go on, the gate keeps its facts, and a trade this analyst opened is closed by the stop
        loss alone until the analyst works again.
        """
        self._incident(
            "analyst",
            f"{analyst.name} failed on {pair}: {error!r}. It proposes nothing for this pair until it works again,"
            " so only the stop loss closes a trade it opened",
            ("analyst", analyst.name, pair, type(error).__name__),
        )
        return Proposal(pair, candles["date"].iloc[-1].to_pydatetime(), "hold", 0.0, f"the analyst failed: {error!r}"[:200])

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        pair = metadata["pair"]
        if not self.live and len(dataframe) > WINDOW:
            self.journal.period(dataframe["date"].iloc[WINDOW], dataframe["date"].iloc[-1])
            self.journal.mark(self.started, **self.marks)
        # A window with a missing hour spans more time than its number of candles. Freqtrade may
        # have filled the hole with invented candles, and those are the ones with no volume.
        span = dataframe["date"] - dataframe["date"].shift(WINDOW - 1)
        traded = dataframe["volume"].rolling(WINDOW).min() > 0
        gapless = ((span == timedelta(hours=WINDOW - 1)) & traded).tolist()
        for analyst in self.team:
            actions, sure, said = [], [], []
            for end in range(1, len(dataframe) + 1):
                # The analyst is handed only the past, so it cannot look ahead.
                seen = dataframe.iloc[max(0, end - WINDOW) : end]
                try:
                    proposal = analyst.propose(pair, seen)
                except Exception as error:
                    if not self.live:
                        raise  # a backtest of a broken analyst measures nothing: it stops and says so
                    proposal = self._failed(analyst, pair, seen, error)
                self.proposals[analyst.name][pair, proposal.candle] = proposal
                self.complete[pair, proposal.candle] = gapless[end - 1]
                actions.append(proposal.action)
                sure.append(_sure(proposal))
                said.append(repr(sorted(proposal.evidence.items(), key=repr)))
            dataframe[f"proposal {analyst.name}"] = Series(actions, index=dataframe.index)
            # The gate reads the confidence, and some exits read the evidence. They stand beside the candles so
            # that the look-ahead check compares them as well.
            dataframe[f"confidence {analyst.name}"] = Series(sure, index=dataframe.index, dtype=float)
            dataframe[f"evidence {analyst.name}"] = Series(said, index=dataframe.index)
        # What the gate needs to know about the market. It is worked out here, not by an analyst.
        dataframe["condition"], dataframe["reach"] = regime.label(dataframe), regime.reach(dataframe)
        market = dataframe.set_index("date")[["condition", "reach"]]
        # How closely each other pair moved with this one over the last week. Kept beside the
        # candles, not among them: Freqtrade's look-ahead check loads one pair at a time.
        moves = dataframe.set_index("date")["close"].pct_change()
        for other in self.dp.current_whitelist() if self.dp else []:
            if other != pair:
                theirs = self.dp.get_pair_dataframe(other, self.timeframe).set_index("date")["close"].pct_change()
                market[f"tie {other}"] = moves.rolling(regime.WEEK).corr(theirs.reindex(moves.index))
        self.market[pair] = market
        return dataframe

    def _left_out(self, current_time: datetime) -> None:
        """Records the purchases of the hour that has ended which the engine never put to the gate.

        While every seat is taken, Freqtrade drops a signal to buy without asking the strategy, so
        the journal would be silent about it. Here the risk layer is asked about each such proposal
        as things stand when the hour is over, and its refusal is recorded. Nothing is decided: no
        trade is opened by this, and none is kept from opening.
        """
        hour = current_time.replace(minute=0, second=0, microsecond=0)
        if self.hour is not None and hour <= self.hour:
            return
        holding = Trade.get_trades_proxy(is_open=True)
        ended, held, asked = self.hour, self.held, self.asked
        self.hour, self.held, self.asked = hour, {trade.pair for trade in holding}, set()
        if ended is None:
            return
        candle = ended - timedelta(hours=1)
        for pair in self.market:
            # A pair that was held is not bought again, and what the gate was asked is on record.
            if pair in held or (pair, candle) in asked:
                continue
            found = self._chosen(pair, candle)  # the analyst that would have got the trade
            if not found:
                continue
            analyst, proposal = found
            where = f"{pair}: the proposal of {candle:%F %H:%M} to buy was never put to the gate"
            try:
                stake = self._stake(pair, candle, holding, self.limits.max_stake)
                verdict, facts = self._judged(proposal, stake, ended, holding)
            except Exception as error:
                logger.exception("%s, and the risk layer could not be asked about it", where)
                journal.incident("journal", f"{where}, and the risk layer could not be asked about it: {error!r}", self.patience)
                continue
            if verdict.approved and len(held) >= self.limits.max_open_trades:
                # Every seat was taken when the hour began, and one came free in it only after the engine
                # had dropped the signal. As things stand now nothing is in the way, but then the seats were.
                verdict = Verdict(False, ("too many open trades",))
                facts["seats_were_taken"] = True  # so that the rules, asked again from these facts, answer the same
            if verdict.approved and (pair, candle) in self.aside:
                # It stepped aside for purchases worth more, and they were not made: the engine never asked
                # about them, or they were refused after all. A seat stayed empty for the hour, and it is said.
                rivals = ", ".join(sorted(self.aside[pair, candle]))
                journal.incident("journal", f"{pair}: the purchase of {candle:%F %H:%M} stepped aside for {rivals}, and when the hour was over a seat was still free", self.patience)
            elif verdict.approved:
                # No limit stood in the way. A purchase that did not happen is never written as approved.
                journal.incident("journal", f"{where}, and no limit explains why", self.patience)
            else:
                self.journals[analyst.name].record(proposal, verdict, facts, ended)
                self._outranked(analyst.name, pair, candle)

    def _facts(self, pair: str, candle: datetime, holding: list) -> tuple[float, str, float]:
        """The usual day's range, the state of the market, and USDT held in pairs that move with this one."""
        now = self.market[pair].loc[candle]
        # A tie that is not known counts as a tie.
        linked = sum(t.stake_amount for t in holding if not now.get(f"tie {t.pair}", float("nan")) < self.limits.linked)
        return float(now["reach"]), str(now["condition"]), float(linked)

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["enter_tag"] = ""
        best = Series(-1.0, index=dataframe.index)  # the confidence of the analyst named so far
        for analyst in self.team:
            buys = dataframe[f"proposal {analyst.name}"] == "buy"
            wanted = buys & (dataframe["enter_tag"] == "")
            if self.compares:
                sure = dataframe[f"confidence {analyst.name}"].fillna(-1.0)
                wanted |= buys & (sure > best)  # surer than the one before it: as sure is not enough
                best = best.mask(wanted, sure)
            dataframe.loc[wanted, ["enter_long", "enter_tag"]] = (1, analyst.name)
        return dataframe

    def _chosen(self, pair: str, candle: datetime):
        """The analyst whose purchase of this candle is the one put to the gate, with its proposal. None: nobody buys.

        The first of the team that proposes it. A strategy that compares takes the surest, and of two as sure the first.
        """
        found = [(a, p) for a in self.team if (p := self.proposals[a.name].get((pair, candle))) and p.action == "buy"]
        if not found:
            return None
        return max(found, key=lambda one: _sure(one[1])) if self.compares else found[0]

    def _worth(self, proposal, holding: list) -> tuple[float, float]:
        """What one purchase is compared to another by: how sure its analyst is, then how much the risk layer would let it take.

        The second number is the risk layer's own (risk.room): more in a calm market, less in a wild one, and less
        beside open trades of pairs that move with it. Fixed before anything was measured, and nothing was tried against it.
        """
        return _sure(proposal), float(room(self.limits, *self._facts(proposal.pair, proposal.candle, holding)))

    def _ahead(self, proposal, now: datetime, holding: list) -> list[str]:
        """The pairs whose purchase goes before this one, where there are not seats enough for all of them. Else none.

        Counted are the purchases of the same candle that are worth more, that the risk layer would approve as
        things stand, and that have not been asked about yet in this hour. With as many of them as free seats,
        or more, this purchase steps aside. It does so once for each of them: the engine may never ask about a
        purchase (a pair it has locked, a signal it dropped), and asked again in the same hour this one no
        longer waits for it.
        """
        held, mine, ahead = {trade.pair for trade in holding}, self._worth(proposal, holding), []
        waited = self.aside.get((proposal.pair, proposal.candle), ())
        for pair in self.market:
            if pair == proposal.pair or pair in held or pair in waited or (pair, proposal.candle) in self.asked:
                continue
            found = self._chosen(pair, proposal.candle)
            if not found:
                continue
            try:
                theirs = self._worth(found[1], holding)
            except KeyError:
                continue  # its candle has not arrived: it cannot be bought, so it stands before nobody
            if theirs > mine:
                stake = self._stake(pair, proposal.candle, holding, self.limits.max_stake)
                if self._judged(found[1], stake, now, holding)[0].approved:
                    ahead.append(pair)
        return ahead if len(ahead) >= self.limits.max_open_trades - len(holding) else []

    def _steps_aside(self, tag: str, proposal, ahead: list[str]) -> None:
        """Writes down that a purchase the risk layer would have approved waited for better ones. Once for a candle."""
        key = ("stepped aside", proposal.pair, proposal.candle)
        self.aside.setdefault(key[1:], set()).update(ahead)
        if key in self.ranked:
            return
        try:
            self.journals[tag].outranked(
                proposal, ", ".join(ahead),
                "there were not seats enough: these pairs' purchases of the same hour were worth more (surer, or as sure and given more room by the risk layer)",
            )  # fmt: skip
            self.ranked.add(key)
        except Exception as error:
            logger.exception("The purchase of %s that stepped aside could not be written down", proposal.pair)
            self._incident("journal", f"{proposal.pair}: the purchase of {proposal.candle} that stepped aside could not be written down: {error!r}", ("candidates", *key))

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        return dataframe  # leaving is decided in custom_exit, by the analyst that opened the trade

    def custom_exit(self, pair, trade, current_time, current_rate, current_profit, **kwargs) -> str | None:
        hour = current_time.replace(minute=0, second=0, microsecond=0)
        proposal = self.proposals.get(trade.enter_tag, {}).get((pair, hour - timedelta(hours=1)))
        if not proposal:
            return None
        if proposal.action == "sell":
            return "exit_signal"
        # An analyst may also give up on a trade it opened. It is told how long the trade has been
        # held and at what price it was entered, and nothing else of the account. It can only leave.
        opener = next((analyst for analyst in self.team if analyst.name == trade.enter_tag), None)
        gives_up = getattr(opener, "gives_up", None)
        return "gave_up" if gives_up and gives_up(proposal, current_time - trade.open_date_utc, trade.open_rate) else None

    def _stake(self, pair: str, candle: datetime, holding: list, proposed: float) -> float:
        """Never less than the smallest stake: a trade with no room is then refused, and recorded, by the gate."""
        try:
            allowed = room(self.limits, *self._facts(pair, candle, holding))
        except KeyError:
            allowed = 0.0  # the candle has not arrived: the gate refuses the purchase and says so, once
        except Exception:
            logger.exception("No size could be worked out for %s", pair)
            allowed = 0.0
        return min(proposed, self.limits.max_stake, max(allowed, self.limits.min_stake))

    def custom_stake_amount(self, pair, current_time, current_rate, proposed_stake, **kwargs) -> float:
        hour = current_time.replace(minute=0, second=0, microsecond=0)
        return self._stake(pair, hour - timedelta(hours=1), Trade.get_trades_proxy(is_open=True), proposed_stake)

    def _verdict(self, proposal, stake: float, now: datetime, holding: list):
        """What the risk layer says to a proposal, given the trades that are open and those that have closed."""
        return self._judged(proposal, stake, now, holding)[0]

    def _judged(self, proposal, stake: float, now: datetime, holding: list) -> tuple[Verdict, dict]:
        """The risk layer's answer, and the facts it was asked with, as they are written beside the decision."""
        closed = [
            ClosedTrade(t.pair, t.close_date_utc, t.close_profit_abs)
            for t in Trade.get_trades_proxy(is_open=False)
        ]
        reach, condition, linked = self._facts(proposal.pair, proposal.candle, holding)
        open_pairs = [t.pair for t in holding]
        asked = {
            "exposure": float(sum(t.stake_amount for t in holding)),
            "complete": bool(self.complete[proposal.pair, proposal.candle]),
            "halted": bool(self.live and stopped()),
            "reach": reach, "condition": condition, "linked_exposure": linked,
        }  # fmt: skip
        verdict = review(proposal, stake, now, open_pairs, closed, **asked, limits=self.limits)
        # The same three numbers the review worked out of the closed trades, so the rules can be asked again
        # from the record alone. They are written, never decided on: the answer above is the one that counts.
        day_loss, drawdown, recent_loss = account(proposal.pair, now, closed, self.limits)
        facts = asked | {
            "stake": float(stake), "now": now.isoformat(), "open_pairs": open_pairs,
            "day_loss": float(day_loss), "drawdown": float(drawdown), "recent_loss": bool(recent_loss),
        }  # fmt: skip
        return verdict, facts

    def _outranked(self, chosen: str, pair: str, candle: datetime) -> None:
        """Writes down every other analyst's proposal to buy this candle: only the first in the team was put to the gate.

        Once for a candle, and never in the way of the decision: a line that cannot be written is an incident,
        and it is tried again at the next question.
        """
        if (pair, candle) in self.ranked:
            return
        try:
            for analyst in self.team:
                proposal = self.proposals[analyst.name].get((pair, candle))
                if analyst.name != chosen and proposal and proposal.action == "buy":
                    why = "another analyst was surer, or as sure and earlier in the team" if self.compares else "another analyst stands earlier in the team"
                    self.journals[analyst.name].outranked(proposal, chosen, f"{why}, and its proposal was the one put to the gate")
            self.ranked.add((pair, candle))
        except Exception as error:
            logger.exception("The other proposals for %s could not be written down", pair)
            self._incident("journal", f"{pair}: the other analysts' proposals of {candle} could not be written down: {error!r}", ("candidates", pair, candle))

    def _heard(self, tag: str, proposal):
        """The proposal once its analyst has asked for a second opinion, where it has one to ask.

        It is asked only about a purchase nothing else stands against, so the gate decides again after it.
        It can lower the confidence and give words and numbers for the journal. Nothing else it says counts.
        """
        ask = next((getattr(analyst, "second_opinion", None) for analyst in self.team if analyst.name == tag), None)
        if ask is None:
            return proposal
        heard = ask(proposal)
        # Written so that a NaN is kept, and then refused by the gate.
        surer = heard.confidence > proposal.confidence
        return replace(
            proposal, confidence=proposal.confidence if surer else heard.confidence,
            reason=heard.reason, evidence=heard.evidence,
        )  # fmt: skip

    def _advice(self, tag: str, pair: str, candle: datetime) -> dict | None:
        """Which answer the analyst's adviser gave for this purchase, as the analyst names it. None: it has no adviser.

        Written beside the decision and never decided on. If it cannot be read, that is what is written.
        """
        given = next((getattr(analyst, "advice_given", None) for analyst in self.team if analyst.name == tag), None)
        if given is None:
            return None
        try:
            found = given(pair, candle)
            return dict(found) if found is not None else {"heard": None, "why": "the analyst kept no link for this purchase"}
        except Exception as error:
            logger.exception("The adviser's answer for %s could not be linked to the decision", pair)
            return {"heard": None, "why": f"the link could not be read: {error!r}"}

    def confirm_trade_entry(self, pair, order_type, amount, rate, time_in_force, current_time,
                            entry_tag, side, **kwargs) -> bool:  # fmt: skip
        # Freqtrade treats an exception here as "yes", so every failure must become "no".
        try:
            hour = current_time.replace(minute=0, second=0, microsecond=0)
            candle = hour - timedelta(hours=1)
            self.asked.add((pair, candle))
            proposal = self.proposals[entry_tag].get((pair, candle))
            if proposal is None:
                # The newest candle has not arrived, and the engine still reads the signal of the one before it.
                # Nothing is bought on an old candle. It is said once, not at every question of the hour.
                if (pair, candle) not in self.late:
                    self.late.add((pair, candle))
                    journal.incident("market data", f"{pair}: the candle of {candle:%F %H:%M} has not arrived, so nothing is bought on the one before it", self.patience)
                return False
            verdict, facts = self._judged(proposal, amount * rate, current_time, Trade.get_trades_proxy(is_open=True))
            if verdict.approved and self.compares:
                ahead = self._ahead(proposal, current_time, Trade.get_trades_proxy(is_open=True))
                if ahead:
                    # Not a refusal of the risk layer, so no decision is written here. If the seats are taken
                    # when the hour is over, the risk layer's refusal is written then, as for any purchase the
                    # engine never asked about (_left_out).
                    self.asked.discard((pair, candle))
                    self._steps_aside(entry_tag, proposal, ahead)
                    return False
            if verdict.approved:
                proposal = self._heard(entry_tag, proposal)
                verdict, facts = self._judged(proposal, amount * rate, current_time, Trade.get_trades_proxy(is_open=True))
                advice = self._advice(entry_tag, pair, candle)
                if advice is not None:
                    facts["advice"] = advice  # which answer of its adviser the decision hung on
            self.journals[entry_tag].record(proposal, verdict, facts, current_time)
            self._outranked(entry_tag, pair, candle)
            if side == "long" and verdict.approved:
                self.pending[pair, proposal.candle] = entry_tag
            return side == "long" and verdict.approved
        except Exception as error:
            logger.exception("Risk gate failed for %s, entry refused", pair)
            # Said once for the pair, the hour and the kind of failure: the engine asks again every few seconds.
            # Nothing here may raise: Freqtrade reads an exception as a yes.
            self._incident("risk gate", f"{pair}: {error!r}", ("risk gate", pair, str(current_time)[:13], type(error).__name__))
            return False

    def check_entry_timeout(self, pair, trade, order, current_time, **kwargs) -> bool:
        """While buying is switched off, a purchase whose order still waits is withdrawn.

        The switch is read when a purchase is proposed. An order placed a moment before it was pressed would
        otherwise wait for its ten minutes and could still be filled. Yes means: cancel it. Paper trading only.
        """
        try:
            off = bool(self.live and stopped())
        except Exception:
            logger.exception("The kill switch could not be read for %s, so its waiting purchase is withdrawn", pair)
            off = True  # a switch that cannot be read counts as pressed, as it does for a new purchase
        if off:
            self._incident(
                "kill switch", f"{pair}: buying is switched off, so the purchase that was still waiting is withdrawn",
                ("kill switch", pair, getattr(order, "order_id", None)),
            )  # fmt: skip
        return off

    def order_filled(self, pair, trade, order, current_time, **kwargs) -> None:
        own, number = self.journals.get(trade.enter_tag, self.journal), getattr(trade, "id", None)
        if order.ft_order_side != trade.exit_side:
            # The purchase became a trade: its decision carries the trade's number from here on, and the
            # result is written by that number, never onto whatever was approved last for the pair.
            candle = trade.open_date_utc.replace(minute=0, second=0, microsecond=0) - timedelta(hours=1)
            self.pending.pop((pair, candle), None)
            if number is not None:
                own.opened(pair, candle, number)
            return
        result = trade.calculate_profit(order.safe_price)
        reason = trade.exit_reason or order.ft_order_side
        if not own.close(pair, reason, result.profit_ratio, result.profit_abs, current_time, number):
            journal.incident("journal", f"{pair}: the result of trade {number} found no decision to be written to", self.patience)
        # Leaving has a line of its own, with what the analyst said when it was the one to leave.
        try:
            hour = current_time.replace(minute=0, second=0, microsecond=0)
            proposal = self.proposals.get(trade.enter_tag, {}).get((pair, hour - timedelta(hours=1)))
            by_analyst = proposal is not None and reason in ("exit_signal", "gave_up")
            own.left(
                pair, reason, result.profit_ratio, result.profit_abs, current_time, number,
                said=proposal.reason if by_analyst else "", evidence=proposal.evidence if by_analyst else None,
                rate=float(order.safe_price), hours=(current_time - trade.open_date_utc).total_seconds() / 3600,
            )  # fmt: skip
        except Exception as error:
            logger.exception("Leaving trade %s of %s could not be written down", number, pair)
            self._incident("journal", f"{pair}: leaving trade {number} could not be written down: {error!r}", ("exit", pair, number))


def _sure(proposal) -> float:
    """The confidence as a number that can be compared. One that is not a number is the least sure of all."""
    try:
        value = float(proposal.confidence)
    except (TypeError, ValueError):
        return -1.0
    return value if value == value else -1.0


def _code(strategy: str) -> str | None:
    """The fingerprint of the code, the limits and the configuration that decide, as the experiments keep it."""
    try:
        from okx_agent import evaluate  # here and not above: evaluate builds on this module

        return evaluate.version(STRATEGIES / f"{strategy}.py")
    except Exception:
        logger.exception("The code of %s could not be fingerprinted", strategy)
        return None


def _names(node: ast.AST, name: str) -> bool:
    """Whether this statement gives something the name: a class of that name, or another class assigned to it."""
    if isinstance(node, ast.ClassDef):
        return node.name == name
    targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
    return any(isinstance(target, ast.Name) and target.id == name for target in targets)


def _twins(name: str, file: Path) -> list[str]:
    """Other strategy files that define a class of this name themselves.

    Freqtrade does not load `<name>.py`: it goes through the folder in the order of the file names and takes
    the first file that defines a strategy class called `name`. A second file with such a class, earlier in
    that order, would be the one that trades, and it is not the file that was judged here.
    """
    found = []
    for other in sorted(STRATEGIES.glob("*.py")):
        if other.resolve() == file.resolve():
            continue
        try:
            # The bytes, as Python itself reads a file: a byte order mark or a coding line must not hide a class.
            tree = ast.parse(other.read_bytes())
        except (OSError, ValueError, SyntaxError):
            continue  # a file Python cannot read defines nothing Freqtrade could load
        if any(_names(node, name) for node in ast.walk(tree)):
            found.append(other.name)
    return found


def ungated(name: str) -> list[str]:
    """Why a strategy may not trade, even with pretend money. Empty when it only names its analysts."""
    file = STRATEGIES / f"{name}.py"
    if not NAME.fullmatch(name) or not file.is_file():
        return [f"{name} cannot be loaded: {STRATEGIES.name} holds no strategy file of that name"]
    twins = _twins(name, file)
    if twins:
        return [
            f"{name} is also defined in {', '.join(twins)}: Freqtrade could load that class instead of the one in"
            f" {file.name}, and it is not the one judged here"
        ]
    with LOADING:
        # What is judged is the file as it stands now, because that is what Freqtrade loads in a process of
        # its own. Python would hand back what an earlier check loaded: a program that stays open (the
        # dashboard) once went on calling a strategy gated after its file had been changed.
        folder = os.path.normcase(STRATEGIES.resolve())
        for key, module in list(sys.modules.items()):
            origin = getattr(module, "__file__", None)
            if origin and os.path.normcase(os.path.dirname(os.path.abspath(origin))) == folder:
                del sys.modules[key]
        if name in sys.modules:
            return [f"{name} cannot be loaded: Python has another module of that name, so the file would not be the one judged"]
        importlib.invalidate_caches()
        sys.path.insert(0, str(STRATEGIES))
        try:
            loaded = importlib.import_module(name)
            _needs[name] = _reads(loaded, folder, set())
        except ImportError as error:
            return [f"{name} cannot be loaded: {error}"]
        finally:
            sys.path.remove(str(STRATEGIES))
    if Path(getattr(loaded, "__file__", None) or "").resolve() != file.resolve():
        return [f"{name} cannot be loaded: Python found another module of that name instead of {file.name}"]
    found = getattr(loaded, name, None)
    if not (isinstance(found, type) and issubclass(found, GatedStrategy) and found is not GatedStrategy):
        return [f"{name} is not built on GatedStrategy, so its purchases would not pass the risk gate"]
    reasons = []
    for part in found.__mro__[: found.__mro__.index(GatedStrategy)]:
        changed = sorted(key for key in vars(part) if key not in PYTHONS_OWN | {"analysts", "compares"} and not key.startswith("_abc_"))
        reasons += [f"{part.__name__} changes {key}, which only GatedStrategy may define" for key in changed]
        if not isinstance(vars(part).get("compares", False), bool):
            reasons.append(f"{part.__name__} sets compares to something that is neither True nor False")
    return reasons + ([] if found.analysts else [f"{name} names no analyst"])


_needs: dict[str, set[str]] = {}


def _reads(module, folder: str, seen: set) -> set[str]:
    """The feeds a strategy file names, itself or through another strategy file it builds on."""
    seen.add(module.__name__)
    found = set()
    for value in vars(module).values():
        origin = getattr(value, "__name__", "") if isinstance(value, type(sys)) else getattr(value, "__module__", "")
        if isinstance(value, type(sys)) and origin in {f"okx_agent.{feed}" for feed in FEEDS}:
            found.add(origin.split(".")[1])
        other = sys.modules.get(origin) if isinstance(origin, str) else None
        file = getattr(other, "__file__", None)
        if other and origin not in seen and file and os.path.normcase(os.path.dirname(os.path.abspath(file))) == folder:
            found |= _reads(other, folder, seen)
    return found


def needs(name: str) -> set[str]:
    """Which of FEEDS a strategy reads beside the candles, as its file stands now. Empty for one that cannot be loaded."""
    _needs.pop(name, None)
    ungated(name)
    return set(_needs.get(name, ()))


def main() -> int:
    from okx_agent import gated  # as the strategies import it: run as a script, this file is another module

    for name in sys.argv[1:]:
        reasons = gated.ungated(name)
        if reasons:
            print(f"REFUSED: {'; '.join(reasons)}")
            return 1
        print(f"GATED: every purchase of {name} goes through the risk gate.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
