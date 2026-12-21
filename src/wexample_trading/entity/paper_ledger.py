from __future__ import annotations

from wexample_orm.entity.abstract_entity import AbstractEntity

from wexample_trading.entity.generated.paper_ledger_generated import (
    PaperLedgerGenerated,
)

__all__ = ["PaperLedger", "PaperLedgerGenerated"]


class PaperLedger(PaperLedgerGenerated, AbstractEntity):
    pass
