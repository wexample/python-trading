from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from wexample_helpers.classes.abstract_method import abstract_method

if TYPE_CHECKING:
    from sqlalchemy.orm import Session
    from wexample_remote_market_broker.enums.position_side import PositionSide

    from wexample_trading.classes.lot import Lot


class AbstractLotStore:
    """Where an application keeps its lots, as an account's engine reads and
    writes them. The engine is the only one to change a lot once it is asked:
    everything below but the two readings is written by it alone.

    Every call is given the engine's own session: what it writes of a lot is
    committed with what it writes of the order that made it — an order filled
    and its lot open are one transaction, never two. An implementation writes
    through that session and commits nothing itself."""

    @abstract_method
    def close_refused(self, session: Session, lot_id: str, reason: str) -> None:
        """Its closing refused: open still, and why."""

    @abstract_method
    def closing(self, session: Session, lot_id: str) -> None:
        """Asked closed: the engine has taken it up."""

    @abstract_method
    def entered(self, session: Session, lot_id: str, quantity: Decimal, price: Decimal, at: datetime) -> None:
        """Its entry filled: open, holding `quantity` bought or sold at `price` on average."""

    @abstract_method
    def exited(self, session: Session, lot_id: str, quantity_left: Decimal, price: Decimal, at: datetime) -> None:
        """Some of it closed: what it still holds, and the average price of what was
        closed of it so far. Nothing left, it is closed, at that price and moment."""

    @abstract_method
    def failed(self, session: Session, lot_id: str, reason: str) -> None:
        """Its entry refused: never opened, and why."""

    @abstract_method
    def fees(self, session: Session, lot_id: str, total: Decimal) -> None:
        """What its orders paid in all, in the account's currency."""

    @abstract_method
    def find(self, session: Session, account: str, lot_id: str) -> Lot | None:
        """One lot of that account, whatever its status; none of that name there."""

    @abstract_method
    def find_working(self, session: Session, account: str) -> list[Lot]:
        """The account's lots asked, open or closing, the oldest first — those held
        beyond them by hand (`manual`) with them."""

    @abstract_method
    def levels(self, session: Session, lot_id: str, stop: Decimal | None, target: Decimal | None) -> None:
        """The prices it is asked to close at at the broker from now on; none, no longer."""

    @abstract_method
    def manual_moved(
        self, session: Session, account: str, symbol: str, side: PositionSide | None, moved: Decimal, price: Decimal, at: datetime
    ) -> None:
        """The account's owner traded `moved` of that market by hand at the broker —
        above zero bought, under zero sold —, at that price: what the account
        holds there beyond the application's lots changes by as much. `side` is
        the side traded on an account holding a long and a short side by side;
        none on one holding their sum."""

    @abstract_method
    def rest_refused(self, session: Session, lot_id: str, reason: str | None) -> None:
        """Why what it asks does not all rest at its broker — refused, or dropped once
        resting —, in the broker's words: the engine asks again later. None once
        all it asks rests."""

    @abstract_method
    def resting(self, session: Session, lot_id: str, stop: Decimal | None, target: Decimal | None) -> None:
        """What rests at the broker for it now: its stop's price and its target's, none where none rests."""

    @abstract_method
    def settled(self, session: Session, lot_id: str, price: Decimal, at: datetime) -> None:
        """Closed by its broker, which settled the whole market — a share that splits,
        a contract that ends —, by no order of ours: at `price`, the average of
        all that was closed of it, and at `at`, when the market was settled.
        What was said of prices that did not rest for it no longer holds."""
