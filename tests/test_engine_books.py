"""The books against the broker: what the account's owner does by hand, what nothing
explains, and what is asked that makes no sense."""

from __future__ import annotations

from decimal import Decimal

from harness import ACCOUNT, Harness, LotRow, near
from wexample_remote_market_broker import FillSide, PositionMode

from wexample_trading import OrderIntentAction


def test_a_closing_asked_before_the_lot_is_open_waits_for_it(account: Harness) -> None:
    account.broker.fail("place_order", after=True)
    lot_id = account.ask_open("BTC", "long", "50")
    account.step()
    account.ask_close(lot_id)

    account.run(10)

    assert account.lot(lot_id).status == "closed"
    assert account.held() == {}
    assert [intent.status for intent in account.intents(lot_id)] == ["done", "done"]


def test_a_doubt_is_looked_into_less_and_less_often_not_each_time_the_account_is_watched(account: Harness) -> None:
    account.opened("BTC", "long", "50", stop="95")
    state = account.paper.ledger.load("default")
    state.positions.clear()
    account.paper.ledger.save("default", state)
    fills, orders = account.sent("read_fills"), account.sent("read_order")

    account.run(600)

    # Ten minutes watched every three seconds: its fills and its resting order read again a dozen times, not two hundred.
    assert account.sent("read_positions") > 150
    assert 5 < account.sent("read_fills") - fills < 20
    assert account.sent("read_order") - orders < 20
    assert account.codes("anomaly") == ["position_mismatch"]


def test_a_fill_is_counted_once_however_often_it_is_read(account: Harness) -> None:
    account.opened("BTC", "long", "50")
    account.by_hand("BTC", FillSide.BUY, "0.2")

    account.run(30)
    account.restart()
    account.run(30)

    assert len(account.fills()) == 2
    assert [near(row.quantity) for row in account.lots(manual=True, status="open")] == [Decimal("0.2")]


def test_a_fill_showing_a_moment_after_its_order_is_no_mismatch(account: Harness) -> None:
    # Opened a second ago: the books and the broker are read at once, and agree.
    for _ in range(5):
        account.ask_open("BTC", "long", "30")
        account.step(1)
        account.ask_open("ETH", "short", "30")
        account.step(1)

    account.run(60)

    assert account.codes() == []
    assert account.held() == {"BTC": Decimal("1.5"), "ETH": Decimal("-15")}


def test_an_account_holding_both_sides_keeps_each_lot_on_its_own_side(make) -> None:
    account = make(position_mode=PositionMode.HEDGE)
    long = account.opened("BTC", "long", "50", stop="95")
    short = account.opened("BTC", "short", "30", stop="105")

    assert account.held() == {"BTC|long": Decimal("0.5"), "BTC|short": Decimal("-0.3")}
    # Each reduces its own side: both rest.
    assert account.resting() == [("stop_market", Decimal("0.3"), Decimal("105")), ("stop_market", Decimal("0.5"), Decimal("95"))]
    assert {order.positionSide for order in account.orders(long)} == {"long"}

    account.ask_close(short)
    account.run(3)

    assert account.lot(short).status == "closed"
    assert account.orders(short, purpose="exit")[0].reduceOnly is True
    assert account.held() == {"BTC|long": Decimal("0.5")}
    assert account.codes("anomaly") == []


def test_another_account_s_intents_and_lots_are_none_of_its_business(account: Harness) -> None:
    with account.factory.create_session() as session:
        row = LotRow(account="account-2", symbol="BTC", side="long", status="requested", notional=Decimal("50"))
        session.add(row)
        session.flush()
        other = row.id.hex
        intent = account._intent(other, OrderIntentAction.OPEN, {})
        intent.account = "account-2"
        session.add(intent)
        session.commit()

    account.run(5)

    assert account.lot(other).status == "requested"
    assert account.intents(other)[0].status == "pending"
    assert account.sent("place_order") == 0


def test_the_books_and_the_broker_agreeing_again_the_market_opens_again(account: Harness) -> None:
    account.opened("BTC", "long", "50")
    state = account.paper.ledger.load("default")
    kept = dict(state.positions)
    state.positions.clear()
    account.paper.ledger.save("default", state)
    account.run(45)
    assert account.engine.books_in_doubt() == {"BTC"}

    state = account.paper.ledger.load("default")
    state.positions.update(kept)
    account.paper.ledger.save("default", state)
    account.run(5)
    lot_id = account.ask_open("BTC", "long", "40")
    account.run(5)

    assert account.engine.books_in_doubt() == set()
    assert "position_mismatch" in account.codes("recovery")
    assert account.lot(lot_id).status == "open"


def test_what_is_asked_twice_or_of_nothing_is_ended_without_an_order(account: Harness) -> None:
    lot_id = account.opened("BTC", "long", "50")
    placed = account.sent("place_order")

    account.ask_rest(lot_id, stop="90")
    account.ask_rest(lot_id, stop="95")
    account.ask_close("0" * 32)
    account.step(1)

    assert [(intent.action, intent.status) for intent in account.intents(lot_id)] == [("open", "done"), ("rest", "superseded"), ("rest", "done")]
    assert account.intents("0" * 32)[0].status == "refused"
    assert account.resting() == [("stop_market", Decimal("0.5"), Decimal("95"))]

    account.ask_close(lot_id)
    account.ask_close(lot_id)
    account.step(1)
    account.ask_close(lot_id)
    account.ask_rest(lot_id, stop="96")
    account.step(1)

    assert account.lot(lot_id).status == "closed"
    assert [(intent.action, intent.status) for intent in account.intents(lot_id)][3:] == [("close", "done"), ("close", "superseded"), ("close", "done"), ("rest", "refused")]
    # One sale, whatever was asked.
    assert account.sent("place_order") == placed + 2
    assert account.held() == {}


def test_what_is_held_by_hand_is_closed_from_here_as_any_lot(account: Harness) -> None:
    account.opened("BTC", "long", "50")
    account.by_hand("BTC", FillSide.BUY, "0.2")
    account.run(5)
    [by_hand] = account.lots(manual=True, status="open")

    account.ask_close(by_hand.id.hex)
    account.run(3)

    assert account.lot(by_hand.id.hex).status == "closed"
    assert account.held() == {"BTC": Decimal("0.5")}


def test_what_nothing_explains_is_told_and_nothing_more_is_opened_on_that_market(account: Harness) -> None:
    lot_id = account.opened("BTC", "long", "50")

    # The books say half a coin; the broker holds none, and no fill says why.
    state = account.paper.ledger.load("default")
    state.positions.clear()
    account.paper.ledger.save("default", state)

    account.run(20)
    assert account.codes("anomaly") == []

    account.run(20)

    assert account.codes("anomaly") == ["position_mismatch"]
    assert account.engine.books_in_doubt() == {"BTC"}
    told = account.signals[-1]
    assert (told.fingerprint, told.context["held"], told.context["account"]) == ("BTC", "0", ACCOUNT)
    # Nothing was corrected: the lot is as it was.
    assert (account.lot(lot_id).status, near(account.lot(lot_id).quantity)) == ("open", Decimal("0.5"))

    # An opening there is refused, and says why; another market opens as ever; a closing still goes.
    there = account.ask_open("BTC", "long", "40")
    elsewhere = account.ask_open("ETH", "long", "40")
    account.ask_close(lot_id)
    account.run(5)

    assert account.lot(there).status == "failed"
    assert "held otherwise at the broker" in account.lot(there).error
    assert account.intents(there)[0].status == "refused"
    assert account.lot(elsewhere).status == "open"
    assert account.orders(lot_id, purpose="exit") != []


def test_what_the_owner_trades_by_hand_is_held_beyond_the_lots_not_a_mismatch(account: Harness) -> None:
    lot_id = account.opened("BTC", "long", "50")

    account.by_hand("BTC", FillSide.BUY, "0.2")
    account.by_hand("ETH", FillSide.SELL, "3")
    account.run(120)

    assert account.codes("anomaly") == []
    assert account.engine.books_in_doubt() == set()
    by_hand = {row.symbol: (row.side, near(row.quantity)) for row in account.lots(manual=True, status="open")}
    assert by_hand == {"BTC": ("long", Decimal("0.2")), "ETH": ("short", Decimal("3"))}
    # The lot is untouched: what was bought by hand is none of its business.
    assert (account.lot(lot_id).status, near(account.lot(lot_id).quantity)) == ("open", Decimal("0.5"))
    assert [(fill.order_id, fill.booked) for fill in account.fills() if fill.symbol == "ETH"] == [(None, True)]
