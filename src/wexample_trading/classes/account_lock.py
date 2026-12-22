from __future__ import annotations

import hashlib
from typing import Any

from sqlalchemy import text
from wexample_helpers.classes.base_class import BaseClass
from wexample_helpers.classes.field import public_field
from wexample_helpers.classes.private_field import private_field
from wexample_helpers.decorator.base_class import base_class


@base_class
class AccountLock(BaseClass):
    """What keeps an account to one engine: a PostgreSQL advisory lock named after
    the account, held by a connection of its own for as long as the engine
    lives. A second process asking for the same account is told no; a process
    that dies gives it back with its connection, nothing to clean.

    Two engines on one account would each send what the other already sent:
    whatever starts one takes this first, and starts nothing without it. On a
    database without advisory locks — SQLite, a test's — it grants every
    asking: there, a test is the only process."""

    account: str = public_field(description="The account to keep.")
    engine: Any = public_field(description="The SQLAlchemy engine of the database the journal is in.")
    _connection: Any = private_field(default=None, description="The connection holding the lock.")

    def acquire(self) -> bool:
        """Whether the account is this process's now."""
        if self.engine.dialect.name != "postgresql":
            return True
        if self._connection is not None:
            return True
        connection = self.engine.connect()
        if connection.execute(text("SELECT pg_try_advisory_lock(:key)"), {"key": self.key()}).scalar():
            self._connection = connection
            return True
        connection.close()
        return False

    def key(self) -> int:
        """The lock's number: the account's name, as a signed 64-bit integer."""
        return int.from_bytes(hashlib.sha256(f"wexample_trading:{self.account}".encode()).digest()[:8], "big", signed=True)

    def release(self) -> None:
        if self._connection is not None:
            self._connection.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": self.key()})
            self._connection.close()
            self._connection = None
