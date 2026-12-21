from __future__ import annotations

from enum import Enum


class OrderPurpose(str, Enum):
    """What an order does for its lot: its `entry` opens it, its `exit` closes
    it at the market, its `stop` and its `target` rest at the broker to close
    it there."""

    ENTRY = "entry"
    EXIT = "exit"
    STOP = "stop"
    TARGET = "target"
