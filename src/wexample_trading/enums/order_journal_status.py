from __future__ import annotations

from enum import Enum


class OrderJournalStatus(str, Enum):
    """Where an order of the journal stands — the engine's own account of it,
    not the broker's:

    - `sent`: written, then sent; what the broker made of it is not known yet.
      The one status a restart has to settle before anything else is sent.
    - `open`: the broker holds it, resting.
    - `filled`, `cancelled`, `refused`: how the broker ended it — one
      `cancelled` may have been filled in part.
    - `lost`: the broker never heard of it, and no longer can: what sent it has
      expired."""

    SENT = "sent"
    OPEN = "open"
    FILLED = "filled"
    CANCELLED = "cancelled"
    REFUSED = "refused"
    LOST = "lost"
