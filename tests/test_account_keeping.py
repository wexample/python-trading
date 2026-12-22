"""What keeps an account between two starts, and to one engine."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from harness import ACCOUNT, Harness
from wexample_remote_market_broker import (
    FillSide,
    MarketKind,
    OrderRequest,
    OrderType,
    PaperBroker,
)

from wexample_trading import EngineAccount, EngineHold
from wexample_trading.classes.account_lock import AccountLock
from wexample_trading.classes.engine_accounts import EngineAccounts
from wexample_trading.classes.orm_paper_ledger import OrmPaperLedger


def test_a_database_without_locks_grants_every_asking_and_an_account_s_lock_has_its_own_number(account: Harness) -> None:
    engine = account.factory.get_engine()

    assert AccountLock(account=ACCOUNT, engine=engine).acquire()
    assert AccountLock(account=ACCOUNT, engine=engine).acquire()
    assert AccountLock(account=ACCOUNT, engine=engine).key() == AccountLock(account=ACCOUNT, engine=engine).key()
    assert AccountLock(account=ACCOUNT, engine=engine).key() != AccountLock(account="another", engine=engine).key()
    assert -(2**63) <= AccountLock(account=ACCOUNT, engine=engine).key() < 2**63


def test_a_simulated_account_is_kept_in_the_database_from_one_start_to_the_next(account: Harness) -> None:
    ledger = OrmPaperLedger(sessions=account.factory.create_session)
    paper = PaperBroker(source=account.source, clock=account.clock, ledger=ledger, account=ACCOUNT)
    paper.place_order(OrderRequest(symbol="BTC", side=FillSide.BUY, quantity="0.5", kind=MarketKind.PERPETUAL, client_order_id="a" * 32))
    paper.place_order(OrderRequest(symbol="BTC", side=FillSide.SELL, quantity="0.5", type=OrderType.STOP_MARKET, trigger_price="95", reduce_only=True, client_order_id="b" * 32))

    again = PaperBroker(source=account.source, clock=account.clock, ledger=OrmPaperLedger(sessions=account.factory.create_session), account=ACCOUNT)

    assert [position.quantity for position in again.read_positions()] == [Decimal("0.5")]
    assert again.read_order("BTC", "b" * 32).is_open()
    assert again.read_order("BTC", "a" * 32).filled_quantity == Decimal("0.5")
    # Another account of the same database starts from nothing.
    assert PaperBroker(source=account.source, clock=account.clock, ledger=ledger, account="another").read_positions() == []

    account.source.prices["BTC"] = Decimal("94")
    assert again.read_positions() == []
    assert PaperBroker(source=account.source, clock=account.clock, ledger=ledger, account=ACCOUNT).read_order("BTC", "b" * 32).filled_quantity == Decimal("0.5")


def test_an_account_is_held_as_its_row_says_and_not_at_all_without_one(account: Harness) -> None:
    accounts = EngineAccounts()
    now = datetime.now(UTC).replace(tzinfo=None)
    with account.factory.create_session() as session:
        assert accounts.hold_of(session, ACCOUNT) is EngineHold.NONE
        assert accounts.engaged(session) == {}
        session.add(EngineAccount(account=ACCOUNT, hold="holding", dateUpdated=now))
        session.add(EngineAccount(account="watched", hold="observing", dateUpdated=now))
        session.add(EngineAccount(account="left", hold="none", dateUpdated=now))
        session.commit()

        assert accounts.is_held(session, ACCOUNT)
        assert not accounts.is_held(session, "watched") and not accounts.is_held(session, "left") and not accounts.is_held(session, "unknown")
        assert accounts.engaged(session) == {ACCOUNT: EngineHold.HOLDING, "watched": EngineHold.OBSERVING}
