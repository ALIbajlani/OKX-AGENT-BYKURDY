"""Where approved orders go. Knows nothing about market data or any exchange.

Nothing here can send an order. It is the book that a connection to an exchange would have to keep:
one order for one decision however often it is submitted, the state of every order, what was filled
of it so far, and what differs from the exchange's own list. Real trading stays switched off; if it
is ever approved, the connection is one new class beside RecordOnly, and this book stays as it is.
The book lives in memory, and an id that follows from the decision is what survives a restart.
"""

import hashlib
from dataclasses import dataclass, field
from typing import Literal, Protocol


State = Literal["new", "sent", "partly_filled", "filled", "cancelled", "rejected"]
ENDED = ("filled", "cancelled", "rejected")
# What an order may become. A new one may become anything: the exchange can know an order that
# was sent a moment before this program stopped, and so was never marked as sent here.
MOVES = {
    "new": ("sent", "partly_filled", "filled", "cancelled", "rejected"),
    "sent": ("partly_filled", "filled", "cancelled", "rejected"),
    "partly_filled": ("partly_filled", "filled", "cancelled"),
}
OVER = 1.01  # an order filled for more than this many times what was approved is named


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


@dataclass(frozen=True)
class Reported:
    """What an exchange says of one order: its state, and everything filled of it so far."""

    id: str
    state: State
    filled: float = 0.0  # units of the coin, all fills together
    price: float = 0.0  # the average price of those fills

    def __post_init__(self) -> None:
        if self.state not in MOVES["new"]:
            raise ValueError(f"An exchange cannot report the state: {self.state}")
        if not (0 <= self.filled < float("inf") and 0 <= self.price < float("inf")):
            raise ValueError("filled and price must be finite and not negative")
        if (self.filled > 0) != (self.price > 0):
            raise ValueError("a fill has a price, and only a fill has one")
        if self.state in ("partly_filled", "filled") and not self.filled:
            raise ValueError(f"{self.state} with nothing filled")
        if self.state in ("sent", "rejected") and self.filled:
            raise ValueError(f"{self.state} with something filled")


@dataclass
class Order:
    id: str
    intent: OrderIntent
    state: State = "new"
    filled: float = 0.0
    price: float = 0.0
    history: list[Reported] = field(default_factory=list)

    @property
    def spent(self) -> float:
        """USDT that changed hands so far."""
        return self.filled * self.price

    @property
    def ended(self) -> bool:
        return self.state in ENDED


@dataclass(frozen=True)
class Difference:
    id: str
    what: str
    settled: bool  # the book took the exchange's word; if not, a person has to look


def order_id(decision: str) -> str:
    """The same decision always gives the same id, so an exchange that is sent it twice makes one order."""
    if not decision:
        raise ValueError("an order needs the decision it comes from")
    return hashlib.sha256(decision.encode()).hexdigest()[:32]  # OKX takes up to 32 letters and digits


class Book:
    """Every order and what became of it."""

    def __init__(self) -> None:
        self.orders: dict[str, Order] = {}

    def submit(self, intent: OrderIntent, decision: str) -> Order:
        """One order for one decision, however often it is submitted."""
        known = self.orders.get(key := order_id(decision))
        if known is None:
            known = self.orders[key] = Order(key, intent)
        elif known.intent != intent:
            raise ValueError(f"decision {decision!r} already has another order: {known.intent}")
        return known

    def update(self, news: Reported) -> bool:
        """Takes one piece of news from the exchange. Old news, or the same news twice, changes nothing."""
        order = self.orders.get(news.id)
        if order is None:
            raise ValueError(f"the book has no order {news.id}")
        late = order.ended or news.filled < order.filled or news.state not in MOVES[order.state]
        if late or (news.state, news.filled) == (order.state, order.filled):
            return False
        order.state, order.filled, order.price = news.state, news.filled, news.price
        order.history.append(news)
        return True

    def reconcile(self, listed: list[Reported]) -> list[Difference]:
        """Compares the book with the exchange's whole list. No difference means they agree."""
        found, seen = [], set()
        for news in listed:
            seen.add(news.id)
            order = self.orders.get(news.id)
            if order is None:
                found.append(Difference(news.id, "the exchange lists an order this book never made", False))
                continue
            before = f"{order.state} {order.filled:g}"
            if self.update(news):
                found.append(Difference(news.id, f"the book said {before}, the exchange says {news.state} {news.filled:g}", True))
            elif (news.state, news.filled) != (order.state, order.filled):
                what = f"the book says {before}, the exchange says {news.state} {news.filled:g}, which cannot follow it"
                found.append(Difference(news.id, what, False))
            if order.spent > order.intent.stake_usdt * OVER:
                what = f"filled for {order.spent:.2f} USDT, more than the {order.intent.stake_usdt:.2f} that were approved"
                found.append(Difference(news.id, what, False))
        for order in self.orders.values():
            if order.id not in seen and order.state in ("sent", "partly_filled"):
                found.append(Difference(order.id, f"the book says {order.state}, the exchange does not list it", False))
        return found


class Execution(Protocol):
    def submit(self, intent: OrderIntent, decision: str) -> Order: ...


class RecordOnly:
    """The only implementation at this stage: it books the order and sends nothing, so every order stays new."""

    def __init__(self) -> None:
        self.book = Book()

    def submit(self, intent: OrderIntent, decision: str) -> Order:
        return self.book.submit(intent, decision)
