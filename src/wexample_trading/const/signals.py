from __future__ import annotations

# What an account's engine tells of itself (wexample-remote's RemoteSignal), by code.

# The broker gave no answer; told again as a recovery once it does.
SIGNAL_BROKER_SILENT = "broker_silent"
# The broker holds something else than the books say, for longer than a fill takes to show: the account opens
# nothing more until they agree again.
SIGNAL_POSITION_MISMATCH = "position_mismatch"
# An order sent never reached the broker.
SIGNAL_ORDER_LOST = "order_lost"
# An order was filled for a lot that no longer holds anything: what it traded is the account's, beyond its lots.
SIGNAL_ORPHAN_FILL = "orphan_fill"
# The account's allowance of actions is spent: one action at a time from now.
SIGNAL_ALLOWANCE_SPENT = "allowance_spent"
