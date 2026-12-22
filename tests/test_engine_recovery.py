"""An order is sent once and only once — whatever became of the answer, and whenever the
process is started again."""

from __future__ import annotations

from decimal import Decimal

from harness import Harness, near


def test_a_closing_that_never_reached_the_broker_is_not_sent_twice_while_it_may_still_arrive(account: Harness) -> None:
    lot_id = account.opened("BTC", "long", "50")
    account.broker.fail("place_order")
    account.ask_close(lot_id)
    account.step(1)

    # The broker knows nothing of it yet. A second sale now, the first arriving after all, would sell the lot twice.
    account.run(25)
    assert [order.status for order in account.orders(lot_id, purpose="exit")] == ["sent"]
    assert account.sent("place_order") == 2
    assert account.lot(lot_id).status == "closing"

    account.run(30)

    assert [order.status for order in account.orders(lot_id, purpose="exit")] == ["lost", "filled"]
    assert account.lot(lot_id).status == "closed"
    assert account.held() == {}


def test_a_replacement_whose_answer_was_lost_is_found_at_the_broker(account: Harness) -> None:
    lot_id = account.opened("BTC", "long", "50", stop="95")
    account.broker.fail("modify_order", after=True)

    account.ask_rest(lot_id, stop="97")
    account.step(1)
    assert [order.status for order in account.orders(lot_id, purpose="stop")] == ["open", "sent"]

    account.run(30)

    assert [(order.status, order.reason) for order in account.orders(lot_id, purpose="stop")] == [("cancelled", "replaced"), ("open", None)]
    assert account.resting() == [("stop_market", Decimal("0.5"), Decimal("97"))]
    assert account.sent("modify_order") == 1


def test_an_answer_lost_on_a_closing_never_sells_the_lot_twice(account: Harness) -> None:
    # NEAR, 19/12/2026: a closing filled, a look falling before it was written, the lot sold again — a short.
    lot_id = account.opened("BTC", "long", "50")
    account.broker.fail("place_order", after=True)

    account.ask_close(lot_id)
    account.step(1)

    assert account.held() == {}
    assert account.lot(lot_id).status == "closing"

    account.run(60)

    assert account.lot(lot_id).status == "closed"
    assert account.held() == {}
    assert [order.status for order in account.orders(lot_id, purpose="exit")] == ["filled"]
    assert account.sent("place_order") == 2


def test_an_answer_lost_on_an_entry_is_read_back_not_sent_again(account: Harness) -> None:
    # The order is placed at the broker; the engine never hears so.
    account.broker.fail("place_order", after=True)
    lot_id = account.ask_open("BTC", "long", "50")

    account.step()

    assert account.lot(lot_id).status == "requested"
    assert [order.status for order in account.orders(lot_id)] == ["sent"]
    assert account.held() == {"BTC": Decimal("0.5")}

    account.run(30)

    lot = account.lot(lot_id)
    assert (lot.status, near(lot.quantity)) == ("open", Decimal("0.5"))
    assert [order.status for order in account.orders(lot_id)] == ["filled"]
    assert account.sent("place_order") == 1
    assert account.held() == {"BTC": Decimal("0.5")}


def test_an_opening_lost_for_too_long_is_given_up_the_market_it_was_decided_on_gone(account: Harness) -> None:
    account.broker.fail("place_order", times=10)
    lot_id = account.ask_open("BTC", "long", "50")

    account.run(400)

    lot = account.lot(lot_id)
    assert (lot.status, lot.error) == ("failed", "Asked too long ago: the market it was decided on is gone.")
    assert account.intents(lot_id)[0].status == "refused"
    assert account.held() == {}
    # A few tries, further and further apart — never one a second.
    assert account.sent("place_order") <= 4


def test_an_order_that_never_reached_the_broker_is_sent_again_only_once_it_can_no_longer_arrive(account: Harness) -> None:
    account.broker.fail("place_order")
    lot_id = account.ask_open("BTC", "long", "50")
    account.step()

    # Not known at the broker — but what sent it may still be on its way: nothing is sent meanwhile.
    account.run(25)
    assert [order.status for order in account.orders(lot_id)] == ["sent"]
    assert account.sent("place_order") == 1
    assert account.lot(lot_id).status == "requested"

    # Expired there, and a while more: lost, and sent again — once.
    account.run(30)

    assert [order.status for order in account.orders(lot_id)] == ["lost", "filled"]
    assert account.orders(lot_id)[0].reason == "never reached the broker"
    assert (account.lot(lot_id).status, account.sent("place_order")) == ("open", 2)
    assert account.held() == {"BTC": Decimal("0.5")}
    assert "order_lost" in account.codes("anomaly")


def test_started_again_after_a_stop_was_filled_while_it_was_down_the_lot_is_closed_at_its_price(account: Harness) -> None:
    lot_id = account.opened("BTC", "long", "50", stop="95", target="120")

    # The process is down; the price falls through the stop.
    account.source.prices["BTC"] = Decimal("94")
    account.paper.read_positions()
    assert account.held() == {}

    account.restart()
    account.run(5)

    lot = account.lot(lot_id)
    assert (lot.status, near(lot.exit_price)) == ("closed", Decimal("94"))
    assert account.resting() == []
    assert [order.status for order in account.orders(lot_id, purpose="target")] == ["cancelled"]
    assert account.held() == {}


def test_started_again_between_a_closing_s_fill_and_its_writing_the_lot_is_closed_once(account: Harness) -> None:
    lot_id = account.opened("BTC", "long", "50")
    account.broker.fail("place_order", after=True)
    account.ask_close(lot_id)
    account.step(1)

    account.restart()
    account.run(10)

    assert account.lot(lot_id).status == "closed"
    assert account.held() == {}
    assert account.sent("place_order") == 2


def test_started_again_with_an_order_on_its_way_the_engine_reads_it_back(account: Harness) -> None:
    account.broker.fail("place_order", after=True)
    lot_id = account.ask_open("BTC", "long", "50")
    account.step()

    account.restart()
    account.run(10)

    assert (account.lot(lot_id).status, near(account.lot(lot_id).quantity)) == ("open", Decimal("0.5"))
    assert account.sent("place_order") == 1
    assert account.held() == {"BTC": Decimal("0.5")}


def test_started_again_with_prices_resting_none_is_rested_twice(account: Harness) -> None:
    # 19/12/2026: 115 orders for 27 lots, each start resting every stop again beside the last ones.
    crypto = account.opened("BTC", "long", "50", stop="95", target="120")
    other = account.opened("xyz:GOLD", "short", "100", stop="52", target="40")
    resting = account.resting()
    placed = account.sent("place_order")
    assert len(resting) == 4

    for _ in range(5):
        account.restart()
        account.run(90)

    assert account.resting() == resting
    assert account.sent("place_order") == placed
    assert (account.sent("cancel_order"), account.sent("modify_order")) == (0, 0)
    assert near(account.lot(crypto).resting_stop) == Decimal("95")
    assert near(account.lot(other).resting_target) == Decimal("40")
