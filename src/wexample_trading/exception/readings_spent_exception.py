from __future__ import annotations

from typing import ClassVar

from wexample_helpers.decorator.base_class import base_class
from wexample_helpers.exception.undefined_exception import UndefinedException


@base_class
class ReadingsSpentException(UndefinedException):
    """The account has read, for now, its share of what its broker lets it read:
    the engine stops its pass where it is — everything it did so far is written —
    and goes on at its next step. Nothing is wrong and nothing is told: the
    broker was not reached for. Raised and caught inside the engine."""

    error_code: ClassVar[str] = "TRADING_READINGS_SPENT"
