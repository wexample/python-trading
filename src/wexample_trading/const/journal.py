from __future__ import annotations

from wexample_trading.enums.lot_status import LotStatus
from wexample_trading.enums.order_journal_status import OrderJournalStatus
from wexample_trading.enums.order_purpose import OrderPurpose

# The orders that may still be at the broker: what the engine looks at again.
LIVE_ORDER_STATUSES = (OrderJournalStatus.SENT.value, OrderJournalStatus.OPEN.value)

# The orders resting at the broker for a lot, and those reducing it — the three that close.
RESTING_PURPOSES = (OrderPurpose.STOP.value, OrderPurpose.TARGET.value)
CLOSING_PURPOSES = (OrderPurpose.EXIT.value, OrderPurpose.STOP.value, OrderPurpose.TARGET.value)

# The lots the engine works on, and those an account holds: what its net sums.
WORKING_LOT_STATUSES = (LotStatus.REQUESTED, LotStatus.OPEN, LotStatus.CLOSING)
HELD_LOT_STATUSES = (LotStatus.OPEN, LotStatus.CLOSING)

# Why the engine itself took an order off: what tells it from one the broker dropped.
REASON_TAKEN_OFF = "taken off"
REASON_REPLACED = "replaced"
REASON_LOST = "never reached the broker"

# The parameters of a `rest` intent: the prices asked, decimal text; none or absent, none.
PARAMETER_STOP = "stop"
PARAMETER_TARGET = "target"
