from __future__ import annotations

from wexample_orm.entity.abstract_entity import AbstractEntity

from wexample_trading.entity.generated.engine_account_generated import (
    EngineAccountGenerated,
)

__all__ = ["EngineAccount", "EngineAccountGenerated"]


class EngineAccount(EngineAccountGenerated, AbstractEntity):
    pass
