from __future__ import annotations

from enum import Enum


class OrderIntentStatus(str, Enum):
    """Where an intent stands. Whoever asks writes it `pending`, and nothing
    more: the account's engine alone says how it ended — `done`; `refused`,
    with why; `superseded`, a later one about the same lot having taken its
    place before it was acted on."""

    PENDING = "pending"
    DONE = "done"
    REFUSED = "refused"
    SUPERSEDED = "superseded"
