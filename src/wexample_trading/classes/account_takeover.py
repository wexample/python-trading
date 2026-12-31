from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, ClassVar

from uuid_utils.compat import uuid7
from wexample_helpers.classes.base_class import BaseClass
from wexample_helpers.classes.field import public_field
from wexample_helpers.decorator.base_class import base_class
from wexample_remote_market_broker.classes.abstract_fill_reader import (
    AbstractFillReader,
)
from wexample_remote_market_broker.enums.position_mode import PositionMode

from wexample_trading.classes.abstract_lot_store import AbstractLotStore
from wexample_trading.classes.engine_settings import EngineSettings
from wexample_trading.classes.order_journal import OrderJournal
from wexample_trading.entity.fill import Fill
from wexample_trading.entity.order import Order
from wexample_trading.enums.lot_status import LotStatus
from wexample_trading.enums.order_intent_action import OrderIntentAction
from wexample_trading.enums.order_intent_status import OrderIntentStatus
from wexample_trading.enums.order_journal_status import OrderJournalStatus
from wexample_trading.enums.order_purpose import OrderPurpose
from wexample_trading.helper.lots import (
    books_of,
    differing_books,
    held_of,
    match_resting,
)

# Why what was asked of whatever ran an account before is ended, or failed.
REASON_ASKED_BEFORE = "Asked before the engine held the account."


@base_class
class AccountTakeover(BaseClass):
    """An account taken over from whatever ran it before the engine: the journal
    made to say what is already there, so that the engine's first step finds
    nothing to do that was done.

    - The orders resting at the broker for the lots open are written in the
      journal, each under the name it already has there, for the lot and the
      price it rests for (`match_resting`): the engine finds them, and rests
      none again beside them.
    - The account's recent fills are kept as counted already: they are history,
      whoever's they were.
    - What the broker holds beyond the lots is written as held by hand, so that
      the books say what the broker holds from the first step on.
    - What was asked before the account was the engine's and not answered is
      ended: an engine acts on nothing decided before it was given the account.
      A lot asked then and never opened is said failed: nothing else will
      open it, and left as asked it would count as held for ever.

    `plan()` reads and writes nothing: what taking the account over would do,
    to look at as long before as wanted. `apply()` does it, once, with no engine
    running the account — it sends nothing to the broker either: an order
    resting there for no lot is told, and left."""

    # How far back the account's fills are kept as history, in seconds.
    FILLS_BACK: ClassVar[float] = 86400.0
    account: str = public_field(description="The account taken over, as the application names it.")
    broker: Any = public_field(description="The account at its broker: read, never acted on.")
    clock: Callable[[], datetime] = public_field(factory=lambda: (lambda: datetime.now(UTC)), description="What time it is.")
    logger: logging.Logger = public_field(factory=lambda: logging.getLogger("wexample_trading"), description="Where it says what it does.")
    lots: AbstractLotStore = public_field(description="Where the application keeps its lots.")
    position_mode: PositionMode = public_field(default=PositionMode.NET, description="How the account holds positions at its broker.")
    sessions: Callable[[], Any] = public_field(description="What opens a session on the database the journal and the lots are in.")
    settings: EngineSettings = public_field(factory=EngineSettings, description="What counts as nothing.")

    def apply(self, asked_before: datetime | None = None) -> dict[str, Any]:
        """The account taken over: what `plan()` said, written; and what was asked
        before `asked_before`, ended."""
        plan = self.plan()
        now = self.clock()
        at = now.astimezone(UTC).replace(tzinfo=None)
        fills = self.broker.read_fills(now - timedelta(seconds=self.FILLS_BACK)) if isinstance(self.broker, AbstractFillReader) else []
        if asked_before is not None:
            self.end_stale(asked_before)
        journal = OrderJournal(account=self.account)
        with self.sessions() as session:
            opening = {intent.subject for intent in journal.pending_intents(session) if intent.action == OrderIntentAction.OPEN.value}
            for lot in self.lots.find_working(session, self.account):
                if lot.status is LotStatus.REQUESTED and lot.id not in opening:
                    self.lots.failed(session, lot.id, REASON_ASKED_BEFORE)
            resting: dict[str, dict[str, Decimal | None]] = {}
            adopted: dict[str, Any] = {}
            for lot, purpose, order in plan["matched"]:
                order_id = uuid7()
                adopted[order.external_id] = order_id
                session.add(Order(
                    id=order_id,
                    account=self.account,
                    subject=lot.id,
                    purpose=purpose.value,
                    symbol=order.symbol,
                    side=order.side.value,
                    type=order.type.value,
                    quantity=order.quantity,
                    triggerPrice=order.trigger_price,
                    reduceOnly=order.reduce_only,
                    positionSide=None if order.position_side is None else order.position_side.value,
                    clientOrderId=order.client_order_id,
                    externalId=order.external_id,
                    status=OrderJournalStatus.OPEN.value,
                    filledQuantity=order.filled_quantity,
                    fees=Decimal(0),
                    dateCreated=at,
                ))
                resting.setdefault(lot.id, {OrderPurpose.STOP.value: None, OrderPurpose.TARGET.value: None})[purpose.value] = order.trigger_price
            for lot_id, levels in resting.items():
                self.lots.resting(session, lot_id, levels[OrderPurpose.STOP.value], levels[OrderPurpose.TARGET.value])
            known = journal.known_fill_ids(session, [fill.external_id for fill in fills])
            for fill in fills:
                if fill.external_id in known:
                    continue
                known.add(fill.external_id)
                session.add(Fill(
                    account=self.account,
                    order_id=adopted.get(fill.order_id),
                    externalId=fill.external_id,
                    externalOrderId=fill.order_id,
                    symbol=fill.symbol,
                    side=fill.side.value,
                    quantity=fill.quantity,
                    price=fill.price,
                    fee=fill.fee,
                    feeCurrencyCode=fill.fee_currency_code,
                    realizedPnl=fill.realized_pnl,
                    settlement=fill.settlement,
                    dateExecuted=fill.date_executed.astimezone(UTC).replace(tzinfo=None),
                    booked=True,
                ))
            for fill in journal.unbooked_fills(session):
                fill.booked = True
            for book, (held, said) in plan["beyond"].items():
                symbol = book.split("|")[0]
                price = plan["prices"].get(symbol)
                if price is None:
                    price = self.broker.read_price(symbol)
                self.lots.manual_moved(session, self.account, symbol, None, held - said, price, at)
            session.commit()
        for order in plan["strays"]:
            self.logger.warning("An order rests at the broker for no lot open, left as it is: %s %s %s at %s", order.symbol, order.type.value, order.quantity, order.trigger_price)
        return plan

    def end_stale(self, asked_before: datetime) -> int:
        """What was asked before that moment — before the account was the engine's —
        and never answered, ended: how many. Asked of whatever ran the account
        then, it is not the engine's to act on, however long after."""
        at = self.clock().astimezone(UTC).replace(tzinfo=None)
        before = asked_before.astimezone(UTC).replace(tzinfo=None) if asked_before.tzinfo is not None else asked_before
        journal = OrderJournal(account=self.account)
        with self.sessions() as session:
            stale = [intent for intent in journal.pending_intents(session) if intent.dateCreated < before]
            for intent in stale:
                intent.status = OrderIntentStatus.SUPERSEDED.value
                intent.reason = REASON_ASKED_BEFORE
                intent.dateClosed = at
            session.commit()
        return len(stale)

    def plan(self) -> dict[str, Any]:
        """What taking the account over would do: the orders it would take as resting
        for a lot, those resting for none, the prices asked that nothing rests
        at, what the broker holds that the books do not say, and how many
        intents wait."""
        journal = OrderJournal(account=self.account)
        with self.sessions() as session:
            lots = self.lots.find_working(session, self.account)
            known = {order.clientOrderId for order in journal.live_orders(session)}
            pending = len(journal.pending_intents(session))
        resting = [order for order in self.broker.read_open_orders() if order.client_order_id not in known]
        positions = self.broker.read_positions()
        matched, strays, bare = match_resting(lots, resting, self.settings.dust)
        return {
            "matched": matched,
            "strays": strays,
            "bare": bare,
            "beyond": differing_books(held_of(positions, self.position_mode), books_of(lots, self.position_mode), self.settings.dust),
            "prices": {position.symbol: position.mark_price or position.entry_price for position in positions},
            "pending": pending,
        }

    def taken(self) -> bool:
        """Whether the journal already knows the account: an order or a fill of it is
        there. One it knows is not taken over again."""
        journal = OrderJournal(account=self.account)
        with self.sessions() as session:
            return journal.knows_account(session)
