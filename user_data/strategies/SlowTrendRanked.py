"""The baseline's analyst, unchanged. Where more coins could be bought in one hour than seats are free, the
risk layer's own measure decides which go first, not the order of the coin list.

Experimental: the question is only whether the order in which purchases are taken matters. Nothing here says it gains.
"""

from AgentSlowTrend import SlowTrendAnalyst

from okx_agent.gated import GatedStrategy


class SlowTrendRanked(GatedStrategy):
    analysts = (SlowTrendAnalyst,)
    compares = True
