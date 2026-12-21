from __future__ import annotations

from enum import Enum


class OrderIntentAction(str, Enum):
    """What an intent asks of the account's engine, about one lot: `open` it, at
    the market; `close` it, at the market; `rest` the prices it is to close at
    at the broker — its stop, its target, none to take them off."""

    OPEN = "open"
    CLOSE = "close"
    REST = "rest"
