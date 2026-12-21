from __future__ import annotations

from wexample_trading.entity.engine_account import EngineAccount
from wexample_trading.entity.fill import Fill
from wexample_trading.entity.order import Order
from wexample_trading.entity.order_intent import OrderIntent
from wexample_trading.entity.paper_ledger import PaperLedger


generated_entities = [
    EngineAccount,
    Fill,
    Order,
    OrderIntent,
    PaperLedger,
]
all_entities = list(generated_entities)
