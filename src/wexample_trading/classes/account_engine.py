from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any, TypeVar
from uuid import UUID

from uuid_utils.compat import uuid7
from wexample_helpers.classes.base_class import BaseClass
from wexample_helpers.classes.field import public_field
from wexample_helpers.classes.private_field import private_field
from wexample_helpers.decorator.base_class import base_class
from wexample_remote_market_broker.classes.abstract_capability_reader import AbstractCapabilityReader
from wexample_remote_market_broker.classes.abstract_fill_reader import AbstractFillReader
from wexample_remote_market_broker.classes.abstract_leverage_gateway import AbstractLeverageGateway
from wexample_remote_market_broker.classes.abstract_market_list_reader import AbstractMarketListReader
from wexample_remote_market_broker.classes.order_request import OrderRequest
from wexample_remote_market_broker.enums.fill_side import FillSide
from wexample_remote_market_broker.enums.market_kind import MarketKind
from wexample_remote_market_broker.enums.order_status import OrderStatus
from wexample_remote_market_broker.enums.order_type import OrderType
from wexample_remote_market_broker.enums.position_mode import PositionMode
from wexample_remote_market_broker.enums.position_side import PositionSide
from wexample_remote_market_broker.enums.refusal_kind import RefusalKind
from wexample_remote_market_broker.exception.broker_exception import BrokerException
from wexample_remote_market_broker.exception.broker_refusal_exception import BrokerRefusalException

from wexample_trading.classes.abstract_lot_store import AbstractLotStore
from wexample_trading.classes.action_budget import ActionBudget
from wexample_trading.classes.engine_settings import EngineSettings
from wexample_trading.classes.order_journal import OrderJournal
from wexample_trading.const.journal import (
    CLOSING_PURPOSES,
    HELD_LOT_STATUSES,
    LIVE_ORDER_STATUSES,
    PARAMETER_STOP,
    PARAMETER_TARGET,
    REASON_LOST,
    REASON_REPLACED,
    REASON_TAKEN_OFF,
    RESTING_PURPOSES,
)
from wexample_trading.const.signals import (
    SIGNAL_ALLOWANCE_SPENT,
    SIGNAL_BROKER_SILENT,
    SIGNAL_ORDER_LOST,
    SIGNAL_ORPHAN_FILL,
    SIGNAL_POSITION_MISMATCH,
)
from wexample_trading.entity.fill import Fill
from wexample_trading.entity.order import Order
from wexample_trading.entity.order_intent import OrderIntent
from wexample_trading.enums.lot_status import LotStatus
from wexample_trading.enums.order_intent_action import OrderIntentAction
from wexample_trading.enums.order_intent_status import OrderIntentStatus
from wexample_trading.enums.order_journal_status import OrderJournalStatus
from wexample_trading.enums.order_purpose import OrderPurpose
from wexample_trading.exception.broker_silent_exception import BrokerSilentException
from wexample_trading.helper.lots import average_price, net_of, opening_quantity, reduces, to_step

if TYPE_CHECKING:
    from sqlalchemy.orm import Session
    from wexample_remote_market_broker.classes.account_order import AccountOrder
    from wexample_remote_market_broker.classes.listed_market import ListedMarket

    from wexample_trading.classes.lot import Lot

T = TypeVar("T")

# What each kind of step comes before, paced or not: what closes, what opens, what is to take off, what is to
# rest, what is to move.
FIRST, OPENING, TAKING_OFF, RESTING, MOVING = range(5)

# The longest an action that changed nothing waits before it is tried again.
LONGEST_WAIT = 3600.0


def naive(moment: datetime) -> datetime:
    """A moment as the journal's tables keep it: its wall time in UTC, no zone."""
    return moment.astimezone(UTC).replace(tzinfo=None) if moment.tzinfo is not None else moment


@base_class
class AccountEngine(BaseClass):
    """The engine of one account at a broker: the only one acting there, and the
    only one writing what the account holds.

    Whoever decides — a page, a strategy — writes intents (`OrderIntent`) about
    lots and nothing else. At each `step()`, the engine reads what is asked
    (the intents, the lots), what it sent (the journal's orders) and what the
    broker holds, and does what brings the three together — no more. It keeps
    no progress of its own: started again, it reads the same things and goes
    on where it was.

    What makes an order sent once and only once:

    - an order is written in the journal, under a name of its own, before it is
      sent; no other is sent for the same purpose while its fate is not known;
    - an answer lost is not a refusal: the order is read back at the broker by
      its name, and said lost only once what sent it has expired there;
    - an order ended and what it did to its lot are written in one transaction.

    What the broker holds is read there, never supposed: a resting order's fill
    is found by reading the order back, on a hint (`hint()`) or because the
    account no longer holds what the books say. A broker holding something
    else for longer than a fill takes to show is told, and the account opens
    nothing more until they agree — closing still. Nothing is corrected.

    It runs on one thread: `step()` and `hint()` are called one after the
    other, never together. Time is `clock`."""

    account: str = public_field(description="The account it runs for, as the application names it.")
    broker: Any = public_field(description="The account at its broker: an order gateway, and the readings an engine needs of it.")
    clock: Callable[[], datetime] = public_field(factory=lambda: (lambda: datetime.now(UTC)), description="What time it is.")
    kind: MarketKind = public_field(default=MarketKind.PERPETUAL, description="The kind of market its orders are placed on.")
    logger: logging.Logger = public_field(factory=lambda: logging.getLogger("wexample_trading"), description="Where it says what it does.")
    lots: AbstractLotStore = public_field(description="Where the application keeps its lots.")
    position_mode: PositionMode = public_field(default=PositionMode.NET, description="How the account holds positions at its broker.")
    remote_key: str = public_field(default="market_broker", description="The remote its signals are told under.")
    reporter: Any = public_field(default=None, description="wexample-remote's RemoteReporter: where its anomalies are told; none, they are only logged.")
    sessions: Callable[[], Any] = public_field(description="What opens a session on the database the journal and the lots are in.")
    settings: EngineSettings = public_field(factory=EngineSettings, description="Its pacing.")
    _audited_at: float | None = private_field(default=None, description="When the broker's resting orders were last read against the journal.")
    _budget: ActionBudget = private_field(default=None, description="What it may still send.")
    _fills_due: bool = private_field(default=False, description="Whether something was filled since the fills were last read.")
    _hints: set[str] = private_field(factory=set, description="The orders something happened to, by the name the engine gave them.")
    _journal: OrderJournal = private_field(default=None, description="The account's journal.")
    _markets: dict[str, Any] = private_field(factory=dict, description="The broker's markets, by symbol.")
    _markets_at: float | None = private_field(default=None, description="When they were listed.")
    _mismatches: dict[str, float] = private_field(factory=dict, description="The books the broker holds otherwise, and since when.")
    _silent_pause: float = private_field(default=0.0, description="How long it last waited for a silent broker.")
    _silent_until: float = private_field(default=0.0, description="Until when nothing is asked of a silent broker.")
    _started_at: datetime = private_field(default=None, description="When it was built.")
    _told: set[str] = private_field(factory=set, description="The anomalies told and not recovered from.")
    _tries: dict[str, tuple[int, float]] = private_field(factory=dict, description="The steps tried: how many times, and when each may be again.")
    _watched_at: float | None = private_field(default=None, description="When what the broker holds was last read against the books.")

    def __attrs_post_init__(self) -> None:
        self._execute_super_attrs_post_init_if_exists()
        self._budget = ActionBudget(settings=self.settings)
        self._journal = OrderJournal(account=self.account)
        self._started_at = self.clock()

    def hint(self, client_order_id: str | None = None) -> None:
        """Something happened at the broker — its stream said so —: that order, or
        every resting one, is read back at the next step. A hint carries nothing
        but where to look."""
        if client_order_id is None:
            self._audited_at = None
            self._watched_at = None
        else:
            self._hints.add(client_order_id)

    def is_closing_only(self) -> bool:
        """Whether the account opens nothing more: the broker holds something else than the books."""
        return SIGNAL_POSITION_MISMATCH in {told.split(":", 1)[0] for told in self._told}

    def is_paced(self) -> bool:
        return self._budget.paced(self.clock().timestamp())

    def step(self) -> None:
        """One look at what is asked, what was sent and what is held, and what brings
        them together. Safe to call as often as wanted: with nothing to do, it
        reads the database and sends nothing."""
        now = self.clock()
        stamp = now.timestamp()
        self._review_intents(now)
        if stamp < self._silent_until:
            return
        try:
            was_paced = self._budget.paced(stamp)
            self._budget.read(stamp, self.broker)
            self._tell_pace(was_paced, stamp)
            self._settle(now)
            self._act(now)
            if self._fills_due:
                self._read_fills(now)
        except BrokerSilentException:
            # Told where it happened. What was done before it is written; the rest at a later step.
            pass
        self._review_intents(now)

    # What is asked

    def _review_intents(self, now: datetime) -> None:
        """Each intent waiting looked at against its lot: one whose lot already says
        how it ended is ended; a closing asked of an open lot is taken up; the
        prices asked to rest are written on the lot, the latest asked alone."""
        at = naive(now)
        with self.sessions() as session:
            pending = self._journal.pending_intents(session)
            latest_rest = {intent.subject: intent.id for intent in pending if intent.action == OrderIntentAction.REST.value}
            closing: set[str] = set()
            for intent in pending:
                lot = self.lots.find(session, self.account, intent.subject)
                if lot is None:
                    self._end_intent(intent, OrderIntentStatus.REFUSED, "No such lot on this account.", at)
                elif intent.action == OrderIntentAction.OPEN.value:
                    if lot.status is LotStatus.FAILED:
                        self._end_intent(intent, OrderIntentStatus.REFUSED, None, at)
                    elif lot.status is not LotStatus.REQUESTED:
                        self._end_intent(intent, OrderIntentStatus.DONE, None, at)
                elif intent.action == OrderIntentAction.CLOSE.value:
                    if lot.status in (LotStatus.CLOSED, LotStatus.FAILED):
                        self._end_intent(intent, OrderIntentStatus.DONE if lot.status is LotStatus.CLOSED else OrderIntentStatus.REFUSED, None, at)
                    elif intent.subject in closing:
                        self._end_intent(intent, OrderIntentStatus.SUPERSEDED, "Asked closed already.", at)
                    else:
                        closing.add(intent.subject)
                        if lot.status is LotStatus.OPEN:
                            self.lots.closing(session, lot.id)
                elif intent.id != latest_rest[intent.subject]:
                    self._end_intent(intent, OrderIntentStatus.SUPERSEDED, "Other prices asked since.", at)
                elif lot.status in (LotStatus.REQUESTED, LotStatus.OPEN) and not lot.manual:
                    parameters = intent.parameters or {}
                    self.lots.levels(session, lot.id, self._price_of(parameters.get(PARAMETER_STOP)), self._price_of(parameters.get(PARAMETER_TARGET)))
                    self._end_intent(intent, OrderIntentStatus.DONE, None, at)
                else:
                    self._end_intent(intent, OrderIntentStatus.REFUSED, "Its lot rests nothing: closing, closed, or held by hand.", at)
            session.commit()

    @staticmethod
    def _price_of(value: Any) -> Decimal | None:
        return None if value is None or value == "" else Decimal(str(value))

    @staticmethod
    def _end_intent(intent: OrderIntent, status: OrderIntentStatus, reason: str | None, at: datetime) -> None:
        intent.status = status.value
        intent.reason = reason
        intent.dateClosed = at

    def _end_intent_of(self, session: Session, order: Order, status: OrderIntentStatus, reason: str | None, at: datetime) -> None:
        intent = session.get(OrderIntent, order.intent_id) if order.intent_id is not None else None
        if intent is not None and intent.status == OrderIntentStatus.PENDING.value:
            self._end_intent(intent, status, reason, at)

    # What was sent

    def _settle(self, now: datetime) -> None:
        """What became of the orders that may still be at the broker: those whose
        fate is not known, each time; those something was said of; then, when it
        is time, what the broker holds against the books, and every order
        resting there against the journal."""
        stamp = now.timestamp()
        with self.sessions() as session:
            live = [(order.id, order.status, order.clientOrderId) for order in self._journal.live_orders(session)]
            holds = bool(self.lots.find_working(session, self.account))
        hinted, self._hints = self._hints, set()
        for order_id, status, client_order_id in live:
            if status == OrderJournalStatus.SENT.value or client_order_id in hinted:
                self._read_order(order_id, now)
        if (holds or self._mismatches) and (self._watched_at is None or stamp - self._watched_at >= self.settings.watch_every):
            self._watch(now)
        if any(status == OrderJournalStatus.OPEN.value for _, status, _ in live) and (self._audited_at is None or stamp - self._audited_at >= self.settings.audit_every):
            self._audit(now)

    def _read_order(self, order_id: UUID, now: datetime) -> None:
        """One order read back at the broker by the name the engine gave it, and what it says written."""
        with self.sessions() as session:
            order = self._journal.find_order(session, order_id)
            if order is None or order.status not in LIVE_ORDER_STATUSES:
                return
            symbol, client_order_id = order.symbol, order.clientOrderId
        held = self._reach(lambda: self.broker.read_order(symbol, client_order_id))
        with self.sessions() as session:
            self._apply(session, self._journal.find_order(session, order_id), held, now)
            session.commit()

    def _apply(self, session: Session, order: Order, held: AccountOrder | None, now: datetime) -> None:
        """What the broker says of an order written on it and on its lot, together.
        Nothing is written twice: only what was filled since the last time is
        counted, and an order ended is left as it ended."""
        if order.status not in LIVE_ORDER_STATUSES:
            return
        at = naive(now)
        if held is None:
            # Never heard of — yet, or ever: only once what sent it has expired is it lost.
            if order.dateExpires is not None and at > order.dateExpires + timedelta(seconds=self.settings.lost_grace):
                self._end_order(session, order, OrderJournalStatus.LOST, REASON_LOST, at)
                self._tell_anomaly(SIGNAL_ORDER_LOST, f"An order sent for {order.subject} never reached the broker.", order.clientOrderId, {"purpose": order.purpose, "symbol": order.symbol})
            return
        gained = held.filled_quantity - Decimal(order.filledQuantity or 0)
        if gained <= self.settings.dust:
            # What a database rounds a quantity by is no fill.
            gained = Decimal(0)
        order.externalId = held.external_id or order.externalId
        order.filledQuantity = held.filled_quantity
        order.averagePrice = held.average_price
        if gained > 0:
            self._fills_due = True
        if order.replacedClientOrderId is not None:
            # It is there: what it replaced no longer is.
            replaced = self._journal.find_by_client_order_id(session, order.replacedClientOrderId)
            if replaced is not None and replaced.status in LIVE_ORDER_STATUSES:
                self._end_order(session, replaced, OrderJournalStatus.CANCELLED, REASON_REPLACED, at)
        lot = self.lots.find(session, self.account, order.subject) if order.subject is not None else None
        if held.status is OrderStatus.OPEN:
            order.status = OrderJournalStatus.OPEN.value
        else:
            self._end_order(session, order, OrderJournalStatus(held.status.value), held.reason, at)
        session.flush()

        if order.purpose == OrderPurpose.ENTRY.value:
            if held.is_open():
                return
            if lot is None or lot.status is not LotStatus.REQUESTED:
                if held.filled_quantity > 0:
                    self._tell_anomaly(SIGNAL_ORPHAN_FILL, f"An entry was filled for {order.subject}, which was not waiting for one.", order.clientOrderId, {"symbol": order.symbol})
            elif held.filled_quantity > 0:
                self.lots.entered(session, lot.id, held.filled_quantity, held.average_price, at)
                self._end_intent_of(session, order, OrderIntentStatus.DONE, None, at)
            else:
                reason = held.reason or "Not filled."
                self.lots.failed(session, lot.id, reason)
                self._end_intent_of(session, order, OrderIntentStatus.REFUSED, reason, at)
            return

        if gained > 0:
            self._reduce(session, lot, order, gained, at)
        elif order.purpose == OrderPurpose.EXIT.value and not held.is_open() and lot is not None and lot.status is LotStatus.CLOSING:
            # Ended with nothing of it filled: open still.
            reason = held.reason or "Not filled."
            self.lots.close_refused(session, lot.id, reason)
            self._end_intent_of(session, order, OrderIntentStatus.REFUSED, reason, at)
        if order.purpose in RESTING_PURPOSES and lot is not None:
            if not held.is_open() and held.filled_quantity == 0 and order.reason not in (REASON_TAKEN_OFF, REASON_REPLACED):
                # The broker dropped it by itself: not sent again.
                self.lots.rest_refused(session, lot.id, held.reason or "Taken off by the broker.")
            self._write_resting(session, lot.id)

    def _reduce(self, session: Session, lot: Lot | None, order: Order, gained: Decimal, at: datetime) -> None:
        """What an order closing a lot was filled for, taken off what the lot holds."""
        self._tries.pop(f"exit:{order.subject}", None)
        if lot is None or lot.status not in HELD_LOT_STATUSES or not lot.quantity:
            self._tell_anomaly(
                SIGNAL_ORPHAN_FILL,
                f"An order closing {order.subject} was filled for {gained} while that lot holds nothing: the account holds as much less, beyond its lots.",
                order.clientOrderId,
                {"purpose": order.purpose, "symbol": order.symbol},
            )
            return
        left = lot.quantity - gained
        if left <= self.settings.dust:
            left = Decimal(0)
        closed = [
            (Decimal(sent.filledQuantity), Decimal(sent.averagePrice))
            for sent in self._journal.orders_of(session, lot.id)
            if sent.purpose in CLOSING_PURPOSES and sent.averagePrice is not None and Decimal(sent.filledQuantity or 0) > 0
        ]
        self.lots.exited(session, lot.id, left, average_price(closed), at)
        if left == 0:
            self._end_intent_of(session, order, OrderIntentStatus.DONE, None, at)

    def _write_resting(self, session: Session, lot_id: str) -> None:
        """What rests at the broker for a lot now, by the journal."""
        resting: dict[str, Decimal | None] = {OrderPurpose.STOP.value: None, OrderPurpose.TARGET.value: None}
        for order in self._journal.orders_of(session, lot_id):
            if order.purpose in resting and order.status == OrderJournalStatus.OPEN.value:
                resting[order.purpose] = Decimal(order.triggerPrice)
        self.lots.resting(session, lot_id, resting[OrderPurpose.STOP.value], resting[OrderPurpose.TARGET.value])

    @staticmethod
    def _end_order(session: Session, order: Order, status: OrderJournalStatus, reason: str | None, at: datetime) -> None:
        order.status = status.value
        # Taken off by the engine itself, the reason says so, whatever the broker calls it.
        if not (status is OrderJournalStatus.CANCELLED and order.reason in (REASON_TAKEN_OFF, REASON_REPLACED)):
            order.reason = reason
        order.dateClosed = at

    # What is held

    def _book(self, symbol: str, side: PositionSide | None) -> str:
        """Where a holding is summed at the broker: its market, or one side of it on an account holding both."""
        return symbol if self.position_mode is PositionMode.NET or side is None else f"{symbol}|{side.value}"

    def _nets(self, lots: list[Lot]) -> dict[str, Decimal]:
        """What the books say the account holds, by book: the lots held, each counted its way."""
        nets: dict[str, list[Decimal]] = {}
        for lot in lots:
            if lot.status in HELD_LOT_STATUSES:
                nets.setdefault(self._book(lot.symbol, lot.side), []).append(lot.signed_quantity())
        return {book: net_of(quantities) for book, quantities in nets.items()}

    def _differing(self, held: dict[str, Decimal]) -> dict[str, tuple[Decimal, Decimal]]:
        """The books the broker holds otherwise than they say: what it holds, what they say."""
        with self.sessions() as session:
            books = self._nets(self.lots.find_working(session, self.account))
        differing = {}
        for book in set(books) | set(held):
            at_broker, said = held.get(book, Decimal(0)), books.get(book, Decimal(0))
            if abs(at_broker - said) > self.settings.dust * max(Decimal(1), abs(at_broker)):
                differing[book] = (at_broker, said)
        return differing

    def _watch(self, now: datetime) -> None:
        """What the broker holds read against the books. Where they differ, an order
        resting there was filled, or the account's owner traded by hand: the
        resting orders of those markets are read back, then the fills. What
        still differs past `mismatch_grace` is told, and nothing more is opened."""
        stamp = now.timestamp()
        self._watched_at = stamp
        held: dict[str, Decimal] = {}
        for position in self._reach(self.broker.read_positions):
            book = self._book(position.symbol, position.side)
            held[book] = held.get(book, Decimal(0)) + position.signed_quantity()
        differing = self._differing(held)
        if differing:
            symbols = {book.split("|")[0] for book in differing}
            with self.sessions() as session:
                resting = [order.id for order in self._journal.live_orders(session) if order.symbol in symbols]
            for order_id in resting:
                self._read_order(order_id, now)
            self._read_fills(now)
            differing = self._differing(held)
        for book in list(self._mismatches):
            if book not in differing:
                del self._mismatches[book]
                self._tell_recovery(SIGNAL_POSITION_MISMATCH, book)
        for book, (at_broker, said) in differing.items():
            since = self._mismatches.setdefault(book, stamp)
            if stamp - since >= self.settings.mismatch_grace:
                self._tell_anomaly(
                    SIGNAL_POSITION_MISMATCH,
                    f"{self.account} holds {at_broker} of {book} at its broker where its lots say {said}: nothing more is opened until they agree.",
                    book,
                    {"held": str(at_broker), "said": str(said)},
                )

    def _audit(self, now: datetime) -> None:
        """Every order resting at the broker read against the journal: one the
        journal holds open that no longer rests there is read back."""
        self._audited_at = now.timestamp()
        resting = {order.client_order_id for order in self._reach(self.broker.read_open_orders)}
        with self.sessions() as session:
            gone = [order.id for order in self._journal.live_orders(session) if order.status == OrderJournalStatus.OPEN.value and order.clientOrderId not in resting]
        for order_id in gone:
            self._read_order(order_id, now)

    def _read_fills(self, now: datetime) -> None:
        """The account's fills since the last one kept, each written once; then those
        not counted yet: one of an order of the journal adds to what that order
        paid, one of no order of ours is the account's owner's, by hand — what
        the account holds beyond its lots moves by as much."""
        self._fills_due = False
        if not isinstance(self.broker, AbstractFillReader):
            return
        at = naive(now)
        with self.sessions() as session:
            last = self._journal.last_fill_at(session)
        since = (last.replace(tzinfo=UTC) if last is not None else self._started_at) - timedelta(seconds=self.settings.fills_overlap)
        fills = self._reach(lambda: self.broker.read_fills(since))
        with self.sessions() as session:
            known = self._journal.known_fill_ids(session, [fill.external_id for fill in fills])
            for fill in fills:
                if fill.external_id in known:
                    continue
                known.add(fill.external_id)
                named = None if fill.client_order_id is None else self._journal.find_by_client_order_id(session, fill.client_order_id)
                session.add(Fill(
                    account=self.account,
                    order_id=None if named is None else named.id,
                    externalId=fill.external_id,
                    externalOrderId=fill.order_id,
                    symbol=fill.symbol,
                    side=fill.side.value,
                    quantity=fill.quantity,
                    price=fill.price,
                    fee=fill.fee,
                    feeCurrencyCode=fill.fee_currency_code,
                    realizedPnl=fill.realized_pnl,
                    dateExecuted=naive(fill.date_executed),
                    booked=False,
                ))
            session.flush()
            # An order whose fate is not known may be the one a fill is of: nothing is taken as traded by hand meanwhile.
            unsettled = self._journal.has_sent(session)
            paid: set[UUID] = set()
            for fill in self._journal.unbooked_fills(session):
                if fill.order_id is None and fill.externalOrderId is not None:
                    order = self._journal.find_by_external_id(session, fill.externalOrderId)
                    fill.order_id = None if order is None else order.id
                if fill.order_id is not None:
                    fill.booked = True
                    paid.add(fill.order_id)
                elif not unsettled:
                    moved = Decimal(fill.quantity) if fill.side == FillSide.BUY.value else -Decimal(fill.quantity)
                    self.lots.manual_moved(session, self.account, fill.symbol, None, moved, Decimal(fill.price), at)
                    fill.booked = True
            session.flush()
            for order_id in paid:
                order = self._journal.find_order(session, order_id)
                order.fees = self._journal.fees_of_order(session, order_id)
                session.flush()
                if order.subject is not None:
                    self.lots.fees(session, order.subject, self._journal.fees_of_subject(session, order.subject))
            session.commit()

    # What is to be done

    def _act(self, now: datetime) -> None:
        """What the lots need of the broker, in the order that matters — what closes,
        what opens, what is to take off, what is to rest, what is to move, the
        furthest off first —, as far as actions may be sent."""
        stamp = now.timestamp()
        with self.sessions() as session:
            lots = self.lots.find_working(session, self.account)
            live = self._journal.live_orders(session)
            opening = {intent.subject: intent for intent in self._journal.pending_intents(session) if intent.action == OrderIntentAction.OPEN.value}
            # What each still asks of the market: what it was sent for, less what was filled of it.
            orders = [
                (order.id, order.subject, order.purpose, order.status, order.triggerPrice, Decimal(order.quantity) - Decimal(order.filledQuantity or 0))
                for order in live
            ]
            asked = {subject: naive(intent.dateCreated) for subject, intent in opening.items()}
        nets = self._nets(lots)
        paced = self._budget.paced(stamp)
        least = self._budget.least_move(stamp)
        by_lot = {lot.id: lot for lot in lots}
        sent: dict[str, dict[str, list[tuple[UUID, str, Any, Any]]]] = {}
        for order_id, subject, purpose, status, trigger, left in orders:
            sent.setdefault(subject, {}).setdefault(purpose, []).append((order_id, status, trigger, left))
        steps: list[tuple[int, Decimal, str, Callable[[], bool]]] = []

        def take_off(order_id: UUID, kind: int) -> None:
            steps.append((kind, Decimal(0), f"off:{order_id}", lambda: self._take_off(order_id, now)))

        for subject, purposes in sent.items():
            lot = by_lot.get(subject)
            for purpose in RESTING_PURPOSES:
                resting = [order for order in purposes.get(purpose, []) if order[1] == OrderJournalStatus.OPEN.value]
                if not resting:
                    continue
                wanted = None if lot is None else (lot.stop_price if purpose == OrderPurpose.STOP.value else lot.target_price)
                if lot is None or lot.status is not LotStatus.OPEN:
                    # Its lot closing, it comes off before the lot is sold — unless paced, the sale then going first.
                    for order_id, _, _, _ in resting:
                        take_off(order_id, FIRST if lot is not None and lot.status is LotStatus.CLOSING and not paced else TAKING_OFF)
                elif wanted is None or not reduces(lot.is_long(), lot.quantity, nets.get(self._book(lot.symbol, lot.side), Decimal(0)), self.settings.dust):
                    for order_id, _, _, _ in resting:
                        take_off(order_id, TAKING_OFF)
                else:
                    # One rests for a level: any other is a copy.
                    for order_id, _, _, _ in resting[:-1]:
                        take_off(order_id, TAKING_OFF)
                    order_id, _, trigger, left = resting[-1]
                    if any(order[1] == OrderJournalStatus.SENT.value for order in purposes.get(purpose, [])):
                        continue
                    off = abs(wanted - Decimal(trigger)) / Decimal(trigger)
                    # Asking more than its lot holds — its other price filled in part —, it would reduce a lot beside it.
                    resized = abs(left - lot.quantity) > self.settings.dust
                    if lot.resting_error is None and (off >= least or resized):
                        steps.append((MOVING, Decimal(1) if resized else off, f"move:{order_id}", lambda order_id=order_id: self._move(order_id, now)))

        for lot in lots:
            purposes = sent.get(lot.id, {})
            if lot.status is LotStatus.CLOSING:
                if not purposes.get(OrderPurpose.EXIT.value):
                    steps.append((FIRST, Decimal(-1), f"exit:{lot.id}", lambda lot=lot: self._exit(lot.id, now)))
            elif lot.status is LotStatus.REQUESTED:
                if lot.id in opening and not purposes.get(OrderPurpose.ENTRY.value) and not lot.manual:
                    steps.append((OPENING, Decimal(0), f"entry:{lot.id}", lambda lot=lot: self._enter(lot.id, asked[lot.id], now)))
            elif not lot.manual and lot.resting_error is None and lot.quantity:
                for purpose, wanted in ((OrderPurpose.STOP.value, lot.stop_price), (OrderPurpose.TARGET.value, lot.target_price)):
                    if wanted is not None and not purposes.get(purpose):
                        steps.append((RESTING, Decimal(0), f"rest:{lot.id}:{purpose}", lambda lot=lot, purpose=purpose: self._rest(lot.id, purpose, now)))

        # A step no longer needed is forgotten: asked again one day, it is a first time.
        needed = {key for _, _, key, _ in steps}
        for key in [key for key in self._tries if key not in needed]:
            del self._tries[key]
        for _, _, key, run in sorted(steps, key=lambda step: (step[0], -step[1], step[2])):
            if self._tries.get(key, (0, 0.0))[1] > stamp:
                continue
            if not run():
                # No action may be sent now: the rest at a later step, in the same order.
                break

    def _tried(self, key: str, stamp: float) -> None:
        """A step sent an action: the same one is not tried again before a while,
        twice as long each time — whatever it is, nothing is asked of a broker
        in a loop."""
        count = self._tries.get(key, (0, 0.0))[0] + 1
        self._tries[key] = (count, stamp + min(LONGEST_WAIT, self.settings.pace * 2 ** (count - 1)))

    def _enter(self, lot_id: str, asked_at: datetime, now: datetime) -> bool:
        """A lot asked, opened at the market: its size in the account's currency at
        the price now, rounded up to the market's step, a little over its
        smallest order at least. Refused here what its broker cannot do; on a
        market the account holds nothing on, its leverage set first."""
        stamp = now.timestamp()
        if not self._budget.can_act(stamp):
            return False
        with self.sessions() as session:
            lot = self.lots.find(session, self.account, lot_id)
            lots = self.lots.find_working(session, self.account)
        if lot is None or lot.status is not LotStatus.REQUESTED:
            return True
        if self.is_closing_only():
            return True
        if (naive(now) - asked_at).total_seconds() > self.settings.open_max_age:
            return self._refuse_entry(lot_id, "Asked too long ago: the market it was decided on is gone.", now)
        long = lot.is_long()
        if isinstance(self.broker, AbstractCapabilityReader):
            capabilities = self.broker.read_capabilities()
            if not long and not capabilities.can_short:
                return self._refuse_entry(lot_id, f"{self.broker.get_name()} sells nothing short.", now)
            if lot.leverage > capabilities.max_leverage:
                return self._refuse_entry(lot_id, f"{self.broker.get_name()} lends {capabilities.max_leverage}× at most.", now)
        market = self._market(lot.symbol, stamp)
        if market is None or market.quantity_step is None:
            return self._refuse_entry(lot_id, f"{lot.symbol} is not one of the broker's markets.", now)
        if market.max_leverage is not None and lot.leverage > market.max_leverage:
            return self._refuse_entry(lot_id, f"{lot.symbol} is lent {market.max_leverage.normalize()}× at most.", now)
        price = self._reach(lambda: self.broker.read_price(lot.symbol))
        value = lot.notional if market.min_notional is None else max(lot.notional, market.min_notional * self.settings.min_order_margin)
        quantity = opening_quantity(value, price, market.quantity_step)
        if quantity <= 0:
            return self._refuse_entry(lot_id, f"{lot.notional} buys less than one step of {lot.symbol}.", now)
        book = self._book(lot.symbol, lot.side)
        if isinstance(self.broker, AbstractLeverageGateway) and abs(self._nets(lots).get(book, Decimal(0))) <= self.settings.dust:
            set_at = self._reach(lambda: self.broker.read_leverage(lot.symbol))
            if set_at != lot.leverage:
                if not self._budget.may_act(stamp):
                    return False
                try:
                    self._reach(lambda: self.broker.set_leverage(lot.symbol, lot.leverage))
                except BrokerRefusalException as refusal:
                    if refusal.kind is RefusalKind.RATE_LIMITED:
                        self._budget.calm(stamp)
                        return False
                    return self._refuse_entry(lot_id, f"{lot.symbol} left at {set_at}×: {refusal}", now)
        if not self._budget.may_act(stamp):
            return False
        self._tried(f"entry:{lot_id}", stamp)
        self._send(lot, OrderPurpose.ENTRY, FillSide.BUY if long else FillSide.SELL, quantity, OrderType.MARKET, None, False, now)
        return True

    def _refuse_entry(self, lot_id: str, reason: str, now: datetime) -> bool:
        at = naive(now)
        with self.sessions() as session:
            self.lots.failed(session, lot_id, reason)
            for intent in self._journal.pending_intents(session):
                if intent.subject == lot_id and intent.action == OrderIntentAction.OPEN.value:
                    self._end_intent(intent, OrderIntentStatus.REFUSED, reason, at)
            session.commit()
        self.logger.warning("Lot %s: %s", lot_id, reason)
        return True

    def _exit(self, lot_id: str, now: datetime) -> bool:
        """A lot asked closed, sold — bought back, short — for what it holds. The
        order only reduces where it reduces what the account holds, never past
        it: a lot the other way closes by adding to it, sent as it is."""
        stamp = now.timestamp()
        if not self._budget.can_act(stamp):
            return False
        with self.sessions() as session:
            lot = self.lots.find(session, self.account, lot_id)
            lots = self.lots.find_working(session, self.account)
            orders = [(order.id, order.purpose) for order in self._journal.orders_of(session, lot_id) if order.status in LIVE_ORDER_STATUSES]
        if lot is None or lot.status is not LotStatus.CLOSING or any(purpose == OrderPurpose.EXIT.value for _, purpose in orders):
            return True
        if not self._budget.paced(stamp) and any(purpose in RESTING_PURPOSES and f"off:{order_id}" not in self._tries for order_id, purpose in orders):
            # What rests for it comes off first: filled while the lot is sold, it would sell it twice. One that
            # was asked off and rests still holds the sale back no longer.
            return True
        market = self._market(lot.symbol, stamp)
        quantity = to_step(lot.quantity or Decimal(0), None if market is None else market.quantity_step)
        if quantity <= 0:
            return True
        net = self._nets(lots).get(self._book(lot.symbol, lot.side), Decimal(0))
        if not self._budget.may_act(stamp):
            return False
        self._tried(f"exit:{lot_id}", stamp)
        self._send(
            lot, OrderPurpose.EXIT, FillSide.SELL if lot.is_long() else FillSide.BUY, quantity, OrderType.MARKET, None,
            reduces(lot.is_long(), quantity, net, self.settings.dust), now,
        )
        return True

    def _rest(self, lot_id: str, purpose: str, now: datetime) -> bool:
        """A price an open lot is to close at, resting at the broker: a stop or a
        target for what it holds, only ever reducing. A lot the other way from
        what the account holds rests nothing: an order that does not only
        reduce could open a position once the account is closed by hand."""
        stamp = now.timestamp()
        if not self._budget.can_act(stamp):
            return False
        with self.sessions() as session:
            lot = self.lots.find(session, self.account, lot_id)
            lots = self.lots.find_working(session, self.account)
            resting = any(order.purpose == purpose and order.status in LIVE_ORDER_STATUSES for order in self._journal.orders_of(session, lot_id))
        if lot is None or lot.status is not LotStatus.OPEN or lot.resting_error is not None or resting or not lot.quantity:
            return True
        wanted = lot.stop_price if purpose == OrderPurpose.STOP.value else lot.target_price
        net = self._nets(lots).get(self._book(lot.symbol, lot.side), Decimal(0))
        if wanted is None or not reduces(lot.is_long(), lot.quantity, net, self.settings.dust):
            return True
        market = self._market(lot.symbol, stamp)
        if not self._budget.may_act(stamp):
            return False
        self._tried(f"rest:{lot_id}:{purpose}", stamp)
        self._send(
            lot, OrderPurpose(purpose), FillSide.SELL if lot.is_long() else FillSide.BUY,
            to_step(lot.quantity, None if market is None else market.quantity_step),
            OrderType.STOP_MARKET if purpose == OrderPurpose.STOP.value else OrderType.TAKE_PROFIT_MARKET, wanted, True, now,
        )
        return True

    def _move(self, order_id: UUID, now: datetime) -> bool:
        """A resting order replaced by one at the price now asked, for what its lot
        holds now, in one action at the broker."""
        stamp = now.timestamp()
        if not self._budget.can_act(stamp):
            return False
        with self.sessions() as session:
            order = self._journal.find_order(session, order_id)
            if order is None or order.status != OrderJournalStatus.OPEN.value:
                return True
            lot = self.lots.find(session, self.account, order.subject)
            purpose, side, order_type = order.purpose, FillSide(order.side), OrderType(order.type)
        if lot is None or lot.status is not LotStatus.OPEN or lot.resting_error is not None or not lot.quantity:
            return True
        wanted = lot.stop_price if purpose == OrderPurpose.STOP.value else lot.target_price
        if wanted is None:
            return True
        market = self._market(lot.symbol, stamp)
        if not self._budget.may_act(stamp):
            return False
        self._tried(f"move:{order_id}", stamp)
        self._send(
            lot, OrderPurpose(purpose), side, to_step(lot.quantity, None if market is None else market.quantity_step),
            order_type, wanted, True, now, replaces=order_id,
        )
        return True

    def _take_off(self, order_id: UUID, now: datetime) -> bool:
        """A resting order taken off. Whatever the broker answers, how the order
        ended is read back there: refused as gone, it was filled or taken off
        already, and the reading says which."""
        stamp = now.timestamp()
        if not self._budget.may_act(stamp):
            return False
        with self.sessions() as session:
            order = self._journal.find_order(session, order_id)
            if order is None or order.status != OrderJournalStatus.OPEN.value:
                return True
            order.reason = REASON_TAKEN_OFF
            symbol, client_order_id, external_id = order.symbol, order.clientOrderId, order.externalId
            session.commit()
        self._tried(f"off:{order_id}", stamp)
        try:
            self._reach(lambda: self.broker.cancel_order(symbol, client_order_id, external_id))
        except BrokerRefusalException as refusal:
            if refusal.kind is RefusalKind.RATE_LIMITED:
                self._budget.calm(stamp)
                return False
            self.logger.info("Order %s not taken off: %s", client_order_id, refusal)
        self._read_order(order_id, now)
        return True

    def _send(
        self,
        lot: Lot,
        purpose: OrderPurpose,
        side: FillSide,
        quantity: Decimal,
        order_type: OrderType,
        trigger_price: Decimal | None,
        reduce_only: bool,
        now: datetime,
        replaces: UUID | None = None,
    ) -> None:
        """An order written in the journal, then sent, then what the broker answers
        written. The order of those three is the whole point: an answer lost
        leaves an order written `sent`, read back at the broker before anything
        else is sent for its lot."""
        order_id = uuid7()
        expires = now + timedelta(seconds=self.settings.action_expiry)
        position_side = lot.side if self.position_mode is PositionMode.HEDGE else None
        action = {OrderPurpose.ENTRY: OrderIntentAction.OPEN, OrderPurpose.EXIT: OrderIntentAction.CLOSE}.get(purpose)
        with self.sessions() as session:
            intent = next(
                (intent for intent in self._journal.pending_intents(session) if action is not None and intent.subject == lot.id and intent.action == action.value),
                None,
            )
            replaced = None if replaces is None else self._journal.find_order(session, replaces)
            if replaced is not None:
                replaced.reason = REASON_REPLACED
            session.add(Order(
                id=order_id,
                account=self.account,
                intent_id=None if intent is None else intent.id,
                subject=lot.id,
                purpose=purpose.value,
                symbol=lot.symbol,
                side=side.value,
                type=order_type.value,
                quantity=quantity,
                triggerPrice=trigger_price,
                reduceOnly=reduce_only,
                positionSide=None if position_side is None else position_side.value,
                clientOrderId=order_id.hex,
                replacedClientOrderId=None if replaced is None else replaced.clientOrderId,
                status=OrderJournalStatus.SENT.value,
                filledQuantity=Decimal(0),
                fees=Decimal(0),
                dateCreated=naive(now),
                dateExpires=naive(expires),
            ))
            replaced_name = None if replaced is None else replaced.clientOrderId
            session.commit()
        request = OrderRequest(
            symbol=lot.symbol,
            side=side,
            quantity=quantity,
            kind=self.kind,
            type=order_type,
            trigger_price=trigger_price,
            reduce_only=reduce_only,
            client_order_id=order_id.hex,
            position_side=position_side,
            expires_at=expires,
        )
        try:
            held = self._reach(lambda: self.broker.place_order(request) if replaced_name is None else self.broker.modify_order(lot.symbol, replaced_name, request))
        except BrokerRefusalException as refusal:
            self._refused(order_id, refusal, now)
            return
        with self.sessions() as session:
            self._apply(session, self._journal.find_order(session, order_id), held, now)
            session.commit()

    def _refused(self, order_id: UUID, refusal: BrokerRefusalException, now: datetime) -> None:
        """The broker said no: the order is not there. Asked too much, it is asked
        again at its turn; the order it was to replace gone, that one is read
        back; anything else is said on its lot, and not asked again."""
        at = naive(now)
        reason = str(refusal)
        with self.sessions() as session:
            order = self._journal.find_order(session, order_id)
            self._end_order(session, order, OrderJournalStatus.REFUSED, reason, at)
            replaced = None if order.replacedClientOrderId is None else self._journal.find_by_client_order_id(session, order.replacedClientOrderId)
            if replaced is not None and replaced.status in LIVE_ORDER_STATUSES:
                # Not replaced after all: it rests as it was.
                replaced.reason = None
            replaced_id = None if replaced is None else replaced.id
            if refusal.kind is RefusalKind.OTHER:
                if order.purpose == OrderPurpose.ENTRY.value:
                    self.lots.failed(session, order.subject, reason)
                    self._end_intent_of(session, order, OrderIntentStatus.REFUSED, reason, at)
                elif order.purpose == OrderPurpose.EXIT.value:
                    self.lots.close_refused(session, order.subject, reason)
                    self._end_intent_of(session, order, OrderIntentStatus.REFUSED, reason, at)
                else:
                    self.lots.rest_refused(session, order.subject, reason)
            session.commit()
        self.logger.warning("Order %s refused: %s", order_id.hex, reason)
        if refusal.kind is RefusalKind.RATE_LIMITED:
            self._budget.calm(now.timestamp())
        elif refusal.kind is RefusalKind.GONE and replaced_id is not None:
            self._read_order(replaced_id, now)

    # The broker

    def _market(self, symbol: str, stamp: float) -> ListedMarket | None:
        """One of the broker's markets, listed again when the list is old."""
        if isinstance(self.broker, AbstractMarketListReader) and (self._markets_at is None or stamp - self._markets_at >= self.settings.markets_every):
            self._markets = {market.symbol: market for market in self._reach(self.broker.read_markets)}
            self._markets_at = stamp
        return self._markets.get(symbol)

    def _reach(self, call: Callable[[], T]) -> T:
        """A call to the broker. A refusal is an answer, and goes on to whoever asked.
        No answer stops the pass and pauses the engine: asked again in a loop, a
        broker out of reach is only kept out of reach."""
        try:
            result = call()
        except BrokerRefusalException:
            self._answered()
            raise
        except BrokerException as silence:
            stamp = self.clock().timestamp()
            self._silent_pause = min(60.0, self._silent_pause * 2) if self._silent_pause else self.settings.unreachable_pause
            self._silent_until = stamp + self._silent_pause
            self._tell_failure(SIGNAL_BROKER_SILENT, str(silence))
            raise BrokerSilentException(message=str(silence)) from silence
        self._answered()
        return result

    def _answered(self) -> None:
        if self._silent_pause:
            self._silent_pause = 0.0
            self._tell_recovery(SIGNAL_BROKER_SILENT, None)

    # What it tells

    def _tell_pace(self, was_paced: bool, stamp: float) -> None:
        paced = self._budget.paced(stamp)
        if paced and not was_paced:
            self._tell_anomaly(SIGNAL_ALLOWANCE_SPENT, f"{self.account} has spent its allowance of actions: one every {self.settings.pace:g} s from now.", None, {})
        elif was_paced and not paced:
            self._tell_recovery(SIGNAL_ALLOWANCE_SPENT, None)

    def _tell_anomaly(self, code: str, message: str, fingerprint: str | None, context: dict[str, Any]) -> None:
        key = f"{code}:{fingerprint}"
        if key in self._told:
            return
        self._told.add(key)
        self.logger.warning(message)
        if self.reporter is not None:
            self.reporter.anomaly(self.remote_key, code, message, {"account": self.account, **context}, fingerprint)

    def _tell_failure(self, code: str, message: str) -> None:
        key = f"{code}:None"
        if key in self._told:
            return
        self._told.add(key)
        self.logger.warning("%s: %s", code, message)
        if self.reporter is not None:
            self.reporter.failure(self.remote_key, code, message, {"account": self.account})

    def _tell_recovery(self, code: str, fingerprint: str | None) -> None:
        key = f"{code}:{fingerprint}"
        if key not in self._told:
            return
        self._told.discard(key)
        self.logger.info("%s: recovered (%s)", code, fingerprint)
        if self.reporter is not None:
            self.reporter.recovery(self.remote_key, code, fingerprint=fingerprint)
