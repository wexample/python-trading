"""An account taken over from whatever ran it before: the journal made to say what is
already at the broker, and an engine started on it that sends nothing that was sent."""

from __future__ import annotations

from decimal import Decimal

from harness import ACCOUNT, Harness, SqlLotStore, near
from wexample_remote_market_broker import FillSide, OrderType

from wexample_trading.classes.account_takeover import AccountTakeover


def takeover(account: Harness) -> AccountTakeover:
    return AccountTakeover(account=ACCOUNT, broker=account.broker, lots=SqlLotStore(), sessions=account.factory.create_session, clock=account.clock)


def test_an_engine_started_on_an_account_taken_over_sends_nothing_that_was_sent(account: Harness) -> None:
    rested = account.left_by_another("BTC", "long", "0.5", stop="95", target="120")
    other = account.left_by_another("xyz:GOLD", "short", "2", stop="52", target="40")
    account.by_hand("ETH", FillSide.BUY, "3")
    resting = account.resting()

    takeover(account).apply()

    assert [(order.purpose, order.status, order.intent_id) for order in account.orders(rested)] == [("stop", "open", None), ("target", "open", None)]
    assert all(order.clientOrderId != order.id.hex for order in account.orders())
    assert [near(row.quantity) for row in account.lots(manual=True, status="open")] == [Decimal("3")]
    # What was traded before is history: kept, counted already.
    assert account.fills() != [] and all(fill.booked for fill in account.fills())

    account.restart()
    account.run(180)

    assert account.resting() == resting
    assert not any(method in account.broker.calls for method in ("place_order", "cancel_order", "modify_order"))
    assert account.codes() == []
    assert (near(account.lot(rested).resting_stop), near(account.lot(other).resting_target)) == (Decimal("95"), Decimal("40"))


def test_an_order_taken_over_is_moved_and_found_filled_under_the_name_it_had(account: Harness) -> None:
    lot_id = account.left_by_another("BTC", "long", "0.5", stop="95", target="120")
    takeover(account).apply()
    account.restart()
    [stop] = account.orders(lot_id, purpose="stop")

    account.ask_rest(lot_id, stop="97", target="120")
    account.run(3)

    assert account.resting() == [("stop_market", Decimal("0.5"), Decimal("97")), ("take_profit_market", Decimal("0.5"), Decimal("120"))]
    moved = account.orders(lot_id, purpose="stop")
    assert [(order.status, order.reason) for order in moved] == [("cancelled", "replaced"), ("open", None)]
    assert moved[1].replacedClientOrderId == stop.clientOrderId

    account.source.prices["BTC"] = Decimal("121")
    account.run(5)

    lot = account.lot(lot_id)
    assert (lot.status, near(lot.exit_price)) == ("closed", Decimal("121"))
    assert account.orders(lot_id, purpose="target")[0].status == "filled"
    assert account.resting() == [] and account.held() == {}
    assert account.codes("anomaly") == []


def test_two_lots_of_one_market_each_get_the_order_nearest_the_price_they_ask(account: Harness) -> None:
    low = account.left_by_another("BTC", "long", "0.5", stop="90")
    high = account.left_by_another("BTC", "long", "0.5", stop="96")

    plan = takeover(account).plan()

    assert {lot.id: near(order.trigger_price) for lot, _, order in plan["matched"]} == {low: Decimal("90"), high: Decimal("96")}
    assert plan["strays"] == [] and plan["bare"] == []


def test_what_taking_an_account_over_would_do_is_read_and_nothing_written(account: Harness) -> None:
    rested = account.left_by_another("BTC", "long", "0.5", stop="95", target="120")
    bare = account.left_by_another("ETH", "short", "4", stop="11", rested=False)
    # An order resting for no lot — a copy an earlier start left —, and a trade the owner made by hand.
    account.rested_by_another("BTC", FillSide.SELL, "0.2", OrderType.STOP_MARKET, "90")
    account.by_hand("xyz:GOLD", FillSide.BUY, "1")

    plan = takeover(account).plan()

    assert sorted((lot.id, purpose.value, near(order.trigger_price)) for lot, purpose, order in plan["matched"]) == sorted([(rested, "stop", Decimal("95")), (rested, "target", Decimal("120"))])
    assert [(order.symbol, near(order.quantity), near(order.trigger_price)) for order in plan["strays"]] == [("BTC", Decimal("0.2"), Decimal("90"))]
    assert [(lot.id, purpose.value) for lot, purpose in plan["bare"]] == [(bare, "stop")]
    assert {book: (near(held), near(said)) for book, (held, said) in plan["beyond"].items()} == {"xyz:GOLD": (Decimal("1"), Decimal("0"))}
    assert account.orders() == [] and account.fills() == []
    assert account.lots(manual=True) == []
    assert not any(method in account.broker.calls for method in ("place_order", "cancel_order", "modify_order", "set_leverage"))


def test_what_was_asked_and_rested_nowhere_is_rested_by_the_engine_and_a_stray_order_left(account: Harness) -> None:
    bare = account.left_by_another("ETH", "short", "4", stop="11", rested=False)
    account.left_by_another("BTC", "long", "0.5")
    stray = account.rested_by_another("BTC", FillSide.SELL, "0.2", OrderType.STOP_MARKET, "90")

    takeover(account).apply()
    account.restart()
    account.run(60)

    assert [(order.purpose, order.status) for order in account.orders(bare)] == [("stop", "open")]
    assert account.sent("place_order") == 1
    # The stray one is none of the journal's: told when the account was taken over, and left.
    assert account.paper.read_order("BTC", stray).is_open()
    assert account.sent("cancel_order") == 0


def test_what_was_asked_before_the_account_was_the_engine_s_is_acted_on_by_no_one(account: Harness) -> None:
    lot_id = account.left_by_another("BTC", "long", "0.5")
    other = account.left_by_another("ETH", "long", "4")
    # Asked of whatever ran the account before, and never answered.
    account.ask_close(lot_id)
    account.clock.pass_seconds(60)
    given = account.clock.now
    account.clock.pass_seconds(5)
    # Asked since the account is the engine's, before its first step.
    account.ask_close(other)
    taking = takeover(account)
    assert not taking.taken()

    taking.apply(asked_before=given)
    account.restart()
    account.run(30)

    assert taking.taken()
    [stale] = account.intents(lot_id)
    assert (stale.status, stale.reason) == ("superseded", "Asked before the engine held the account.")
    assert account.lot(lot_id).status == "open"
    assert (account.intents(other)[0].status, account.lot(other).status) == ("done", "closed")
    assert account.held() == {"BTC": Decimal("0.5")}
    # Started again later, it ends nothing that was asked since.
    account.ask_close(lot_id)
    assert taking.end_stale(given) == 0


def test_a_lot_asked_of_whatever_ran_the_account_before_and_never_opened_is_said_failed(account: Harness) -> None:
    from harness import LotRow

    kept = account.left_by_another("ETH", "long", "4")
    with account.factory.create_session() as session:
        # Asked on the lot itself, as an account was asked before it had an engine: no intent says it.
        asked = LotRow(account=ACCOUNT, symbol="BTC", side="long", status="requested", notional=Decimal("50"))
        session.add(asked)
        session.commit()
        lot_id = asked.id.hex
    # Asked of the engine, a moment before it starts: that one is its own to open.
    own = account.ask_open("BTC", "long", "30")

    takeover(account).apply()
    account.restart()
    account.run(10)

    lot = account.lot(lot_id)
    assert (lot.status, lot.error) == ("failed", "Asked before the engine held the account.")
    assert (account.lot(own).status, account.lot(kept).status) == ("open", "open")
    assert account.held() == {"BTC": Decimal("0.3"), "ETH": Decimal("4")}
