from __future__ import annotations

from sqlalchemy import Boolean, DateTime, ForeignKey, Numeric, String, Uuid
from sqlalchemy.orm import Mapped, declared_attr, mapped_column, relationship


class FillGenerated:
    @classmethod
    def get_entity_name(cls) -> str:
        return 'fill'

    @classmethod
    def get_table_name(cls) -> str:
        return 'trading_fill'

    @declared_attr
    def account(cls) -> Mapped[object]:
        return mapped_column(String(64), nullable=False)
    @declared_attr
    def booked(cls) -> Mapped[object]:
        return mapped_column(Boolean, nullable=False)
    @declared_attr
    def dateExecuted(cls) -> Mapped[object]:
        return mapped_column('date_executed', DateTime, nullable=False)
    @declared_attr
    def externalId(cls) -> Mapped[object]:
        return mapped_column('external_id', String(128), nullable=False)
    @declared_attr
    def externalOrderId(cls) -> Mapped[object]:
        return mapped_column('external_order_id', String(64), nullable=True)
    @declared_attr
    def fee(cls) -> Mapped[object]:
        return mapped_column(Numeric(36, 18), nullable=False)
    @declared_attr
    def feeCurrencyCode(cls) -> Mapped[object]:
        return mapped_column('fee_currency_code', String(16), nullable=False)
    @declared_attr
    def order(cls) -> Mapped[object]:
        return relationship('Order', foreign_keys='Fill.order_id', lazy='select')

    @declared_attr
    def order_id(cls) -> Mapped[object]:
        return mapped_column(Uuid, ForeignKey('trading_order.id'), nullable=True)
    @declared_attr
    def price(cls) -> Mapped[object]:
        return mapped_column(Numeric(36, 18), nullable=False)
    @declared_attr
    def quantity(cls) -> Mapped[object]:
        return mapped_column(Numeric(36, 18), nullable=False)
    @declared_attr
    def realizedPnl(cls) -> Mapped[object]:
        return mapped_column('realized_pnl', Numeric(36, 18), nullable=True)
    @declared_attr
    def settlement(cls) -> Mapped[object]:
        return mapped_column(Boolean, nullable=False)
    @declared_attr
    def side(cls) -> Mapped[object]:
        return mapped_column(String(8), nullable=False)
    @declared_attr
    def symbol(cls) -> Mapped[object]:
        return mapped_column(String(64), nullable=False)
