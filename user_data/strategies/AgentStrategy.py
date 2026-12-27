import logging
from datetime import UTC, datetime, timedelta

from pandas import DataFrame, Series

from freqtrade.enums import RunMode
from freqtrade.persistence import Trade
from freqtrade.strategy import IStrategy
from okx_agent.analyst import WINDOW, RuleAnalyst
from okx_agent.journal import Journal
from okx_agent.risk import ClosedTrade, Limits, review


logger = logging.getLogger(__name__)


class AgentStrategy(IStrategy):
    """Connects the analyst to Freqtrade through the risk gate. Experimental, not proven profitable."""

    INTERFACE_VERSION = 3
    limits = Limits()
    timeframe = "1h"
    can_short = False
    process_only_new_candles = True
    position_adjustment_enable = False
    startup_candle_count = WINDOW
    minimal_roi = {}

    @property
    def stoploss(self) -> float:
        # A plain attribute would be silently replaced by a "stoploss" in the configuration.
        return -self.limits.stop_loss

    @stoploss.setter
    def stoploss(self, value: float) -> None:
        # Freqtrade writes the value back while loading; anything else is a change to refuse.
        if value != -self.limits.stop_loss:
            raise ValueError("The stop loss is set in okx_agent/risk.py only")

    def bot_start(self, **kwargs) -> None:
        self.analyst = RuleAnalyst()
        self.proposals = {}
        mode = self.dp.runmode if self.dp else RunMode.OTHER
        run = "dry_run" if mode == RunMode.DRY_RUN else f"{mode.value} {datetime.now(UTC):%F %T.%f}"
        self.journal = Journal(run, self.analyst.name)
        self.live = mode == RunMode.DRY_RUN
        if self.live:
            self.journal.period(datetime.now(UTC))

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        pair, actions = metadata["pair"], []
        if not self.live and len(dataframe) > WINDOW:
            self.journal.period(dataframe["date"].iloc[WINDOW], dataframe["date"].iloc[-1])
        for end in range(1, len(dataframe) + 1):
            # The analyst is handed only the past, so it cannot look ahead.
            proposal = self.analyst.propose(pair, dataframe.iloc[max(0, end - WINDOW) : end])
            self.proposals[pair, proposal.candle] = proposal
            actions.append(proposal.action)
        dataframe["proposal"] = Series(actions, index=dataframe.index)
        return dataframe

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe.loc[dataframe["proposal"] == "buy", "enter_long"] = 1
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe.loc[dataframe["proposal"] == "sell", "exit_long"] = 1
        return dataframe

    def custom_stake_amount(self, proposed_stake: float, **kwargs) -> float:
        return min(proposed_stake, self.limits.max_stake)

    def confirm_trade_entry(self, pair, order_type, amount, rate, time_in_force, current_time,
                            entry_tag, side, **kwargs) -> bool:  # fmt: skip
        # Freqtrade treats an exception here as "yes", so every failure must become "no".
        try:
            hour = current_time.replace(minute=0, second=0, microsecond=0)
            proposal = self.proposals[pair, hour - timedelta(hours=1)]
            closed = [
                ClosedTrade(t.pair, t.close_date_utc, t.close_profit_abs)
                for t in Trade.get_trades_proxy(is_open=False)
            ]
            open_pairs = [t.pair for t in Trade.get_trades_proxy(is_open=True)]
            verdict = review(proposal, amount * rate, current_time, open_pairs, closed, self.limits)
            self.journal.record(proposal, verdict)
            return side == "long" and verdict.approved
        except Exception:
            logger.exception("Risk gate failed for %s, entry refused", pair)
            return False

    def order_filled(self, pair, trade, order, current_time, **kwargs) -> None:
        if order.ft_order_side != trade.exit_side:
            return
        result = trade.calculate_profit(order.safe_price)
        reason = trade.exit_reason or order.ft_order_side
        self.journal.close(pair, reason, result.profit_ratio, result.profit_abs, current_time)
