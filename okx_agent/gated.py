"""The one way a strategy may trade: its analysts propose, the risk gate decides, the journal records.

A strategy built on this names its analysts and nothing else. It cannot change the gate, the size
of a trade, the stop loss or the journal, and `python -m okx_agent.gated <Strategy>` checks that.
"""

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
from freqtrade.persistence import Trade
from freqtrade.strategy import IStrategy
from pandas import DataFrame, Series

from okx_agent import journal, regime, safety
from okx_agent.analyst import WINDOW
from okx_agent.risk import ClosedTrade, Verdict, load_limits, review, room, silent, stop, stopped


logger = logging.getLogger(__name__)
STRATEGIES = safety.DEFAULT_CONFIG.parent / "strategies"
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]*")  # a strategy is named like its file: no dot, no path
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

    def bot_start(self, **kwargs) -> None:
        self.team = [make() for make in self.analysts]
        self.proposals = {analyst.name: {} for analyst in self.team}
        self.complete, self.market = {}, {}
        # For the look back at purchases the engine never asked about: the hour that is running,
        # the pairs held when it began, and what the gate was asked in it.
        self.hour, self.held, self.asked = None, set(), set()
        mode = self.dp.runmode if self.dp else RunMode.OTHER
        self.live, self.started = mode == RunMode.DRY_RUN, datetime.now(UTC)
        # Every strategy has a paper-trading run of its own, so two of them never share decisions.
        name = type(self).__name__
        run = f"{journal.LIVE} {name}" if self.live else f"{journal.label or mode.value} {self.started:%F %T.%f}"
        self.journals = {analyst.name: journal.Journal(run, analyst.name, strategy=name) for analyst in self.team}
        self.journal = self.journals[self.team[0].name]
        if self.live:
            self.journal.period(self.started)

    def bot_loop_start(self, current_time: datetime, **kwargs) -> None:
        try:
            self._left_out(current_time)
        except Exception:
            logger.exception("Purchases that were never put to the gate could not be recorded")
        # Live only: a market that has gone quiet switches buying off until a person resumes it.
        if not self.live or stopped():
            return
        newest = []
        for pair in self.dp.current_whitelist():
            frame, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)
            newest.append(None if frame.empty else frame["date"].iloc[-1].to_pydatetime())
        if silent(newest, self.started, current_time, self.limits):
            reason = f"no new OKX candle for {self.limits.max_silence}"
            stop(reason)
            journal.incident("watchdog", reason)

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        pair = metadata["pair"]
        if not self.live and len(dataframe) > WINDOW:
            self.journal.period(dataframe["date"].iloc[WINDOW], dataframe["date"].iloc[-1])
        # A window with a missing hour spans more time than its number of candles. Freqtrade may
        # have filled the hole with invented candles, and those are the ones with no volume.
        span = dataframe["date"] - dataframe["date"].shift(WINDOW - 1)
        traded = dataframe["volume"].rolling(WINDOW).min() > 0
        gapless = ((span == timedelta(hours=WINDOW - 1)) & traded).tolist()
        for analyst in self.team:
            actions = []
            for end in range(1, len(dataframe) + 1):
                # The analyst is handed only the past, so it cannot look ahead.
                proposal = analyst.propose(pair, dataframe.iloc[max(0, end - WINDOW) : end])
                self.proposals[analyst.name][pair, proposal.candle] = proposal
                self.complete[pair, proposal.candle] = gapless[end - 1]
                actions.append(proposal.action)
            dataframe[f"proposal {analyst.name}"] = Series(actions, index=dataframe.index)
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
            # The first analyst that proposes a purchase is the one that would have got the trade.
            proposals = (self.proposals[analyst.name].get((pair, candle)) for analyst in self.team)
            found = next(((a, p) for a, p in zip(self.team, proposals, strict=True) if p and p.action == "buy"), None)
            if not found:
                continue
            analyst, proposal = found
            where = f"{pair}: the proposal of {candle:%F %H:%M} to buy was never put to the gate"
            try:
                stake = self._stake(pair, candle, holding, self.limits.max_stake)
                verdict = self._verdict(proposal, stake, ended, holding)
            except Exception as error:
                logger.exception("%s, and the risk layer could not be asked about it", where)
                journal.incident("journal", f"{where}, and the risk layer could not be asked about it: {error!r}")
                continue
            if verdict.approved and len(held) >= self.limits.max_open_trades:
                # Every seat was taken when the hour began, and one came free in it only after the engine
                # had dropped the signal. As things stand now nothing is in the way, but then the seats were.
                verdict = Verdict(False, ("too many open trades",))
            if verdict.approved:
                # No limit stood in the way. A purchase that did not happen is never written as approved.
                journal.incident("journal", f"{where}, and no limit explains why")
            else:
                self.journals[analyst.name].record(proposal, verdict)

    def _facts(self, pair: str, candle: datetime, holding: list) -> tuple[float, str, float]:
        """The usual day's range, the state of the market, and USDT held in pairs that move with this one."""
        now = self.market[pair].loc[candle]
        # A tie that is not known counts as a tie.
        linked = sum(t.stake_amount for t in holding if not now.get(f"tie {t.pair}", float("nan")) < self.limits.linked)
        return float(now["reach"]), str(now["condition"]), float(linked)

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["enter_tag"] = ""
        for analyst in self.team:
            wanted = (dataframe[f"proposal {analyst.name}"] == "buy") & (dataframe["enter_tag"] == "")
            dataframe.loc[wanted, ["enter_long", "enter_tag"]] = (1, analyst.name)
        return dataframe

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
        except Exception:
            logger.exception("No size could be worked out for %s", pair)
            allowed = 0.0
        return min(proposed, self.limits.max_stake, max(allowed, self.limits.min_stake))

    def custom_stake_amount(self, pair, current_time, current_rate, proposed_stake, **kwargs) -> float:
        hour = current_time.replace(minute=0, second=0, microsecond=0)
        return self._stake(pair, hour - timedelta(hours=1), Trade.get_trades_proxy(is_open=True), proposed_stake)

    def _verdict(self, proposal, stake: float, now: datetime, holding: list):
        """What the risk layer says to a proposal, given the trades that are open and those that have closed."""
        closed = [
            ClosedTrade(t.pair, t.close_date_utc, t.close_profit_abs)
            for t in Trade.get_trades_proxy(is_open=False)
        ]
        reach, condition, linked = self._facts(proposal.pair, proposal.candle, holding)
        return review(
            proposal, stake, now, [t.pair for t in holding], closed,
            exposure=sum(t.stake_amount for t in holding),
            complete=self.complete[proposal.pair, proposal.candle],
            halted=bool(self.live and stopped()),
            reach=reach, condition=condition, linked_exposure=linked,
            limits=self.limits,
        )  # fmt: skip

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

    def confirm_trade_entry(self, pair, order_type, amount, rate, time_in_force, current_time,
                            entry_tag, side, **kwargs) -> bool:  # fmt: skip
        # Freqtrade treats an exception here as "yes", so every failure must become "no".
        try:
            hour = current_time.replace(minute=0, second=0, microsecond=0)
            self.asked.add((pair, hour - timedelta(hours=1)))
            proposal = self.proposals[entry_tag][pair, hour - timedelta(hours=1)]
            verdict = self._verdict(proposal, amount * rate, current_time, Trade.get_trades_proxy(is_open=True))
            if verdict.approved:
                proposal = self._heard(entry_tag, proposal)
                verdict = self._verdict(proposal, amount * rate, current_time, Trade.get_trades_proxy(is_open=True))
            self.journals[entry_tag].record(proposal, verdict)
            return side == "long" and verdict.approved
        except Exception as error:
            logger.exception("Risk gate failed for %s, entry refused", pair)
            try:
                journal.incident("risk gate", f"{pair}: {error!r}")
            except Exception:
                logger.exception("The refusal could not be recorded")
            return False

    def order_filled(self, pair, trade, order, current_time, **kwargs) -> None:
        if order.ft_order_side != trade.exit_side:
            return
        result = trade.calculate_profit(order.safe_price)
        reason = trade.exit_reason or order.ft_order_side
        self.journals.get(trade.enter_tag, self.journal).close(
            pair, reason, result.profit_ratio, result.profit_abs, current_time
        )


def ungated(name: str) -> list[str]:
    """Why a strategy may not trade, even with pretend money. Empty when it only names its analysts."""
    file = STRATEGIES / f"{name}.py"
    if not NAME.fullmatch(name) or not file.is_file():
        return [f"{name} cannot be loaded: {STRATEGIES.name} holds no strategy file of that name"]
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
        changed = sorted(key for key in vars(part) if key not in PYTHONS_OWN | {"analysts"} and not key.startswith("_abc_"))
        reasons += [f"{part.__name__} changes {key}, which only GatedStrategy may define" for key in changed]
    return reasons + ([] if found.analysts else [f"{name} names no analyst"])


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
