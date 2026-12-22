from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from wexample_helpers.classes.base_class import BaseClass
from wexample_helpers.classes.field import public_field
from wexample_helpers.decorator.base_class import base_class
from wexample_remote_market_broker.classes.abstract_paper_ledger import (
    AbstractPaperLedger,
)
from wexample_remote_market_broker.classes.paper_account_state import PaperAccountState

from wexample_trading.entity.paper_ledger import PaperLedger


@base_class
class OrmPaperLedger(AbstractPaperLedger, BaseClass):
    """Paper accounts kept in the application's database (`trading_paper_ledger`):
    a simulated account holds, started again, what it held — its positions, its
    resting orders, each under the name the engine gave it."""

    sessions: Callable[[], Any] = public_field(description="What opens a session on the database the ledger is in.")

    def load(self, account: str) -> PaperAccountState | None:
        with self.sessions() as session:
            row = session.scalar(select(PaperLedger).where(PaperLedger.account == account))
            return None if row is None else PaperAccountState.from_dict(row.state)

    def save(self, account: str, state: PaperAccountState) -> None:
        now = datetime.now(UTC).replace(tzinfo=None)
        with self.sessions() as session:
            row = session.scalar(select(PaperLedger).where(PaperLedger.account == account))
            if row is None:
                session.add(PaperLedger(account=account, state=state.to_dict(), dateUpdated=now))
            else:
                # A new object each time: one changed in place is the same to the ORM, and not written.
                row.state, row.dateUpdated = state.to_dict(), now
            session.commit()
