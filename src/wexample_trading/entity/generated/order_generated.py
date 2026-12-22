from __future__ import annotations

from sqlalchemy import Boolean, DateTime, ForeignKey, Numeric, String, Text, Uuid
from sqlalchemy.orm import Mapped, declared_attr, mapped_column, relationship


class OrderGenerated:
    @classmethod
    def get_entity_name(cls) -> str:
        return 'order'

    @classmethod
    def get_table_name(cls) -> str:
        return 'trading_order'

    @declared_attr
    def account(cls) -> Mapped[object]:
        return mapped_column(String(64), nullable=False)
    @declared_attr
    def averagePrice(cls) -> Mapped[object]:
        return mapped_column('average_price', Numeric(36, 18), nullable=True)
    @declared_attr
    def clientOrderId(cls) -> Mapped[object]:
        return mapped_column('client_order_id', String(64), nullable=False)
    @declared_attr
    def dateClosed(cls) -> Mapped[object]:
        return mapped_column('date_closed', DateTime, nullable=True)
    @declared_attr
    def dateCreated(cls) -> Mapped[object]:
        return mapped_column('date_created', DateTime, nullable=False)
    @declared_attr
    def dateExpires(cls) -> Mapped[object]:
        return mapped_column('date_expires', DateTime, nullable=True)
    @declared_attr
    def externalId(cls) -> Mapped[object]:
        return mapped_column('external_id', String(64), nullable=True)
    @declared_attr
    def fees(cls) -> Mapped[object]:
        return mapped_column(Numeric(36, 18), nullable=False)
    @declared_attr
    def filledQuantity(cls) -> Mapped[object]:
        return mapped_column('filled_quantity', Numeric(36, 18), nullable=False)
    @declared_attr
    def intent(cls) -> Mapped[object]:
        return relationship('OrderIntent', foreign_keys='Order.intent_id', lazy='select')

    @declared_attr
    def intent_id(cls) -> Mapped[object]:
        return mapped_column(Uuid, ForeignKey('trading_order_intent.id'), nullable=True)
    @declared_attr
    def positionSide(cls) -> Mapped[object]:
        return mapped_column('position_side', String(8), nullable=True)
    @declared_attr
    def purpose(cls) -> Mapped[object]:
        return mapped_column(String(16), nullable=False)
    @declared_attr
    def quantity(cls) -> Mapped[object]:
        return mapped_column(Numeric(36, 18), nullable=False)
    @declared_attr
    def reason(cls) -> Mapped[object]:
        return mapped_column(Text, nullable=True)
    @declared_attr
    def reduceOnly(cls) -> Mapped[object]:
        return mapped_column('reduce_only', Boolean, nullable=False)
    @declared_attr
    def replacedClientOrderId(cls) -> Mapped[object]:
        return mapped_column('replaced_client_order_id', String(64), nullable=True)
    @declared_attr
    def side(cls) -> Mapped[object]:
        return mapped_column(String(8), nullable=False)
    @declared_attr
    def status(cls) -> Mapped[object]:
        return mapped_column(String(16), nullable=False)
    @declared_attr
    def subject(cls) -> Mapped[object]:
        return mapped_column(String(64), nullable=True)
    @declared_attr
    def symbol(cls) -> Mapped[object]:
        return mapped_column(String(64), nullable=False)
    @declared_attr
    def triggerPrice(cls) -> Mapped[object]:
        return mapped_column('trigger_price', Numeric(36, 18), nullable=True)
    @declared_attr
    def type(cls) -> Mapped[object]:
        return mapped_column(String(24), nullable=False)
