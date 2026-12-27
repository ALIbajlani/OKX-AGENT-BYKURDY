"""Where approved orders go. Knows nothing about market data or any exchange."""

from dataclasses import dataclass
from typing import Literal, Protocol


@dataclass(frozen=True)
class OrderIntent:
    pair: str
    side: Literal["buy", "sell"]
    stake_usdt: float

    def __post_init__(self) -> None:
        if self.side not in ("buy", "sell"):
            raise ValueError(f"Unknown side: {self.side}")
        if not 0 < self.stake_usdt < float("inf"):
            raise ValueError("stake_usdt must be a positive, finite amount")


class Execution(Protocol):
    def submit(self, intent: OrderIntent) -> None: ...


class RecordOnly:
    """The only implementation at this stage: remembers intents and sends nothing."""

    def __init__(self) -> None:
        self.intents: list[OrderIntent] = []

    def submit(self, intent: OrderIntent) -> None:
        self.intents.append(intent)
