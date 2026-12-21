from __future__ import annotations

from typing import ClassVar

from wexample_helpers.decorator.base_class import base_class
from wexample_helpers.exception.undefined_exception import UndefinedException


@base_class
class BrokerSilentException(UndefinedException):
    """The account's broker gave no answer that can be read: the engine stops
    its pass where it is — everything it did so far is written — and asks
    nothing more for a while. Raised and caught inside the engine."""

    error_code: ClassVar[str] = "TRADING_BROKER_SILENT"
