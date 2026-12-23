from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import select
from wexample_helpers.classes.base_class import BaseClass
from wexample_helpers.decorator.base_class import base_class

from wexample_trading.entity.engine_account import EngineAccount
from wexample_trading.enums.engine_hold import EngineHold

if TYPE_CHECKING:
    from sqlalchemy.orm import Session


@base_class
class EngineAccounts(BaseClass):
    """How each account is held (`trading_engine_account`), as the application's
    operator set it: read here, never written — the one setting that says who
    acts on an account is not an engine's to change."""

    def engaged(self, session: Session) -> dict[str, EngineHold]:
        """The accounts an engine runs for, observed or held, by name."""
        rows = session.execute(select(EngineAccount.account, EngineAccount.hold).where(EngineAccount.hold != EngineHold.NONE.value))
        return {account: EngineHold(hold) for account, hold in rows}

    def hold_of(self, session: Session, account: str) -> EngineHold:
        """How an account is held: not at all, for one never set."""
        hold = session.scalar(select(EngineAccount.hold).where(EngineAccount.account == account))
        return EngineHold.NONE if hold is None else EngineHold(hold)

    def is_held(self, session: Session, account: str) -> bool:
        """Whether an engine acts on that account: what whoever decides asks before
        writing an intent — of an account no engine holds, nothing is asked:
        nobody would do it."""
        return self.hold_of(session, account) is EngineHold.HOLDING
