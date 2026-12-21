from __future__ import annotations

from enum import Enum


class LotStatus(str, Enum):
    """Where a lot stands. Whoever decides writes it `requested`; every other
    status is written by the account's engine: `open` once its entry is filled,
    `closing` once it is asked closed, `closed` once nothing of it is held,
    `failed` when its entry was refused."""

    REQUESTED = "requested"
    OPEN = "open"
    CLOSING = "closing"
    CLOSED = "closed"
    FAILED = "failed"
