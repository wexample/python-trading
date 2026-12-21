from __future__ import annotations

from enum import Enum


class EngineHold(str, Enum):
    """What an engine does of an account: `none`, nothing — whatever ran it before
    still does —; `observing`, it reads the account and says what it sees,
    acting on nothing; `holding`, it is the one acting there, and the only one."""

    NONE = "none"
    OBSERVING = "observing"
    HOLDING = "holding"
