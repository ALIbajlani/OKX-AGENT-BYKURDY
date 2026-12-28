"""The two analysts of Portfolio, unchanged. Of two that want the same coin the surer one gets the trade, and
where more coins could be bought in one hour than seats are free, the better purchases go first.

Experimental: the question is only whether the order in which purchases are taken matters. Nothing here says it gains.
"""

from RegimeTrend import RegimeTrendAnalyst
from SqueezeBreakout import SqueezeBreakoutAnalyst

from okx_agent.gated import GatedStrategy


class PortfolioRanked(GatedStrategy):
    analysts = (RegimeTrendAnalyst, SqueezeBreakoutAnalyst)
    compares = True
