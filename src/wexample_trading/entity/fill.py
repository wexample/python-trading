from __future__ import annotations

from wexample_orm.entity.abstract_entity import AbstractEntity

from wexample_trading.entity.generated.fill_generated import (
    FillGenerated,
)

__all__ = ["Fill", "FillGenerated"]


class Fill(FillGenerated, AbstractEntity):
    pass
