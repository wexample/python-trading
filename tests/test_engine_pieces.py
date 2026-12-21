"""An order filled in several pieces, or only in part."""

from __future__ import annotations

from decimal import Decimal

from harness import Harness, near


def test_an_entry_filled_in_part_opens_the_lot_for_what_was_filled(make) -> None:
    account = make(liquidity={"BTC": Decimal("0.2")})
    lot_id = account.ask_open("BTC", "long", "50")

    account.run(30)

    lot = account.lot(lot_id)
    assert (lot.status, near(lot.quantity)) == ("open", Decimal("0.2"))
    entry = account.orders(lot_id)[0]
    assert (entry.status, near(entry.filledQuantity), near(entry.quantity)) == ("cancelled", Decimal("0.2"), Decimal("0.5"))
    # Nothing is bought on top: the lot is what the market gave of it.
    assert account.sent("place_order") == 1
    assert account.held() == {"BTC": Decimal("0.2")}


def test_a_closing_filled_in_part_goes_on_until_nothing_is_held(account: Harness) -> None:
    lot_id = account.opened("BTC", "long", "50")
    account.paper.liquidity = {"BTC": Decimal("0.2")}
    account.source.prices["BTC"] = Decimal("110")

    account.ask_close(lot_id)
    account.step(1)

    lot = account.lot(lot_id)
    assert (lot.status, near(lot.quantity)) == ("closing", Decimal("0.3"))

    account.run(3)

    lot = account.lot(lot_id)
    assert (lot.status, near(lot.quantity), near(lot.exit_price)) == ("closed", Decimal("0"), Decimal("110"))
    assert [near(order.filledQuantity) for order in account.orders(lot_id, purpose="exit")] == [Decimal("0.2"), Decimal("0.2"), Decimal("0.1")]
    assert account.held() == {}
    assert [intent.status for intent in account.intents(lot_id)] == ["done", "done"]


def test_a_stop_filled_piece_by_piece_takes_each_off_its_lot(account: Harness) -> None:
    lot_id = account.opened("BTC", "long", "50", stop="95", target="120")

    # Set off, the market takes a first piece of it, then nothing for a while.
    account.paper.liquidity = {"BTC": Decimal("0.2")}
    account.source.prices["BTC"] = Decimal("94")
    account.paper.read_positions()
    account.paper.liquidity = {"BTC": Decimal("0")}
    account.run(4)

    lot = account.lot(lot_id)
    assert (lot.status, near(lot.quantity), near(lot.exit_price)) == ("open", Decimal("0.3"), Decimal("94"))
    stop = account.orders(lot_id, purpose="stop")[0]
    assert (stop.status, near(stop.filledQuantity)) == ("open", Decimal("0.2"))
    # Its target is resized to what the lot still holds.
    assert ("take_profit_market", Decimal("0.3"), Decimal("120")) in account.resting()
    assert account.held() == {"BTC": Decimal("0.3")}
    assert account.codes("anomaly") == []

    # The market takes the rest, lower.
    account.paper.liquidity = {"BTC": Decimal("0.2")}
    account.source.prices["BTC"] = Decimal("93")
    account.run(10)

    lot = account.lot(lot_id)
    assert (lot.status, near(lot.quantity)) == ("closed", Decimal("0"))
    # 0.2 at 94, then 0.2 and 0.1 at 93.
    assert near(lot.exit_price) == Decimal("93.4")
    assert [near(fill.quantity) for fill in account.fills() if fill.order_id == stop.id] == [Decimal("0.2"), Decimal("0.2"), Decimal("0.1")]
    assert account.resting() == []
    assert account.held() == {}
    assert account.codes("anomaly") == []


def test_an_order_read_again_with_nothing_new_filled_takes_nothing_more_off_its_lot(account: Harness) -> None:
    lot_id = account.opened("BTC", "long", "50", stop="95")
    account.paper.liquidity = {"BTC": Decimal("0.2")}
    account.source.prices["BTC"] = Decimal("94")
    account.paper.read_positions()
    account.paper.liquidity = {"BTC": Decimal("0")}
    account.run(3)
    stop = account.orders(lot_id, purpose="stop")[0]
    assert near(account.lot(lot_id).quantity) == Decimal("0.3")

    # Told of it again and again — a stream repeating itself, a restart —: what was filled is counted once.
    for _ in range(5):
        account.engine.hint(stop.clientOrderId)
        account.step(1)
    account.restart()
    account.engine.hint(stop.clientOrderId)
    account.run(5)

    lot = account.lot(lot_id)
    assert (lot.status, near(lot.quantity)) == ("open", Decimal("0.3"))
    assert account.held() == {"BTC": Decimal("0.3")}
    assert account.codes("anomaly") == []
