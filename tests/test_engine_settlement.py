"""A market its broker settles itself — a share that splits: every position there closed at
one price, by no order, every order taken off, and the market back later at another price."""

from __future__ import annotations

from decimal import Decimal

from harness import Harness, near
from wexample_remote_market_broker import FillSide, PositionMode


def test_a_lot_closed_in_part_before_its_market_is_settled_says_the_average_of_both(account: Harness) -> None:
    lot_id = account.opened("BTC", "long", "50")
    account.paper.liquidity = {"BTC": Decimal("0.2")}
    account.source.prices["BTC"] = Decimal("110")
    account.ask_close(lot_id)
    account.step(1)
    assert (account.lot(lot_id).status, near(account.lot(lot_id).quantity)) == ("closing", Decimal("0.3"))

    account.paper.settle_market("BTC", Decimal("100"))
    account.run(5)

    lot = account.lot(lot_id)
    # 0.2 sold at 110, 0.3 settled at 100.
    assert (lot.status, lot.settled, near(lot.exit_price), lot.error) == ("closed", True, Decimal("104"), None)


def test_a_market_halted_refuses_an_opening_and_the_lot_says_why(account: Harness) -> None:
    account.paper.halted.add("BTC")

    lot_id = account.ask_open("BTC", "long", "50")
    account.run(5)

    assert (account.lot(lot_id).status, account.lot(lot_id).error) == ("failed", "Trading is halted.")


def test_a_market_settled_closes_every_lot_held_there_and_nothing_is_told_as_wrong(account: Harness) -> None:
    first = account.opened("BTC", "long", "50", stop="95", target="120")
    second = account.opened("BTC", "long", "30")
    short = account.opened("BTC", "short", "20")
    elsewhere = account.opened("ETH", "long", "30", stop="9")
    account.by_hand("BTC", FillSide.BUY, "0.1")
    account.run(5)
    placed, taken_off = account.sent("place_order"), account.sent("cancel_order")

    # Cut in eight: settled at its last price, the share is back at an eighth of it, far under the stop.
    account.clock.pass_seconds(1)
    settled_at = account.clock.now.replace(tzinfo=None)
    account.paper.settle_market("BTC", Decimal("104"))
    account.source.prices["BTC"] = Decimal("13")
    account.run(120)

    held = [account.lot(lot_id) for lot_id in (first, second, short)] + account.lots(manual=True)
    assert [(lot.status, lot.settled, near(lot.exit_price), lot.date_closed) for lot in held] == [("closed", True, Decimal("104"), settled_at)] * 4
    assert (account.lot(first).resting_stop, account.lot(first).resting_target, account.lot(first).resting_error) == (None, None, None)
    assert {order.status for order in account.orders(first) if order.purpose in ("stop", "target")} == {"cancelled"}
    # Another market is untouched; nothing was sent, nothing told.
    assert account.lot(elsewhere).status == "open"
    assert account.resting() == [("stop_market", Decimal("3"), Decimal("9"))]
    assert (account.sent("place_order"), account.sent("cancel_order")) == (placed, taken_off)
    assert account.codes("anomaly") == []
    # And the market back, it opens there again.
    assert account.lot(account.opened("BTC", "long", "50")).status == "open"


def test_a_settlement_read_late_leaves_alone_what_was_opened_since(account: Harness) -> None:
    before = account.opened("BTC", "long", "50")
    account.clock.pass_seconds(60)
    account.paper.settle_market("BTC", Decimal("104"))

    # Down since, the engine finds an opening asked before it has read the settlement.
    account.clock.pass_seconds(14400)
    account.restart()
    account.source.prices["BTC"] = Decimal("13")
    since = account.ask_open("BTC", "long", "26")
    account.run(5)

    assert (account.lot(before).status, near(account.lot(before).exit_price)) == ("closed", Decimal("104"))
    assert (account.lot(since).status, near(account.lot(since).quantity)) == ("open", Decimal("2"))
    assert account.held() == {"BTC": Decimal("2")}
    assert account.codes("anomaly") == []


def test_a_stop_filled_just_before_the_settlement_is_counted_first(account: Harness) -> None:
    stopped = account.opened("BTC", "long", "50", stop="95")
    held = account.opened("BTC", "long", "30")
    # Its stop is set off, then the market is settled, before the engine looks again.
    account.source.prices["BTC"] = Decimal("94")
    account.paper.read_positions()
    account.paper.settle_market("BTC", Decimal("93"))

    # Something else filled has the fills read before the account is looked over.
    account.ask_open("ETH", "long", "30")
    account.step(1)

    assert (account.lot(stopped).status, account.lot(stopped).settled, near(account.lot(stopped).exit_price)) == ("closed", False, Decimal("94"))
    assert (account.lot(held).status, account.lot(held).settled, near(account.lot(held).exit_price)) == ("closed", True, Decimal("93"))
    account.run(60)
    assert account.codes("anomaly") == []


def test_lots_that_offset_one_another_are_in_no_fill_and_closed_once_told(account: Harness) -> None:
    long, short = account.opened("BTC", "long", "50", stop="95"), account.opened("BTC", "short", "50")
    elsewhere = account.opened("ETH", "long", "30")
    settled_at = account.clock.now
    account.clock.pass_seconds(1)
    assert account.paper.settle_market("BTC", Decimal("104")) == []
    account.run(5)
    assert [account.lot(lot_id).status for lot_id in (long, short)] == ["open", "open"]

    # Opened since, the market back: it is not of those settled.
    account.source.prices["BTC"] = Decimal("13")
    since = account.opened("BTC", "long", "26")
    assert account.engine.settle_offsetting("BTC", Decimal("104"), settled_at) == 2
    account.run(5)

    held = [account.lot(lot_id) for lot_id in (long, short)]
    assert [(lot.status, lot.settled, near(lot.exit_price), lot.date_closed) for lot in held] == [("closed", True, Decimal("104"), settled_at.replace(tzinfo=None))] * 2
    assert [account.lot(lot_id).status for lot_id in (since, elsewhere)] == ["open", "open"]
    assert account.held() == {"BTC": Decimal("2"), "ETH": Decimal("3")}
    assert account.codes("anomaly") == []


def test_lots_the_account_holds_are_left_to_their_fill(account: Harness) -> None:
    lot_id = account.opened("BTC", "long", "50")
    account.opened("BTC", "short", "30")

    assert account.engine.settle_offsetting("BTC", Decimal("104"), account.clock.now) == 0
    assert (account.lot(lot_id).status, account.held()) == ("open", {"BTC": Decimal("0.2")})


def test_two_sides_of_one_size_each_held_for_itself_offset_nothing(make) -> None:
    account = make(position_mode=PositionMode.HEDGE)
    long, short = account.opened("BTC", "long", "50"), account.opened("BTC", "short", "50")

    assert account.engine.settle_offsetting("BTC", Decimal("104"), account.clock.now) == 0
    assert [account.lot(lot_id).status for lot_id in (long, short)] == ["open", "open"]


def test_an_account_holding_both_sides_has_each_settled_by_its_own_fill(make) -> None:
    account = make(position_mode=PositionMode.HEDGE)
    long, short = account.opened("BTC", "long", "50"), account.opened("BTC", "short", "30")

    account.paper.settle_market("BTC", Decimal("104"))
    account.run(5)

    assert [(account.lot(lot_id).status, near(account.lot(lot_id).exit_price)) for lot_id in (long, short)] == [("closed", Decimal("104"))] * 2
    assert [(fill.side, fill.settlement, fill.booked) for fill in account.fills() if fill.settlement] == [("sell", True, True), ("buy", True, True)]
