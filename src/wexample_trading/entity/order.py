from __future__ import annotations

from wexample_orm.entity.abstract_entity import AbstractEntity

from wexample_trading.entity.generated.order_generated import (
    OrderGenerated,
)

__all__ = ["Order", "OrderGenerated"]


class Order(OrderGenerated, AbstractEntity):
    pass
