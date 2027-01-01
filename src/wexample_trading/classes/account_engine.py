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
from wexample_remote_market_broker.classes.abstract_capability_reader import (
    AbstractCapabilityReader,
)
from wexample_remote_market_broker.classes.abstract_fill_reader import (
    AbstractFillReader,
)
from wexample_remote_market_broker.classes.abstract_leverage_gateway import (
    AbstractLeverageGateway,
)
from wexample_remote_market_broker.classes.abstract_market_list_reader import (
    AbstractMarketListReader,
)
from wexample_remote_market_broker.classes.abstract_reading_budget import (
    AbstractReadingBudget,
)
from wexample_remote_market_broker.classes.order_request import OrderRequest
from wexample_remote_market_broker.enums.fill_side import FillSide
from wexample_remote_market_broker.enums.market_kind import MarketKind
from wexample_remote_market_broker.enums.order_status import OrderStatus
from wexample_remote_market_broker.enums.order_type import OrderType
from wexample_remote_market_broker.enums.position_mode import PositionMode
from wexample_remote_market_broker.enums.position_side import PositionSide
from wexample_remote_market_broker.enums.refusal_kind import RefusalKind
from wexample_remote_market_broker.exception.broker_exception import BrokerException
from wexample_remote_market_broker.exception.broker_refusal_exception import (
    BrokerRefusalException,
)
from wexample_remote_market_broker.exception.broker_throttled_exception import (
    BrokerThrottledException,
)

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
from wexample_trading.exception.readings_spent_exception import ReadingsSpentException
from wexample_trading.helper.lots import (
    average_price,
    book_of,
    books_of,
    differing_books,
    held_of,
    opening_quantity,
    reduces,
    to_step,
)

if TYPE_CHECKING:
    from sqlalchemy.orm import Session
    from wexample_remote_market_broker.classes.account_fill import AccountFill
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
    else on a market for longer than a fill takes to show is told, and nothing
    more is opened on that market until its books agree — the others go on,
    and what closes goes on everywhere. Nothing is corrected.

    A broker sometimes closes what is held itself, settling a whole market — a
    share that splits. Its fill says so: every lot held there is closed at that
    price, as of that moment, and nothing is told as wrong. Lots that offset
    one another, the account holding nothing there, are in no fill: whoever
    knows of the settlement says it (`settle_offsetting()`).

    What it has to do comes before what it checks. A step first reads what
    became of what was sent, then acts, and only then looks the account over
    — what is held, what rests —, and that only while its broker has readings
    to spare (`AbstractReadingBudget`): looking a doubt over again and again
    never keeps a lot from being closed. A reading the account has no share
    left for stops the pass, no more: it goes on at the next step.

    A price the broker will not rest is no reason never to ask again: it is
    said on its lot, the other price of the lot rests all the same, and it is
    asked again later, less and less often.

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
    _examined: dict[str, tuple[tuple[Decimal, Decimal], float, int]] = private_field(
        factory=dict, description="The books looked into for differing: what they differed by then, when, and how many times in a row."
    )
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

    @staticmethod
    def _end_intent(intent: OrderIntent, status: OrderIntentStatus, reason: str | None, at: datetime) -> None:
        intent.status = status.value
        intent.reason = reason
        intent.dateClosed = at

    @staticmethod
    def _end_order(session: Session, order: Order, status: OrderJournalStatus, reason: str | None, at: datetime) -> None:
        order.status = status.value
        # Taken off by the engine itself, the reason says so, whatever the broker calls it.
        if not (status is OrderJournalStatus.CANCELLED and order.reason in (REASON_TAKEN_OFF, REASON_REPLACED)):
            order.reason = reason
        order.dateClosed = at

    @staticmethod
    def _price_of(value: Any) -> Decimal | None:
        return None if value is None or value == "" else Decimal(str(value))

    def books_in_doubt(self) -> set[str]:
        """The markets — the sides of them, on an account holding both — the broker
        holds otherwise than the books say, for longer than a fill takes to
        show: nothing more is opened there."""
        prefix = f"{SIGNAL_POSITION_MISMATCH}:"
        return {told[len(prefix):] for told in self._told if told.startswith(prefix)}

    def hint(self, client_order_id: str | None = None) -> None:
        """Something happened at the broker — its stream said so —: that order, or
        every resting one, is read back at the next step. A hint carries nothing
        but where to look."""
        if client_order_id is None:
            self._audited_at = None
            self._watched_at = None
        else:
            self._hints.add(client_order_id)

    def is_paced(self) -> bool:
        return self._budget.paced(self.clock().timestamp())

    def settle_offsetting(self, symbol: str, price: Decimal, at: datetime) -> int:
        """A market settled, whose lots held then offset one another: they are
        closed at that price, as of that moment. How many were — none where what
        they hold does not come to nothing, a fill then says it, nor on an
        account holding both sides, each settled by its own."""
        if self.position_mode is PositionMode.HEDGE:
            return 0
        with self.sessions() as session:
            lots = self._held_at(session, symbol, naive(at))
            if abs(sum((lot.signed_quantity() for lot in lots), Decimal(0))) > self.settings.dust:
                return 0
            for lot in lots:
                self._close_settled(session, lot, price, naive(at))
            session.commit()
        return len(lots)

    def step(self) -> None:
        """One look at what is asked, what was sent and what is held, and what brings
        them together — what became of what was sent first, then what is to be
        done, and only then the account looked over. Safe to call as often as
        wanted: with nothing to do, it reads the database and sends nothing."""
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
            self._look_over(now)
        except (BrokerSilentException, ReadingsSpentException):
            # Told where it happened, where there is something to tell. What was done before it is written;
            # the rest at a later step.
            pass
        self._review_intents(now)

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
                    if off >= least or resized:
                        steps.append((MOVING, Decimal(1) if resized else off, f"move:{order_id}", lambda order_id=order_id: self._move(order_id, now)))

        for lot in lots:
            purposes = sent.get(lot.id, {})
            if lot.status is LotStatus.CLOSING:
                if not purposes.get(OrderPurpose.EXIT.value):
                    steps.append((FIRST, Decimal(-1), f"exit:{lot.id}", lambda lot=lot: self._exit(lot.id, now)))
            elif lot.status is LotStatus.REQUESTED:
                if lot.id in opening and not purposes.get(OrderPurpose.ENTRY.value) and not lot.manual:
                    steps.append((OPENING, Decimal(0), f"entry:{lot.id}", lambda lot=lot: self._enter(lot.id, asked[lot.id], now)))
            elif not lot.manual and lot.quantity:
                for purpose, wanted in ((OrderPurpose.STOP.value, lot.stop_price), (OrderPurpose.TARGET.value, lot.target_price)):
                    if wanted is not None and not purposes.get(purpose):
                        steps.append((RESTING, Decimal(0), f"rest:{lot.id}:{purpose}", lambda lot=lot, purpose=purpose: self._rest(lot.id, purpose, now)))

        # A step no longer needed is forgotten: asked again one day, it is a first time. A lot's closing is
        # remembered as long as the lot is there: refused, the lot is open again until whoever decides asks it
        # again — at each look, a minute's runner four times a minute —, and it would be sent at that pace. So
        # are its prices: one the broker refused, or dropped once resting, is asked again when its turn comes.
        needed = (
            {key for _, _, key, _ in steps}
            | {f"exit:{lot.id}" for lot in lots}
            | {f"rest:{lot.id}:{purpose}" for lot in lots for purpose in RESTING_PURPOSES}
        )
        for key in [key for key in self._tries if key not in needed]:
            del self._tries[key]
        for _, _, key, run in sorted(steps, key=lambda step: (step[0], -step[1], step[2])):
            if self._tries.get(key, (0, 0.0))[1] > stamp:
                continue
            if not run():
                # No action may be sent now: the rest at a later step, in the same order.
                break

    def _answered(self) -> None:
        if self._silent_pause:
            self._silent_pause = 0.0
            self._tell_recovery(SIGNAL_BROKER_SILENT, None)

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
        # Its lot as it stood before this answer: a store reading what a lot holds from the journal has not counted it yet.
        lot = self.lots.find(session, self.account, order.subject) if order.subject is not None else None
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
            if not held.is_open() and held.filled_quantity == 0 and lot.status in HELD_LOT_STATUSES and order.reason not in (REASON_TAKEN_OFF, REASON_REPLACED):
                # The broker dropped it by itself: said on its lot, held still, and rested again later if still asked.
                self.lots.rest_refused(session, lot.id, held.reason or "Taken off by the broker.")
                self._wait_refused(f"rest:{lot.id}:{order.purpose}", now.timestamp())
            self._write_resting(session, lot.id)

    def _audit(self, now: datetime) -> None:
        """Every order resting at the broker read against the journal: one the
        journal holds open that no longer rests there is read back."""
        self._audited_at = now.timestamp()
        resting = {order.client_order_id for order in self._reach(self.broker.read_open_orders)}
        with self.sessions() as session:
            gone = [order.id for order in self._journal.live_orders(session) if order.status == OrderJournalStatus.OPEN.value and order.clientOrderId not in resting]
        for order_id in gone:
            self._read_order(order_id, now)

    # What is held
    def _book(self, symbol: str, side: PositionSide | None) -> str:
        return book_of(self.position_mode, symbol, side)

    def _book_fills(self, session: Session, at: datetime) -> None:
        """The fills kept and not counted in the books yet, the oldest first: one of an
        order of the journal adds to what that order paid; one of the broker's
        own, settling a market, closes the lots held there; one of no order of
        ours is the account's owner's, by hand — what the account holds beyond
        its lots moves by as much."""
        # An order whose fate is not known may be the one a fill is of, or the one that opened a lot settled:
        # nothing is taken as traded by hand, nor as settled, meanwhile.
        unknown = self._journal.has_sent(session)
        paid: set[UUID] = set()
        for fill in self._journal.unbooked_fills(session):
            if fill.order_id is None and fill.externalOrderId is not None:
                order = self._journal.find_by_external_id(session, fill.externalOrderId)
                fill.order_id = None if order is None else order.id
            if fill.order_id is not None:
                paid.add(fill.order_id)
            elif unknown:
                continue
            elif fill.settlement:
                for lot in self._held_at(session, fill.symbol, fill.dateExecuted):
                    # An account holding both sides has each settled by a fill of its own.
                    if self.position_mode is not PositionMode.HEDGE or lot.is_long() == (fill.side == FillSide.SELL.value):
                        self._close_settled(session, lot, Decimal(fill.price), fill.dateExecuted)
            else:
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

    def _close_settled(self, session: Session, lot: Lot, price: Decimal, at: datetime) -> None:
        """A lot of a market its broker settled, whoever opened it: closed for what it still held."""
        self.lots.settled(session, lot.id, average_price([*self._closed_of(session, lot.id), (lot.quantity, price)]), at)
        self.logger.info("Lot %s closed by its broker, which settled %s at %s.", lot.id, lot.symbol, price)

    def _closed_of(self, session: Session, lot_id: str) -> list[tuple[Decimal, Decimal]]:
        """What the orders closing a lot were filled for so far, each at its average price."""
        return [
            (Decimal(sent.filledQuantity), Decimal(sent.averagePrice))
            for sent in self._journal.orders_of(session, lot_id)
            if sent.purpose in CLOSING_PURPOSES and sent.averagePrice is not None and Decimal(sent.filledQuantity or 0) > 0
        ]

    def _differing(self, held: dict[str, Decimal]) -> dict[str, tuple[Decimal, Decimal]]:
        """The books the broker holds otherwise than they say: what it holds, what they say."""
        with self.sessions() as session:
            books = self._nets(self.lots.find_working(session, self.account))
        return differing_books(held, books, self.settings.dust)

    def _end_intent_of(self, session: Session, order: Order, status: OrderIntentStatus, reason: str | None, at: datetime) -> None:
        intent = session.get(OrderIntent, order.intent_id) if order.intent_id is not None else None
        if intent is not None and intent.status == OrderIntentStatus.PENDING.value:
            self._end_intent(intent, status, reason, at)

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
        if self._book(lot.symbol, lot.side) in self.books_in_doubt():
            return self._refuse_entry(lot_id, f"{lot.symbol} is held otherwise at the broker than the books say: nothing more is opened there until they agree.", now)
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

    def _held_at(self, session: Session, symbol: str, at: datetime) -> list[Lot]:
        """The lots of a market held when its broker settled it: a long and a short
        both, the account holding but their sum there. One whose entry was sent
        since is of the market reopened, and left out: a settlement may be
        known long after, by an engine that was down."""
        return [
            lot for lot in self.lots.find_working(session, self.account)
            if lot.symbol == symbol and lot.status in HELD_LOT_STATUSES and lot.quantity
            and not any(order.purpose == OrderPurpose.ENTRY.value and order.dateCreated > at for order in self._journal.orders_of(session, lot.id))
        ]

    # What was sent
    def _keep_fills(self, session: Session, fills: list[AccountFill]) -> None:
        """What the broker filled, written as it says it, each once."""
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
                settlement=fill.settlement,
                dateExecuted=naive(fill.date_executed),
                booked=False,
            ))

    def _look_over(self, now: datetime) -> None:
        """The account looked over, each when it is time to: what the broker holds
        against the books, every order resting there against the journal.
        Readings that can wait: none is asked while the broker keeps what the
        account may still read for those that cannot."""
        stamp = now.timestamp()
        with self.sessions() as session:
            rests = any(order.status == OrderJournalStatus.OPEN.value for order in self._journal.live_orders(session))
            holds = bool(self.lots.find_working(session, self.account))
        if (holds or self._mismatches) and (self._watched_at is None or stamp - self._watched_at >= self.settings.watch_every) and self._spares_reading():
            self._watch(now)
        if rests and (self._audited_at is None or stamp - self._audited_at >= self.settings.audit_every) and self._spares_reading():
            self._audit(now)

    # The broker
    def _market(self, symbol: str, stamp: float) -> ListedMarket | None:
        """One of the broker's markets, listed again when the list is old."""
        if isinstance(self.broker, AbstractMarketListReader) and (self._markets_at is None or stamp - self._markets_at >= self.settings.markets_every):
            self._markets = {market.symbol: market for market in self._reach(self.broker.read_markets)}
            self._markets_at = stamp
        return self._markets.get(symbol)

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
        if lot is None or lot.status is not LotStatus.OPEN or not lot.quantity:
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

    def _nets(self, lots: list[Lot]) -> dict[str, Decimal]:
        return books_of(lots, self.position_mode)

    def _reach(self, call: Callable[[], T]) -> T:
        """A call to the broker. A refusal is an answer, and goes on to whoever asked.
        No answer stops the pass and pauses the engine: asked again in a loop, a
        broker out of reach is only kept out of reach. A reading the account
        has no share left for stops the pass and nothing else: the broker was
        not asked, and says nothing by it."""
        try:
            result = call()
        except BrokerRefusalException:
            self._answered()
            raise
        except BrokerThrottledException as spent:
            raise ReadingsSpentException(message=str(spent)) from spent
        except BrokerException as silence:
            stamp = self.clock().timestamp()
            self._silent_pause = min(60.0, self._silent_pause * 2) if self._silent_pause else self.settings.unreachable_pause
            self._silent_until = stamp + self._silent_pause
            self._tell_failure(SIGNAL_BROKER_SILENT, str(silence))
            raise BrokerSilentException(message=str(silence)) from silence
        self._answered()
        return result

    def _read_back(self, symbols: set[str], now: datetime) -> None:
        """Every order that may still be at the broker on those markets, read back there."""
        with self.sessions() as session:
            live = [order.id for order in self._journal.live_orders(session) if order.symbol in symbols]
        for order_id in live:
            self._read_order(order_id, now)

    def _read_fills(self, now: datetime) -> None:
        """The account's fills since the last one kept, each written once, then those
        not counted yet counted. One settling a market has its orders read back
        first: a stop filled just before took its part of what was held."""
        self._fills_due = False
        if not isinstance(self.broker, AbstractFillReader):
            return
        with self.sessions() as session:
            last = self._journal.last_fill_at(session)
        since = (last.replace(tzinfo=UTC) if last is not None else self._started_at) - timedelta(seconds=self.settings.fills_overlap)
        fills = self._reach(lambda: self.broker.read_fills(since))
        with self.sessions() as session:
            self._keep_fills(session, fills)
            session.commit()
            settled = {fill.symbol for fill in self._journal.unbooked_fills(session) if fill.settlement}
        self._read_back(settled, now)
        with self.sessions() as session:
            self._book_fills(session, naive(now))
            session.commit()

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
        self.lots.exited(session, lot.id, left, average_price(self._closed_of(session, lot.id)), at)
        if left == 0:
            self._end_intent_of(session, order, OrderIntentStatus.DONE, None, at)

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

    def _refused(self, order_id: UUID, refusal: BrokerRefusalException, now: datetime) -> None:
        """The broker said no: the order is not there. Asked too much, or sent too
        late to be taken, it is asked again at its turn — no sooner than its step
        allows, an opening no older than `open_max_age`; the order it was to
        replace gone, that one is read back; anything else is said on its lot —
        an opening or a closing given up until whoever decides asks again, a
        price to rest asked again later, less and less often."""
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
                    self._wait_refused(f"rest:{order.subject}:{order.purpose}" if replaced_id is None else f"move:{replaced_id}", now.timestamp())
            session.commit()
        self.logger.warning("Order %s refused: %s", order_id.hex, reason)
        if refusal.kind is RefusalKind.RATE_LIMITED:
            self._budget.calm(now.timestamp())
        elif refusal.kind is RefusalKind.GONE and replaced_id is not None:
            self._read_order(replaced_id, now)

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
        if lot is None or lot.status is not LotStatus.OPEN or resting or not lot.quantity:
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
        else is sent for its lot.

        Its expiry counts from the moment it is sent, not from the step's start:
        a step sending many — the entries a bar opens all at once, each read and
        sent in turn — would otherwise send its last ones already expired."""
        order_id = uuid7()
        sent_at = max(now, self.clock())
        expires = sent_at + timedelta(seconds=self.settings.action_expiry)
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
                dateCreated=naive(sent_at),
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

    def _settle(self, now: datetime) -> None:
        """What became of the orders whose fate is not known, and of those something
        was said of: each read back at the broker, before anything is done."""
        with self.sessions() as session:
            live = [(order.id, order.status, order.clientOrderId) for order in self._journal.live_orders(session)]
        # One naming no order still there is forgotten; the others, once read — a pass stopped midway loses none.
        self._hints &= {client_order_id for _, _, client_order_id in live}
        for order_id, status, client_order_id in live:
            if status == OrderJournalStatus.SENT.value or client_order_id in self._hints:
                self._read_order(order_id, now)
                self._hints.discard(client_order_id)

    def _spares_reading(self) -> bool:
        return not isinstance(self.broker, AbstractReadingBudget) or self.broker.can_spare_reading()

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

    # What it tells
    def _tell_pace(self, was_paced: bool, stamp: float) -> None:
        paced = self._budget.paced(stamp)
        if paced and not was_paced:
            self._tell_anomaly(SIGNAL_ALLOWANCE_SPENT, f"{self.account} has spent its allowance of actions: one every {self.settings.pace:g} s from now.", None, {})
        elif was_paced and not paced:
            self._tell_recovery(SIGNAL_ALLOWANCE_SPENT, None)

    def _tell_recovery(self, code: str, fingerprint: str | None) -> None:
        key = f"{code}:{fingerprint}"
        if key not in self._told:
            return
        self._told.discard(key)
        self.logger.info("%s: recovered (%s)", code, fingerprint)
        if self.reporter is not None:
            self.reporter.recovery(self.remote_key, code, fingerprint=fingerprint)

    def _to_examine(self, book: str, difference: tuple[Decimal, Decimal], stamp: float) -> bool:
        """Whether a book that differs is looked into now: it was not yet, or not as
        it differs now, or long enough ago — twice as long each time."""
        known = self._examined.get(book)
        if known is None or known[0] != difference:
            return True
        return stamp - known[1] >= min(self.settings.audit_every, self.settings.watch_every * 2 ** (known[2] - 1))

    def _tried(self, key: str, stamp: float) -> None:
        """A step sent an action: the same one is not tried again before a while,
        twice as long each time — whatever it is, nothing is asked of a broker
        in a loop."""
        count = self._tries.get(key, (0, 0.0))[0] + 1
        self._tries[key] = (count, stamp + min(LONGEST_WAIT, self.settings.pace * 2 ** (count - 1)))

    def _wait_refused(self, key: str, stamp: float) -> None:
        """A step its broker said no to: tried again, but no sooner than `rest_retry`,
        twice as long each time. A broker says no for a reason that lasts, and
        each asking is one action of the account's allowance."""
        count = max(1, self._tries.get(key, (0, 0.0))[0])
        self._tries[key] = (count, stamp + min(self.settings.rest_retry_most, self.settings.rest_retry * 2 ** (count - 1)))

    def _watch(self, now: datetime) -> None:
        """What the broker holds read against the books. Where they differ, an order
        resting there was filled, or the account's owner traded by hand: the
        resting orders of those markets are read back, then the fills — when
        the difference shows or changes, then twice as long after each time,
        up to `audit_every`: what nothing explains is not explained by asking
        again. What still differs past `mismatch_grace` is told, and nothing
        more is opened on that market until its books agree."""
        stamp = now.timestamp()
        self._watched_at = stamp
        held = held_of(self._reach(self.broker.read_positions), self.position_mode)
        differing = self._differing(held)
        due = {book for book, difference in differing.items() if self._to_examine(book, difference, stamp)}
        if due:
            self._read_back({book.split("|")[0] for book in due}, now)
            self._read_fills(now)
            differing = self._differing(held)
            for book in due & differing.keys():
                known = self._examined.get(book)
                self._examined[book] = (differing[book], stamp, known[2] + 1 if known is not None and known[0] == differing[book] else 1)
        for book in [book for book in self._examined if book not in differing]:
            del self._examined[book]
        for book in list(self._mismatches):
            if book not in differing:
                del self._mismatches[book]
                self._tell_recovery(SIGNAL_POSITION_MISMATCH, book)
        for book, (at_broker, said) in differing.items():
            since = self._mismatches.setdefault(book, stamp)
            if stamp - since >= self.settings.mismatch_grace:
                self._tell_anomaly(
                    SIGNAL_POSITION_MISMATCH,
                    f"{self.account} holds {at_broker} of {book} at its broker where its lots say {said}: nothing more is opened there until they agree.",
                    book,
                    {"held": str(at_broker), "said": str(said)},
                )

    def _write_resting(self, session: Session, lot_id: str) -> None:
        """What rests at the broker for a lot now, by the journal."""
        resting: dict[str, Decimal | None] = {OrderPurpose.STOP.value: None, OrderPurpose.TARGET.value: None}
        for order in self._journal.orders_of(session, lot_id):
            if order.purpose in resting and order.status == OrderJournalStatus.OPEN.value:
                resting[order.purpose] = Decimal(order.triggerPrice)
        self.lots.resting(session, lot_id, resting[OrderPurpose.STOP.value], resting[OrderPurpose.TARGET.value])
        lot = self.lots.find(session, self.account, lot_id)
        if lot is None or lot.resting_error is None:
            return
        asked = [(resting[purpose], wanted) for purpose, wanted in ((OrderPurpose.STOP.value, lot.stop_price), (OrderPurpose.TARGET.value, lot.target_price)) if wanted is not None]
        if all(at is not None and abs(wanted - at) / at < self.settings.rest_move_tight for at, wanted in asked):
            # All it asks rests, where it asks: what was said of a refusal no longer holds.
            self.lots.rest_refused(session, lot_id, None)
