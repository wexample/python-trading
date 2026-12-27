"""What an intent becomes: a lot opened, closed, its prices resting — and what the broker refuses."""

from __future__ import annotations

from decimal import Decimal

from harness import Harness, near


def test_a_closing_refused_is_not_sent_again_at_each_asking(account: Harness) -> None:
    # xyz:MU, 22/12/2026: a lot worth a little under ten dollars, its closing refused, asked again at each of the
    # runner's looks — four to six orders a minute, each refused.
    lot_id = account.opened("BTC", "long", "50")
    placed = account.sent("place_order")
    account.broker.refuse("place_order", "Order must have minimum value of $10.", times=10_000)

    for second in range(600):
        # A decider asking it closed whenever it is open again, as the runner does.
        if second % 15 == 0 and account.lot(lot_id).status == "open":
            account.ask_close(lot_id)
        account.step(1)

    # Sent again later and later — eleven seconds, twenty-two, forty-four… —, never at the asking's pace.
    assert account.sent("place_order") - placed <= 7
    lot = account.lot(lot_id)
    assert lot.status in ("open", "closing") and lot.error == "Order must have minimum value of $10."
    assert account.held() == {"BTC": Decimal("0.5")}

    # It goes through once the broker takes it: closed.
    account.broker.faults.clear()
    account.run(900)
    if account.lot(lot_id).status == "open":
        account.ask_close(lot_id)
        account.run(5)
    assert account.lot(lot_id).status == "closed"


def test_a_closing_the_broker_refuses_leaves_the_lot_open_and_says_why(account: Harness) -> None:
    lot_id = account.opened("BTC", "long", "50")
    account.broker.refuse("place_order", "Market is closed.")

    account.ask_close(lot_id)
    account.run(60)

    lot = account.lot(lot_id)
    assert (lot.status, lot.error, near(lot.quantity)) == ("open", "Market is closed.", Decimal("0.5"))
    assert [intent.status for intent in account.intents(lot_id)] == ["done", "refused"]
    assert account.sent("place_order") == 2

    # Asked again, it goes through.
    account.ask_close(lot_id)
    account.step(1)
    assert account.lot(lot_id).status == "closed"


def test_a_lot_asked_closed_is_sold_for_what_it_holds(account: Harness) -> None:
    lot_id = account.opened("BTC", "long", "50")
    account.source.prices["BTC"] = Decimal("110")

    account.ask_close(lot_id)
    account.step(1)

    lot = account.lot(lot_id)
    assert (lot.status, near(lot.quantity), near(lot.exit_price)) == ("closed", Decimal("0"), Decimal("110"))
    exit_order = account.orders(lot_id, purpose="exit")[0]
    assert (exit_order.status, exit_order.side, exit_order.reduceOnly, near(exit_order.quantity)) == ("filled", "sell", True, Decimal("0.5"))
    assert [intent.status for intent in account.intents(lot_id)] == ["done", "done"]
    assert account.held() == {}
    assert near(account.lot(lot_id).fees) == Decimal("0.105")


def test_a_lot_asked_is_opened_at_the_market_and_its_intent_done(account: Harness) -> None:
    lot_id = account.ask_open("BTC", "long", "50")

    account.step()

    lot = account.lot(lot_id)
    assert (lot.status, near(lot.quantity), near(lot.entry_price), lot.error) == ("open", Decimal("0.5"), Decimal("100"), None)
    [order] = account.orders(lot_id)
    assert (order.purpose, order.status, order.side, order.type, order.reduceOnly) == ("entry", "filled", "buy", "market", False)
    assert order.clientOrderId == order.id.hex
    assert order.externalId is not None and order.dateClosed is not None
    [intent] = account.intents(lot_id)
    assert (intent.status, order.intent_id) == ("done", intent.id)
    assert account.held() == {"BTC": Decimal("0.5")}
    # What its order paid, read from the account's fills.
    [fill] = account.fills()
    assert (fill.order_id, fill.booked) == (order.id, True)
    assert near(account.lot(lot_id).fees) == Decimal("0.05")
    assert account.sent("place_order") == 1


def test_a_lot_closed_from_here_has_what_rests_for_it_taken_off_first(account: Harness) -> None:
    lot_id = account.opened("BTC", "long", "50", stop="95", target="120")

    account.ask_close(lot_id)
    account.step(1)

    assert account.lot(lot_id).status == "closed"
    assert account.resting() == []
    assert account.held() == {}
    assert account.broker.calls.index("cancel_order") < len(account.broker.calls) - 1 - account.broker.calls[::-1].index("place_order")


def test_a_market_s_leverage_is_set_by_the_first_lot_held_there_alone(account: Harness) -> None:
    first = account.ask_open("BTC", "long", "50", leverage=3)
    account.step()
    second = account.ask_open("BTC", "long", "50", leverage=5)
    account.step(1)

    assert (account.lot(first).status, account.lot(second).status) == ("open", "open")
    assert account.paper.read_leverage("BTC") == 3
    assert account.sent("set_leverage") == 1


def test_a_price_no_longer_asked_is_taken_off(account: Harness) -> None:
    lot_id = account.opened("BTC", "long", "50", stop="95", target="120")

    account.ask_rest(lot_id, stop="95", target=None)
    account.step(1)

    assert account.resting() == [("stop_market", Decimal("0.5"), Decimal("95"))]
    target = account.orders(lot_id, purpose="target")[0]
    assert (target.status, target.reason) == ("cancelled", "taken off")
    lot = account.lot(lot_id)
    assert (near(lot.resting_stop), lot.resting_target, lot.resting_error) == (Decimal("95"), None, None)


def test_a_price_the_broker_refuses_to_rest_is_said_and_asked_again_later_less_and_less_often(account: Harness) -> None:
    lot_id = account.opened("BTC", "long", "50")
    placed = account.sent("place_order")

    # A stop above the price: set off already. Its target is none of that: it rests.
    account.ask_rest(lot_id, stop="101", target="120")
    account.run(120)

    lot = account.lot(lot_id)
    assert (lot.resting_error, lot.resting_stop, near(lot.resting_target), lot.status) == ("Invalid TP/SL price.", None, Decimal("120"), "open")
    assert account.resting() == [("take_profit_market", Decimal("0.5"), Decimal("120"))]
    assert account.sent("place_order") == placed + 2

    # Asked again a quarter of an hour on, then half an hour after that: three askings in an hour, not one a step.
    account.run(3600, every=30)
    assert account.sent("place_order") == placed + 4

    # The price gone over it, the stop is one the broker takes: at its next turn it rests, and nothing is said any more.
    account.source.prices["BTC"] = Decimal("103")
    account.run(3600, every=30)

    lot = account.lot(lot_id)
    assert (lot.resting_error, near(lot.resting_stop), near(lot.resting_target)) == (None, Decimal("101"), Decimal("120"))
    assert account.sent("place_order") == placed + 5


def test_a_resting_price_is_moved_in_one_action_once_it_is_far_enough(account: Harness) -> None:
    lot_id = account.opened("BTC", "long", "50", stop="95")
    placed = account.sent("place_order")

    # A hair off: left where it rests.
    account.ask_rest(lot_id, stop="95.05")
    account.step(1)
    assert account.resting() == [("stop_market", Decimal("0.5"), Decimal("95"))]
    assert account.sent("modify_order") == 0

    account.ask_rest(lot_id, stop="96")
    account.step(1)

    assert account.resting() == [("stop_market", Decimal("0.5"), Decimal("96"))]
    assert (account.sent("modify_order"), account.sent("place_order"), account.sent("cancel_order")) == (1, placed, 0)
    old, new = account.orders(lot_id, purpose="stop")
    assert (old.status, old.reason, new.status, new.replacedClientOrderId) == ("cancelled", "replaced", "open", old.clientOrderId)
    assert near(account.lot(lot_id).resting_stop) == Decimal("96")
    assert account.lot(lot_id).resting_error is None


def test_a_short_is_sold_then_bought_back(account: Harness) -> None:
    lot_id = account.opened("ETH", "short", "40")

    assert account.held() == {"ETH": Decimal("-4")}
    account.ask_close(lot_id)
    account.step(1)

    assert account.lot(lot_id).status == "closed"
    assert account.orders(lot_id, purpose="exit")[0].side == "buy"
    assert account.held() == {}


def test_a_size_is_rounded_up_to_the_market_s_step_and_kept_over_its_smallest_order(account: Harness) -> None:
    # 33 dollars at 100: 0.33, a step of 0.001 — as it is. 5 dollars: under the smallest order, sent as 10.5.
    exact, small = account.ask_open("BTC", "long", "33.05"), account.ask_open("BTC", "long", "5")

    account.step()

    assert near(account.lot(exact).quantity) == Decimal("0.331")
    assert near(account.lot(small).quantity) == Decimal("0.105")


def test_an_order_sent_too_late_to_be_taken_is_sent_again_at_its_turn(account: Harness) -> None:
    from wexample_remote_market_broker import RefusalKind

    account.broker.refuse("place_order", "Action already expired", kind=RefusalKind.EXPIRED)
    lot_id = account.ask_open("BTC", "long", "50")

    account.step()

    # Not looked at by the broker: the lot is still asked, nothing given up.
    assert account.lot(lot_id).status == "requested" and account.lot(lot_id).error is None
    assert [order.status for order in account.orders(lot_id)] == ["refused"]
    account.run(account.settings.pace)
    assert account.lot(lot_id).status == "open"
    assert [order.status for order in account.orders(lot_id)] == ["refused", "filled"]


def test_an_order_the_broker_refuses_is_said_on_its_lot_and_not_sent_again(account: Harness) -> None:
    account.broker.refuse("place_order", "Insufficient margin to place order.")
    lot_id = account.ask_open("BTC", "long", "50")

    account.run(120)

    lot = account.lot(lot_id)
    assert (lot.status, lot.error) == ("failed", "Insufficient margin to place order.")
    assert [order.status for order in account.orders(lot_id)] == ["refused"]
    assert account.intents(lot_id)[0].status == "refused"
    assert account.sent("place_order") == 1


def test_the_prices_asked_rest_at_the_broker_only_ever_reducing(account: Harness) -> None:
    lot_id = account.opened("BTC", "long", "50", stop="95", target="120")

    assert account.resting() == [("stop_market", Decimal("0.5"), Decimal("95")), ("take_profit_market", Decimal("0.5"), Decimal("120"))]
    lot = account.lot(lot_id)
    assert (near(lot.stop_price), near(lot.target_price), near(lot.resting_stop), near(lot.resting_target)) == (Decimal("95"), Decimal("120"), Decimal("95"), Decimal("120"))
    assert all(order.reduceOnly and order.status == "open" for order in account.orders(lot_id) if order.purpose in ("stop", "target"))



def test_twenty_entries_asked_at_once_are_all_taken_however_long_each_takes_to_send(account: Harness, monkeypatch) -> None:
    # Friday 25/12/2026, 20:00: thirteen entries asked in the same second, each read and sent in turn, a second and
    # a half each — the last four sent past an expiry counted from the step's start, refused « Action already expired ».
    reading = type(account.broker).read_price

    def slow(broker, symbol):
        account.clock.pass_seconds(2)
        return reading(broker, symbol)

    monkeypatch.setattr(type(account.broker), "read_price", slow)
    lots = [account.ask_open(("BTC", "ETH", "xyz:GOLD")[at % 3], ("long", "short")[at % 2], "20") for at in range(20)]

    account.step()

    # Forty seconds to send them all, each one sent with the whole of its expiry still before it.
    assert [account.lot(lot_id).status for lot_id in lots] == ["open"] * 20
    assert {order.status for order in account.orders(purpose="entry")} == {"filled"}


def test_what_the_broker_cannot_do_is_refused_before_anything_is_sent(account: Harness, make) -> None:
    lent = account.ask_open("BTC", "long", "50", leverage=25)
    unknown = account.ask_open("DOGE", "long", "50")

    account.step()

    assert (account.lot(lent).status, account.lot(lent).error) == ("failed", "hyperliquid_paper lends 20× at most.")
    assert (account.lot(unknown).status, account.lot(unknown).error) == ("failed", "DOGE is not one of the broker's markets.")
    assert [intent.status for intent in account.intents(lent) + account.intents(unknown)] == ["refused", "refused"]
    assert account.sent("place_order") == 0
