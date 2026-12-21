from __future__ import annotations

from wexample_orm.entity.abstract_entity import AbstractEntity

from wexample_trading.entity.generated.order_intent_generated import (
    OrderIntentGenerated,
)

__all__ = ["OrderIntent", "OrderIntentGenerated"]


class OrderIntent(OrderIntentGenerated, AbstractEntity):
    pass
