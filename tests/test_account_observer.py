"""An account watched while something else runs it: read, compared, said — nothing done."""

from __future__ import annotations

from decimal import Decimal

from harness import ACCOUNT, Harness, SqlLotStore
from wexample_remote_market_broker import FillSide, OrderType

from wexample_trading.classes.account_observer import AccountObserver

ACTIONS = ("place_order", "cancel_order", "modify_order", "set_leverage")


def observer(account: Harness) -> AccountObserver:
    return AccountObserver(account=ACCOUNT, broker=account.broker, lots=SqlLotStore(), sessions=account.factory.create_session, clock=account.clock)


def watch(account: Harness, watching: AccountObserver, seconds: int) -> None:
    for _ in range(seconds):
        account.clock.pass_seconds(1)
        watching.step()


def lag(account: Harness, symbol: str, quantity: str | None) -> None:
    """What the broker holds of a market set by hand, behind the books' back: what they lag by."""
    state = account.paper.ledger.load("default")
    if quantity is None:
        state.positions.pop(symbol, None)
    else:
        state.positions[symbol] = {"quantity": quantity, "entry_price": "100"}
    account.paper.ledger.save("default", state)


def test_an_account_whose_books_agree_with_its_broker_is_said_so(account: Harness) -> None:
    account.left_by_another("BTC", "long", "0.5", stop="95", target="120")
    account.left_by_another("ETH", "short", "4", stop="11", rested=False)
    account.rested_by_another("BTC", FillSide.SELL, "0.2", OrderType.STOP_MARKET, "90")
    watching = observer(account)

    watch(account, watching, 300)

    report = watching.report()
    assert (report["mismatches"], report["stops"], report["differing_now"], report["silences"]) == (0, 0, [], 0)
    assert report["watches"] == 100
    assert (report["resting_matched"], report["resting_strays"], report["prices_bare"], report["books_beyond"]) == (2, 1, 1, 0)
    # It read, and did nothing else: no order, no lot, no fill written.
    assert not any(method in account.broker.calls for method in ACTIONS)
    assert account.orders() == [] and account.fills() == [] and account.intents("x") == []


def test_books_lagging_a_moment_are_counted_those_lagging_too_long_would_stop_an_engine(account: Harness) -> None:
    account.left_by_another("BTC", "long", "0.5")
    watching = observer(account)
    watch(account, watching, 10)

    # The broker says less than the books for twelve seconds: whatever runs the account has not written yet.
    lag(account, "BTC", "0.3")
    watch(account, watching, 12)
    lag(account, "BTC", "0.5")
    watch(account, watching, 10)

    report = watching.report()
    assert (report["mismatches"], report["stops"], report["differing_now"]) == (1, 0, [])
    assert 9 <= report["longest_mismatch"] <= 15

    # A minute this time: past what an engine waits.
    lag(account, "BTC", None)
    watch(account, watching, 60)

    report = watching.report()
    assert (report["mismatches"], report["stops"], report["differing_now"]) == (2, 1, ["BTC"])
    assert report["longest_mismatch"] >= 55
    assert not any(method in account.broker.calls for method in ACTIONS)


def test_a_broker_that_does_not_answer_is_counted_and_asked_less_often(account: Harness) -> None:
    account.left_by_another("BTC", "long", "0.5")
    watching = observer(account)
    account.broker.fail("read_positions", times=10_000)
    calls = len(account.broker.calls)

    watch(account, watching, 300)

    assert 3 <= watching.report()["silences"] <= 12
    assert len(account.broker.calls) - calls <= 12
