"""The two strategies of the new generation together, under the one risk gate and its limits.

Each keeps its own rules and closes only the trades it opened. Where both want the same coin in
the same hour, the first one named gets the trade. Experimental, not proven profitable.
"""

from RegimeTrend import RegimeTrendAnalyst
from SqueezeBreakout import SqueezeBreakoutAnalyst

from okx_agent.gated import GatedStrategy


class Portfolio(GatedStrategy):
    analysts = (RegimeTrendAnalyst, SqueezeBreakoutAnalyst)
