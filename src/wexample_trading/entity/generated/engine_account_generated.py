from __future__ import annotations

from sqlalchemy import DateTime, String
from sqlalchemy.orm import Mapped, declared_attr, mapped_column


class EngineAccountGenerated:
    @classmethod
    def get_entity_name(cls) -> str:
        return 'engine_account'

    @classmethod
    def get_table_name(cls) -> str:
        return 'trading_engine_account'

    @declared_attr
    def account(cls) -> Mapped[object]:
        return mapped_column(String(64), nullable=False)
    @declared_attr
    def dateUpdated(cls) -> Mapped[object]:
        return mapped_column('date_updated', DateTime, nullable=False)
    @declared_attr
    def hold(cls) -> Mapped[object]:
        return mapped_column(String(16), nullable=False)
