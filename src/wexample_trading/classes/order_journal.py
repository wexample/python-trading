from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import func, select
from wexample_helpers.classes.base_class import BaseClass
from wexample_helpers.classes.field import public_field
from wexample_helpers.decorator.base_class import base_class

from wexample_trading.const.journal import LIVE_ORDER_STATUSES
from wexample_trading.entity.fill import Fill
from wexample_trading.entity.order import Order
from wexample_trading.entity.order_intent import OrderIntent
from wexample_trading.enums.order_intent_status import OrderIntentStatus
from wexample_trading.enums.order_journal_status import OrderJournalStatus

if TYPE_CHECKING:
    from sqlalchemy.orm import Session


@base_class
class OrderJournal(BaseClass):
    """One account's intents, orders and fills, as its engine reads them: every
    reading the engine needs of the three tables, in one place, each through
    the session it is given."""

    account: str = public_field(description="The account whose journal it reads.")

    def pending_intents(self, session: Session) -> list[OrderIntent]:
        """The intents waiting, in the order they were asked: an id is made from its moment."""
        return list(session.scalars(
            select(OrderIntent)
            .where(OrderIntent.account == self.account, OrderIntent.status == OrderIntentStatus.PENDING.value)
            .order_by(OrderIntent.id)
        ))

    def live_orders(self, session: Session) -> list[Order]:
        """The orders that may still be at the broker, the oldest first."""
        return list(session.scalars(
            select(Order).where(Order.account == self.account, Order.status.in_(LIVE_ORDER_STATUSES)).order_by(Order.id)
        ))

    def has_sent(self, session: Session) -> bool:
        """Whether an order's fate is not known yet."""
        return session.scalar(
            select(func.count()).select_from(Order).where(Order.account == self.account, Order.status == OrderJournalStatus.SENT.value)
        ) > 0

    def knows_account(self, session: Session) -> bool:
        """Whether anything of the account was ever written: an order, or a fill."""
        return (
            session.scalar(select(func.count()).select_from(Order).where(Order.account == self.account)) > 0
            or session.scalar(select(func.count()).select_from(Fill).where(Fill.account == self.account)) > 0
        )

    def orders_of(self, session: Session, subject: str) -> list[Order]:
        """Every order sent for one lot, the oldest first."""
        return list(session.scalars(select(Order).where(Order.account == self.account, Order.subject == subject).order_by(Order.id)))

    def find_order(self, session: Session, order_id: UUID) -> Order | None:
        return session.get(Order, order_id)

    def find_by_client_order_id(self, session: Session, client_order_id: str) -> Order | None:
        return session.scalar(select(Order).where(Order.account == self.account, Order.clientOrderId == client_order_id))

    def find_by_external_id(self, session: Session, external_id: str) -> Order | None:
        return session.scalar(
            select(Order).where(Order.account == self.account, Order.externalId == external_id).order_by(Order.id.desc()).limit(1)
        )

    def known_fill_ids(self, session: Session, external_ids: list[str]) -> set[str]:
        """Which of those fills are kept already, by the broker's id of them."""
        if not external_ids:
            return set()
        return set(session.scalars(select(Fill.externalId).where(Fill.account == self.account, Fill.externalId.in_(external_ids))))

    def last_fill_at(self, session: Session) -> datetime | None:
        """When the latest fill kept was executed; none kept, none."""
        return session.scalar(select(func.max(Fill.dateExecuted)).where(Fill.account == self.account))

    def unbooked_fills(self, session: Session) -> list[Fill]:
        """The fills not counted in the books yet, the oldest first."""
        return list(session.scalars(
            select(Fill).where(Fill.account == self.account, Fill.booked.is_(False)).order_by(Fill.dateExecuted, Fill.id)
        ))

    def fees_of_order(self, session: Session, order_id: UUID) -> Decimal:
        return Decimal(str(session.scalar(select(func.coalesce(func.sum(Fill.fee), 0)).where(Fill.order_id == order_id))))

    def fees_of_subject(self, session: Session, subject: str) -> Decimal:
        return Decimal(str(session.scalar(
            select(func.coalesce(func.sum(Order.fees), 0)).where(Order.account == self.account, Order.subject == subject)
        )))
