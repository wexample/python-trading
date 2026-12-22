from __future__ import annotations

from sqlalchemy import JSON, DateTime, String
from sqlalchemy.orm import Mapped, declared_attr, mapped_column


class PaperLedgerGenerated:
    @classmethod
    def get_entity_name(cls) -> str:
        return 'paper_ledger'

    @classmethod
    def get_table_name(cls) -> str:
        return 'trading_paper_ledger'

    @declared_attr
    def account(cls) -> Mapped[object]:
        return mapped_column(String(64), nullable=False)
    @declared_attr
    def dateUpdated(cls) -> Mapped[object]:
        return mapped_column('date_updated', DateTime, nullable=False)
    @declared_attr
    def state(cls) -> Mapped[object]:
        return mapped_column(JSON, nullable=False)
