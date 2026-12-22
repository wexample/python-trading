from __future__ import annotations

from sqlalchemy import JSON, DateTime, String, Text
from sqlalchemy.orm import Mapped, declared_attr, mapped_column


class OrderIntentGenerated:
    @classmethod
    def get_entity_name(cls) -> str:
        return 'order_intent'

    @classmethod
    def get_table_name(cls) -> str:
        return 'trading_order_intent'

    @declared_attr
    def account(cls) -> Mapped[object]:
        return mapped_column(String(64), nullable=False)
    @declared_attr
    def action(cls) -> Mapped[object]:
        return mapped_column(String(16), nullable=False)
    @declared_attr
    def dateClosed(cls) -> Mapped[object]:
        return mapped_column('date_closed', DateTime, nullable=True)
    @declared_attr
    def dateCreated(cls) -> Mapped[object]:
        return mapped_column('date_created', DateTime, nullable=False)
    @declared_attr
    def parameters(cls) -> Mapped[object]:
        return mapped_column(JSON, nullable=False)
    @declared_attr
    def reason(cls) -> Mapped[object]:
        return mapped_column(Text, nullable=True)
    @declared_attr
    def source(cls) -> Mapped[object]:
        return mapped_column(String(32), nullable=True)
    @declared_attr
    def status(cls) -> Mapped[object]:
        return mapped_column(String(16), nullable=False)
    @declared_attr
    def subject(cls) -> Mapped[object]:
        return mapped_column(String(64), nullable=False)
