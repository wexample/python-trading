from __future__ import annotations

from decimal import Decimal

from wexample_helpers.classes.base_class import BaseClass
from wexample_helpers.classes.field import public_field
from wexample_helpers.decorator.base_class import base_class
from wexample_remote_market_broker.helper.amount import decimal_amount


@base_class
class EngineSettings(BaseClass):
    """How an account's engine paces itself and how far it trusts what it does
    not know yet. Every duration is in seconds."""

    action_expiry: float = public_field(default=15.0, description="How long an order sent may still be taken by its broker.")
    allowance_every: float = public_field(default=300.0, description="How often the account's allowance of actions is read at its broker.")
    allowance_margin: int = public_field(default=200, description="How many actions before the end of its allowance the account is paced.")
    allowance_reserve: int = public_field(
        default=1000, description="Under how many actions left a resting price is moved only once it is far off: the rest is kept for what closes."
    )
    audit_every: float = public_field(default=60.0, description="How often every order resting at the broker is read against the journal.")
    dust: Decimal = public_field(default=Decimal("1e-9"), converter=decimal_amount, description="Under this, a quantity left is rounding, not a position.")
    fills_overlap: float = public_field(default=60.0, description="How far before the last fill kept the fills are read again.")
    lost_grace: float = public_field(default=15.0, description="How long past its expiry an order the broker does not know is waited for before it is said lost.")
    markets_every: float = public_field(default=3600.0, description="How often the broker's markets are listed again.")
    min_order_margin: Decimal = public_field(
        default=Decimal("1.05"), converter=decimal_amount, description="How far above its market's smallest order an opening is sent: a market order's price is a little off the one it was sized at."
    )
    mismatch_grace: float = public_field(default=30.0, description="How long the broker may hold something else than the books before it is an anomaly.")
    open_max_age: float = public_field(default=120.0, description="How old an opening asked may be when it is sent: past it, the market it was decided on is gone.")
    pace: float = public_field(default=11.0, description="Paced, how long between two actions: Hyperliquid takes one every ten seconds past its allowance.")
    paced_for: float = public_field(default=3600.0, description="How long the account stays paced after a refusal saying it sent too much.")
    rest_move: Decimal = public_field(default=Decimal("0.001"), converter=decimal_amount, description="How far a resting price has to be from where it is asked to be moved, a share of it.")
    rest_move_tight: Decimal = public_field(default=Decimal("0.003"), converter=decimal_amount, description="The same, once the allowance is under its reserve.")
    rest_retry: float = public_field(default=900.0, description="How long a price its broker refused to rest, or dropped, waits before it is asked again; twice as long each time.")
    rest_retry_most: float = public_field(default=86400.0, description="The longest such a price waits before it is asked again.")
    unreachable_pause: float = public_field(default=5.0, description="How long nothing is asked of a broker that did not answer; doubled each time, a minute at most.")
    watch_every: float = public_field(default=3.0, description="How often what the broker holds is read against the books.")
