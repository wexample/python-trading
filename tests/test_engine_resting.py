"""What rests at the broker: found filled without being told, taken off without a loop."""

from __future__ import annotations

from decimal import Decimal

from harness import Harness, near
from wexample_remote_market_broker import FillSide, RefusalKind


def test_a_closing_is_not_held_back_by_an_order_that_will_not_come_off(account: Harness) -> None:
    lot_id = account.opened("BTC", "long", "50", stop="95")
    account.broker.refuse("cancel_order", "Cannot cancel.", times=10_000)

    account.ask_close(lot_id)
    account.run(5)

    assert account.lot(lot_id).status == "closed"
    assert account.held() == {}


def test_a_long_and_a_short_of_one_market_side_by_side_are_no_mismatch(account: Harness) -> None:
    # The broker holds their sum, nothing; the application keeps each.
    long = account.opened("BTC", "long", "50")
    short = account.opened("BTC", "short", "50")
    assert account.held() == {}

    account.ask_rest(long, stop="95")
    account.ask_rest(short, stop="105")
    account.run(120)

    assert (account.lot(long).status, account.lot(short).status) == ("open", "open")
    assert account.codes("anomaly") == []
    assert account.engine.books_in_doubt() == set()
    # Neither reduces what the account holds: nothing rests, an order not only reducing could open a position.
    assert account.resting() == []

    # Closing the long adds to the net: sent as it is, the short left alone.
    account.ask_close(long)
    account.step(1)

    assert account.lot(long).status == "closed"
    assert account.orders(long, purpose="exit")[0].reduceOnly is False
    assert account.held() == {"BTC": Decimal("-0.5")}

    # The short is now what the account holds: its stop rests.
    account.run(5)
    assert account.resting() == [("stop_market", Decimal("0.5"), Decimal("105"))]


def test_a_stop_filled_at_the_broker_is_found_without_being_told(account: Harness) -> None:
    # The broker's stream down, nothing says a thing: what the account holds is read every few seconds.
    lot_id = account.opened("BTC", "long", "50", stop="95", target="120")

    account.source.prices["BTC"] = Decimal("94.5")
    account.run(4)

    lot = account.lot(lot_id)
    assert (lot.status, near(lot.exit_price), near(lot.quantity)) == ("closed", Decimal("94.5"), Decimal("0"))
    stop, target = account.orders(lot_id, purpose="stop")[0], account.orders(lot_id, purpose="target")[0]
    assert (stop.status, target.status, target.reason) == ("filled", "cancelled", "taken off")
    assert account.resting() == []
    assert account.held() == {}
    assert (lot.resting_stop, lot.resting_target, lot.resting_error) == (None, None, None)
    assert account.codes("anomaly") == []


def test_a_stop_resting_for_a_lot_that_no_longer_reduces_the_account_is_taken_off(account: Harness) -> None:
    long = account.opened("BTC", "long", "50", stop="95")
    assert len(account.resting()) == 1

    # A bigger short beside it: the account is now short, the long's stop would add to it.
    account.opened("BTC", "short", "80")
    account.run(3)

    assert account.resting() == []
    assert account.lot(long).resting_stop is None
    assert account.lot(long).resting_error is None


def test_a_stop_the_broker_drops_by_itself_is_said_and_rested_again_only_once_it_reduces_again(account: Harness) -> None:
    lot_id = account.opened("BTC", "long", "50", stop="95")
    placed = account.sent("place_order")

    # The owner sells the whole position by hand, then the price falls: nothing left for the stop to reduce.
    account.by_hand("BTC", FillSide.SELL, "0.5")
    account.source.prices["BTC"] = Decimal("94")
    account.run(120)

    stop = account.orders(lot_id, purpose="stop")[0]
    assert (stop.status, near(stop.filledQuantity)) == ("cancelled", Decimal("0"))
    assert account.lot(lot_id).resting_error == "Reduce only order would increase position."

    # As long as the lot reduces nothing, nothing is sent, however long.
    account.run(7200, every=60)
    assert account.sent("place_order") == placed

    # The owner buys it back, the price too: the lot's stop reduces again, and rests again when its turn comes.
    account.source.prices["BTC"] = Decimal("100")
    account.by_hand("BTC", FillSide.BUY, "0.5")
    account.run(120)

    assert account.resting() == [("stop_market", Decimal("0.5"), Decimal("95"))]
    lot = account.lot(lot_id)
    assert (near(lot.resting_stop), lot.resting_error) == (Decimal("95"), None)
    assert account.sent("place_order") == placed + 1


def test_two_stops_set_off_for_more_than_the_account_holds_leave_the_books_as_the_broker_holds(account: Harness) -> None:
    # A long beside two shorts: the account holds their sum, half a coin short — each short alone reduces it,
    # the two together ask more than it holds.
    long = account.opened("BTC", "long", "30")
    first = account.opened("BTC", "short", "40", stop="105")
    second = account.opened("BTC", "short", "40", stop="105")
    assert account.held() == {"BTC": Decimal("-0.5")}
    assert account.resting() == [("stop_market", Decimal("0.4"), Decimal("105")), ("stop_market", Decimal("0.4"), Decimal("105"))]

    # Both set off at once: the broker fills the first whole, the second for what is left to reduce, no more.
    account.source.prices["BTC"] = Decimal("106")
    account.run(120)

    assert account.held() == {}
    assert (account.lot(first).status, near(account.lot(first).quantity)) == ("closed", Decimal("0"))
    assert (account.lot(second).status, near(account.lot(second).quantity)) == ("open", Decimal("0.3"))
    assert (account.lot(long).status, near(account.lot(long).quantity)) == ("open", Decimal("0.3"))
    # The books say what the broker holds: nothing to tell, nothing held back.
    assert account.codes("anomaly") == []
    assert account.engine.books_in_doubt() == set()
    assert sorted(near(order.filledQuantity) for order in account.orders(purpose="stop")) == [Decimal("0.1"), Decimal("0.4")]


def test_an_order_already_gone_at_the_broker_is_asked_off_once(account: Harness) -> None:
    # 20/12/2026: 40 404 cancels in a night, one a second, of an order the broker no longer held.
    lot_id = account.opened("BTC", "long", "50", stop="95")
    stop = account.orders(lot_id, purpose="stop")[0]

    # Taken off at the broker by hand, behind the engine's back; then no longer asked here.
    account.paper.cancel_order("BTC", external_id=stop.externalId)
    account.ask_rest(lot_id, stop=None)
    account.run(600)
    account.run(3000, every=10)

    assert account.sent("cancel_order") <= 1
    assert account.orders(lot_id, purpose="stop")[0].status == "cancelled"
    assert account.resting() == []


def test_an_order_the_broker_will_not_take_off_is_asked_less_and_less_often(account: Harness) -> None:
    lot_id = account.opened("BTC", "long", "50", stop="95")
    account.broker.refuse("cancel_order", "Order was never placed, already canceled, or filled.", RefusalKind.GONE, times=10_000)

    # Said gone by the broker, yet read back resting: asked again later and later, never every second.
    account.ask_rest(lot_id, stop=None)
    account.run(600)
    account.run(3000, every=10)

    assert 2 <= account.sent("cancel_order") <= 9
    assert account.orders(lot_id, purpose="stop")[0].status == "open"


def test_closing_a_lot_whose_stop_was_just_filled_sells_nothing_more(account: Harness) -> None:
    kept = account.opened("BTC", "long", "30")
    lot_id = account.opened("BTC", "long", "50", stop="95")
    placed = account.sent("place_order")

    # The stop is filled at the broker the very moment the lot is asked closed.
    account.source.prices["BTC"] = Decimal("94")
    account.paper.read_open_orders()
    account.ask_close(lot_id)
    account.step(0.1)

    # Taken off first, it is found filled: the lot is closed by it, and no sale is sent on top.
    assert (account.lot(lot_id).status, near(account.lot(lot_id).exit_price)) == ("closed", Decimal("94"))
    assert account.sent("place_order") == placed
    assert account.orders(lot_id, purpose="exit") == []
    # The lot beside it, on the same market, still holds what it held.
    assert account.held() == {"BTC": Decimal("0.3")}
    assert account.lot(kept).status == "open"
    assert [intent.status for intent in account.intents(lot_id)][-1] == "done"


def test_told_of_it_the_engine_reads_the_order_at_its_next_step(account: Harness) -> None:
    lot_id = account.opened("BTC", "long", "50", target="110")
    account.step(1)
    target = account.orders(lot_id, purpose="target")[0]
    account.source.prices["BTC"] = Decimal("111")
    account.paper.read_open_orders()
    read = account.sent("read_positions")

    # The stream says something happened to that order — nothing more.
    account.engine.hint(target.clientOrderId)
    account.step(0.2)

    assert (account.lot(lot_id).status, near(account.lot(lot_id).exit_price)) == ("closed", Decimal("111"))
    assert account.sent("read_positions") == read
