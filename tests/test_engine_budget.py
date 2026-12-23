"""What the account may send: its allowance of actions, and a broker that does not answer."""

from __future__ import annotations

from decimal import Decimal

from harness import Harness, near
from wexample_remote_market_broker import RefusalKind

from wexample_trading.classes.engine_settings import EngineSettings


def test_a_broker_that_does_not_answer_is_asked_less_and_less_often(account: Harness) -> None:
    lot_id = account.opened("BTC", "long", "50", stop="95")
    calls = len(account.broker.calls)
    account.broker.fail("read_positions", times=10_000)
    account.broker.fail("read_order", times=10_000)

    account.run(600)

    # Ten minutes at a step a second: a few dozen readings, not six hundred.
    assert len(account.broker.calls) - calls < 40
    assert account.codes("failure") == ["broker_silent"]
    assert account.lot(lot_id).status == "open"

    account.broker.faults.clear()
    account.run(70)

    assert "broker_silent" in account.codes("recovery")


def test_a_reading_the_account_has_no_share_left_for_stops_the_pass_and_is_no_silence(account: Harness) -> None:
    lot_id = account.opened("BTC", "long", "50")
    account.opened("ETH", "long", "40")
    watched = account.sent("read_positions")
    account.broker.throttle("read_positions", times=5)

    account.ask_close(lot_id)
    account.run(30)

    # Nothing was wrong with the broker: nothing told, no pause — the account watched again three seconds
    # later, as ever —, and what was asked was done.
    assert account.codes("failure") == []
    assert account.sent("read_positions") - watched >= 9
    assert account.lot(lot_id).status == "closed"


def test_a_refusal_saying_the_account_sent_too_much_loses_nothing(account: Harness) -> None:
    account.broker.refuse("place_order", "Too many cumulative requests sent.", RefusalKind.RATE_LIMITED)
    first, second = account.ask_open("BTC", "long", "50"), account.ask_open("ETH", "long", "40")

    account.step()

    # Refused, not failed: left asked, and the account paced from now.
    assert (account.lot(first).status, account.lot(second).status) == ("requested", "requested")
    assert account.orders(first)[0].status == "refused"
    assert account.engine.is_paced()
    assert account.sent("place_order") == 1

    account.run(60)

    assert (account.lot(first).status, account.lot(second).status) == ("open", "open")
    assert (near(account.lot(first).quantity), near(account.lot(second).quantity)) == (Decimal("0.5"), Decimal("4"))
    assert [intent.status for intent in account.intents(first) + account.intents(second)] == ["done", "done"]


def test_a_silent_broker_holds_back_nothing_once_it_answers_again(account: Harness) -> None:
    account.broker.fail("read_price", times=3)
    lot_id = account.ask_open("BTC", "long", "50")

    account.run(60)

    assert (account.lot(lot_id).status, account.sent("place_order")) == ("open", 1)


def test_its_allowance_spent_the_account_sends_one_action_at_a_time_what_closes_first(make) -> None:
    account = make(allowance=10_000, settings=EngineSettings(allowance_margin=2, allowance_reserve=4, allowance_every=30.0))
    held = account.opened("BTC", "long", "50", stop="95", target="120")

    # Two actions left: read at the broker, the account is paced before the broker refuses anything.
    account.left(2)
    account.run(40)
    assert account.engine.is_paced()
    assert "allowance_spent" in account.codes("anomaly")

    # Asked at the same moment: an opening, a price moved, and a closing.
    opened = account.ask_open("ETH", "long", "40")
    account.ask_rest(held, stop="97", target="120")
    account.ask_close(held)
    moments: list[tuple[float, str]] = []
    seen = len(account.broker.calls)
    for _ in range(120):
        account.step(1)
        for method in account.broker.calls[seen:]:
            if method in ("place_order", "cancel_order", "modify_order", "set_leverage"):
                moments.append((account.clock.now.timestamp(), method))
        seen = len(account.broker.calls)

    # What closes went first: the sale itself, before what rested for it came off, before the opening.
    assert moments[0][1] == "place_order"
    assert account.orders(held, purpose="exit")[0].dateCreated < min(order.dateCreated for order in account.orders(opened))
    # Paced, the next action waited its turn.
    assert moments[1][0] - moments[0][0] >= 11
    assert account.lot(held).status == "closed"
    assert account.lot(opened).status == "open"
    assert account.resting() == []
    assert account.held() == {"ETH": Decimal("4")}
    # Nothing was refused on the way: the engine's pacing came before the broker's.
    assert all(order.status != "refused" for order in account.orders())
    # What it traded since earned its allowance back.
    assert not account.engine.is_paced()
    assert "allowance_spent" in account.codes("recovery")


def test_under_its_reserve_a_resting_price_is_moved_only_once_it_is_far_off(make) -> None:
    account = make(allowance=10_000, settings=EngineSettings(allowance_margin=10, allowance_reserve=500, allowance_every=30.0))
    lot_id = account.opened("BTC", "long", "50", stop="95")

    # 0.2 % off, with plenty left: moved.
    account.ask_rest(lot_id, stop="95.19")
    account.run(5)
    assert account.sent("modify_order") == 1

    # Under the reserve, not spent: the same 0.2 % is left where it rests.
    account.left(400)
    account.run(40)
    assert not account.engine.is_paced()
    account.ask_rest(lot_id, stop="95.38")
    account.run(5)
    assert account.sent("modify_order") == 1

    account.ask_rest(lot_id, stop="95.6")
    account.run(5)
    assert account.sent("modify_order") == 2


def test_what_is_asked_is_done_before_the_account_is_looked_over(account: Harness) -> None:
    lot_id = account.opened("BTC", "long", "50")
    account.opened("ETH", "long", "40")
    account.run(10)
    account.ask_close(lot_id)
    account.broker.calls.clear()

    account.step(5)

    assert account.lot(lot_id).status == "closed"
    assert account.broker.calls.index("place_order") < account.broker.calls.index("read_positions")


def test_with_no_reading_to_spare_the_account_is_not_looked_over_and_what_is_asked_is_still_done(account: Harness) -> None:
    lot_id = account.opened("BTC", "long", "50", stop="95")
    entering = account.ask_open("ETH", "long", "40")
    account.broker.spare = False
    watched, audited = account.sent("read_positions"), account.sent("read_open_orders")

    account.ask_close(lot_id)
    account.run(120)

    # What the account may still read is kept for what it has to do: opening, taking off, closing.
    assert (account.sent("read_positions"), account.sent("read_open_orders")) == (watched, audited)
    assert (account.lot(entering).status, account.lot(lot_id).status) == ("open", "closed")
    assert account.resting() == []

    # Readings to spare again: looked over as before.
    account.broker.spare = True
    account.run(120)
    assert account.sent("read_positions") > watched
