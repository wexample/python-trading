from __future__ import annotations

from decimal import ROUND_CEILING, ROUND_HALF_EVEN, Decimal
from typing import TYPE_CHECKING

from wexample_remote_market_broker.enums.fill_side import FillSide
from wexample_remote_market_broker.enums.order_type import OrderType
from wexample_remote_market_broker.enums.position_mode import PositionMode

from wexample_trading.const.journal import HELD_LOT_STATUSES
from wexample_trading.enums.lot_status import LotStatus
from wexample_trading.enums.order_purpose import OrderPurpose

if TYPE_CHECKING:
    from wexample_remote_market_broker.classes.account_order import AccountOrder
    from wexample_remote_market_broker.classes.account_position import AccountPosition
    from wexample_remote_market_broker.enums.position_side import PositionSide

    from wexample_trading.classes.lot import Lot


def average_price(pieces: list[tuple[Decimal, Decimal]]) -> Decimal | None:
    """The average price of quantities each traded at its own price; none traded, none."""
    traded = sum((quantity for quantity, _ in pieces), Decimal(0))
    if traded == 0:
        return None
    return sum((quantity * price for quantity, price in pieces), Decimal(0)) / traded


def book_of(position_mode: PositionMode, symbol: str, side: PositionSide | None) -> str:
    """Where a holding is summed at the broker: its market, or one side of it on an
    account holding a long and a short side by side."""
    return symbol if position_mode is PositionMode.NET or side is None else f"{symbol}|{side.value}"


def books_of(lots: list[Lot], position_mode: PositionMode) -> dict[str, Decimal]:
    """What the books say an account holds, by book: the lots held, each counted its way."""
    books: dict[str, Decimal] = {}
    for lot in lots:
        if lot.status in HELD_LOT_STATUSES:
            book = book_of(position_mode, lot.symbol, lot.side)
            books[book] = books.get(book, Decimal(0)) + lot.signed_quantity()
    return books


def differing_books(held: dict[str, Decimal], books: dict[str, Decimal], dust: Decimal) -> dict[str, tuple[Decimal, Decimal]]:
    """The books a broker holds otherwise than they say: what it holds, what they say."""
    differing = {}
    for book in sorted(set(books) | set(held)):
        at_broker, said = held.get(book, Decimal(0)), books.get(book, Decimal(0))
        if abs(at_broker - said) > dust * max(Decimal(1), abs(at_broker)):
            differing[book] = (at_broker, said)
    return differing


def held_of(positions: list[AccountPosition], position_mode: PositionMode) -> dict[str, Decimal]:
    """What a broker says an account holds, by book."""
    held: dict[str, Decimal] = {}
    for position in positions:
        book = book_of(position_mode, position.symbol, position.side)
        held[book] = held.get(book, Decimal(0)) + position.signed_quantity()
    return held


def match_resting(
    lots: list[Lot], orders: list[AccountOrder], dust: Decimal
) -> tuple[list[tuple[Lot, OrderPurpose, AccountOrder]], list[AccountOrder], list[tuple[Lot, OrderPurpose]]]:
    """The orders resting at a broker told apart, against the lots open: which rests
    for which lot — an order named by its sender, only reducing, waiting for a
    trigger, on the lot's market, closing its side, for what it holds; among
    several, the nearest the price the lot asks —; which rest for no lot;
    which price a lot asks that nothing rests at. The oldest lot is served
    first. An order placed by hand has no name: none of this is its business."""
    free = [
        order for order in orders
        if order.client_order_id is not None and order.reduce_only and order.is_open() and order.type in (OrderType.STOP_MARKET, OrderType.TAKE_PROFIT_MARKET)
    ]
    matched, bare = [], []
    for lot in lots:
        if lot.status is not LotStatus.OPEN or lot.manual or not lot.quantity:
            continue
        closes = FillSide.SELL if lot.is_long() else FillSide.BUY
        for purpose, kind, wanted in (
            (OrderPurpose.STOP, OrderType.STOP_MARKET, lot.stop_price),
            (OrderPurpose.TARGET, OrderType.TAKE_PROFIT_MARKET, lot.target_price),
        ):
            if wanted is None:
                continue
            found = [
                order for order in free
                if order.symbol == lot.symbol and order.side is closes and order.type is kind and order.trigger_price is not None
                and abs((order.quantity - order.filled_quantity) - lot.quantity) <= dust
            ]
            if not found:
                bare.append((lot, purpose))
                continue
            kept = min(found, key=lambda order: abs(order.trigger_price - wanted))
            free.remove(kept)
            matched.append((lot, purpose, kept))
    return matched, free, bare


def net_of(signed_quantities: list[Decimal]) -> Decimal:
    """What an account holding one position by market holds of it: the longs less the shorts."""
    return sum(signed_quantities, Decimal(0))


def opening_quantity(value: Decimal, price: Decimal, step: Decimal) -> Decimal:
    """How much of a market `value` buys at `price`, rounded up to the market's
    step: never worth less than asked."""
    return (value / price / step).to_integral_value(rounding=ROUND_CEILING) * step


def reduces(long: bool, quantity: Decimal, net: Decimal, dust: Decimal = Decimal(0)) -> bool:
    """Whether closing a lot — that way, that much — reduces the net holding it is
    part of, never past it, give or take `dust`. A lot the other way from the
    net — a long kept apart while the account is short — closes by adding to
    it, which an order that only reduces would be refused for."""
    return abs(net) > dust and (net > 0) == long and abs(net) + dust >= quantity


def to_step(quantity: Decimal, step: Decimal | None) -> Decimal:
    """A quantity as its market counts it: the nearest multiple of its step — what a
    database or a sum left a hair off is put back on."""
    if step is None or step <= 0:
        return quantity
    return (quantity / step).to_integral_value(rounding=ROUND_HALF_EVEN) * step
