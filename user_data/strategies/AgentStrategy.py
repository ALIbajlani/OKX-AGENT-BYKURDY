"""BASELINE, kept for comparison only. The first rules of the agent (rules-v1).

They lost on the period they could study and on the one kept aside. Do not tune them.
"""

from okx_agent.analyst import RuleAnalyst
from okx_agent.gated import GatedStrategy


class AgentStrategy(GatedStrategy):
    analysts = (RuleAnalyst,)
