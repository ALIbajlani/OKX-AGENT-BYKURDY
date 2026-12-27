"""The book of orders: one order for one decision, its state, its fills, and what differs from an exchange."""

import pytest

from okx_agent.execution import Book, Difference, OrderIntent, Reported, order_id


BUY = OrderIntent("BTC/USDT", "buy", 50)


def test_one_decision_makes_one_order_however_often_it_is_submitted():
    book = Book()
    first = book.submit(BUY, "decision 7")
    assert book.submit(BUY, "decision 7") is first and len(book.orders) == 1
    # The id follows from the decision alone, so it is the same after a restart, in another book.
    assert Book().submit(BUY, "decision 7").id == first.id == order_id("decision 7")
    assert len(first.id) == 32 and first.id.isalnum()
    assert book.submit(BUY, "decision 8").id != first.id and len(book.orders) == 2
    # The same decision with another order is a mistake, not a second order.
    with pytest.raises(ValueError, match="already has another order"):
        book.submit(OrderIntent("BTC/USDT", "buy", 25), "decision 7")
    with pytest.raises(ValueError, match="needs the decision"):
        book.submit(BUY, "")


def test_an_order_is_followed_through_partial_fills_to_its_end():
    book = Book()
    order = book.submit(BUY, "decision 7")
    steps = [
        Reported(order.id, "sent"),
        Reported(order.id, "partly_filled", 0.0002, 100_000),
        Reported(order.id, "partly_filled", 0.0004, 100_050),
        Reported(order.id, "filled", 0.0005, 100_040),
    ]
    for news in steps:
        assert book.update(news)
        assert book.update(news) is False  # the same news twice changes nothing
    assert (order.state, order.filled, order.ended) == ("filled", 0.0005, True)
    assert order.spent == pytest.approx(50.02) and order.history == steps
    # Old news that arrives late, and anything after the end, changes nothing either.
    for late in (steps[1], Reported(order.id, "cancelled", 0.0005, 100_040), Reported(order.id, "filled", 0.0009, 100_000)):
        assert book.update(late) is False
    assert (order.state, order.filled, order.history) == ("filled", 0.0005, steps)
    with pytest.raises(ValueError, match="no order"):
        book.update(Reported("unknown", "sent"))


def test_news_that_goes_backwards_is_ignored():
    book = Book()
    order = book.submit(BUY, "decision 7")
    book.update(Reported(order.id, "partly_filled", 0.0004, 100_000))  # never marked as sent here: it stopped in between
    assert order.state == "partly_filled"
    assert not book.update(Reported(order.id, "sent")) and not book.update(Reported(order.id, "partly_filled", 0.0002, 100_000))
    assert book.update(Reported(order.id, "cancelled", 0.0004, 100_000))  # the rest was cancelled, what was filled stays
    assert (order.state, order.filled, order.spent) == ("cancelled", 0.0004, pytest.approx(40))


@pytest.mark.parametrize(
    "state, filled, price",
    [
        ("new", 0, 0), ("resting", 0, 0), ("filled", 0, 0), ("partly_filled", 0, 0), ("sent", 0.001, 100_000),
        ("rejected", 0.001, 100_000), ("filled", 0.001, 0), ("cancelled", 0, 100_000), ("filled", -0.001, 100_000),
        ("filled", float("nan"), 100_000), ("filled", 0.001, float("inf")),
    ],
)  # fmt: skip
def test_a_report_that_cannot_be_true_is_refused(state, filled, price):
    with pytest.raises(ValueError):
        Reported("x", state, filled, price)


def test_the_book_is_compared_with_the_whole_list_of_the_exchange():
    book = Book()
    agreed, missed, waiting, lost, clash, over = (book.submit(BUY, f"decision {n}") for n in range(6))
    book.update(Reported(agreed.id, "filled", 0.0005, 100_000))
    book.update(Reported(missed.id, "sent"))
    book.update(Reported(lost.id, "partly_filled", 0.0001, 100_000))
    book.update(Reported(clash.id, "filled", 0.0005, 100_000))
    book.update(Reported(over.id, "sent"))
    listed = [
        Reported(agreed.id, "filled", 0.0005, 100_000),
        Reported(missed.id, "partly_filled", 0.0003, 100_000),  # fills that happened while nobody listened
        Reported(clash.id, "cancelled", 0.0002, 100_000),  # the book counted more than the exchange did
        Reported(over.id, "filled", 0.0006, 100_000),  # 60 USDT where 50 were approved
        Reported("stranger", "sent"),  # not made by this program
    ]
    found = book.reconcile(listed)
    assert found == [
        Difference(missed.id, "the book said sent 0, the exchange says partly_filled 0.0003", True),
        Difference(clash.id, "the book says filled 0.0005, the exchange says cancelled 0.0002, which cannot follow it", False),
        Difference(over.id, "the book said sent 0, the exchange says filled 0.0006", True),
        Difference(over.id, "filled for 60.00 USDT, more than the 50.00 that were approved", False),
        Difference("stranger", "the exchange lists an order this book never made", False),
        Difference(lost.id, "the book says partly_filled, the exchange does not list it", False),
    ]
    # What could be settled was settled, and what could not was left as it was.
    assert (missed.state, missed.filled) == ("partly_filled", 0.0003) and (clash.state, clash.filled) == ("filled", 0.0005)
    assert waiting.state == "new" and "stranger" not in book.orders  # never sent, so nothing to miss
    # A second look at the same list finds only what a person still has to look at.
    assert [d for d in book.reconcile(listed) if d.settled] == []
    # A book and a list that agree give nothing.
    calm = Book()
    order = calm.submit(BUY, "decision 1")
    calm.update(Reported(order.id, "sent"))
    assert calm.reconcile([Reported(order.id, "sent")]) == [] and Book().reconcile([]) == []
