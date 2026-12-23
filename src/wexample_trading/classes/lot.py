from __future__ import annotations

from decimal import Decimal

from wexample_helpers.classes.base_class import BaseClass
from wexample_helpers.classes.field import public_field
from wexample_helpers.decorator.base_class import base_class
from wexample_remote_market_broker.enums.position_side import PositionSide
from wexample_remote_market_broker.helper.amount import decimal_amount, optional_amount

from wexample_trading.enums.lot_status import LotStatus


@base_class
class Lot(BaseClass):
    """What an account's engine reads of a lot: a position on one market, one
    way, kept apart by the application whatever its broker sums it with —
    several strategies' lots on one market are one position there.

    The application keeps its lots as it likes (`AbstractLotStore`); this is
    what the engine needs of one, no more. `manual` says the lot is not one the
    application opened: what the account holds beyond its lots, by its owner's
    hand at the broker — counted in what the account holds, closed as any
    other, never opened nor rested by the engine."""

    id: str = public_field(description="The application's own name for it: what intents and orders call their subject.")
    leverage: int = public_field(default=1, description="The leverage its market is to be set at when it is the first held there.")
    manual: bool = public_field(default=False, description="Held beyond the application's lots, by hand at the broker.")
    notional: Decimal = public_field(default=Decimal(0), converter=decimal_amount, description="What it is to be worth at its opening, in the account's currency.")
    quantity: Decimal | None = public_field(default=None, converter=optional_amount, description="How much it holds; none before it is open.")
    resting_error: str | None = public_field(default=None, description="Why what it asks does not all rest at its broker, in the broker's words: asked again later, less and less often.")
    side: PositionSide = public_field(description="Which way it bets.")
    status: LotStatus = public_field(description="Where it stands.")
    stop_price: Decimal | None = public_field(default=None, converter=optional_amount, description="The stop it is to close at at the broker.")
    symbol: str = public_field(description="The broker's own name of its market.")
    target_price: Decimal | None = public_field(default=None, converter=optional_amount, description="The target it is to close at at the broker.")

    def is_long(self) -> bool:
        return self.side is PositionSide.LONG

    def signed_quantity(self) -> Decimal:
        """What it holds as a net holding counts it: above zero long, under zero short."""
        quantity = self.quantity or Decimal(0)
        return quantity if self.is_long() else -quantity
