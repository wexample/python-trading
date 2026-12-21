from __future__ import annotations

from decimal import ROUND_CEILING, ROUND_HALF_EVEN, Decimal


def net_of(signed_quantities: list[Decimal]) -> Decimal:
    """What an account holding one position by market holds of it: the longs less the shorts."""
    return sum(signed_quantities, Decimal(0))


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


def opening_quantity(value: Decimal, price: Decimal, step: Decimal) -> Decimal:
    """How much of a market `value` buys at `price`, rounded up to the market's
    step: never worth less than asked."""
    return (value / price / step).to_integral_value(rounding=ROUND_CEILING) * step


def average_price(pieces: list[tuple[Decimal, Decimal]]) -> Decimal | None:
    """The average price of quantities each traded at its own price; none traded, none."""
    traded = sum((quantity for quantity, _ in pieces), Decimal(0))
    if traded == 0:
        return None
    return sum((quantity * price for quantity, price in pieces), Decimal(0)) / traded
