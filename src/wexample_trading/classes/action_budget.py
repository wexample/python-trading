from __future__ import annotations

from decimal import Decimal
from typing import Any

from wexample_helpers.classes.base_class import BaseClass
from wexample_helpers.classes.field import public_field
from wexample_helpers.classes.private_field import private_field
from wexample_helpers.decorator.base_class import base_class
from wexample_remote_market_broker.classes.abstract_allowance_reader import (
    AbstractAllowanceReader,
)
from wexample_remote_market_broker.exception.broker_exception import BrokerException

from wexample_trading.classes.engine_settings import EngineSettings


@base_class
class ActionBudget(BaseClass):
    """What an account may still send to its broker, and when: each order placed,
    moved or taken off, each leverage set, is one action of an allowance some
    brokers count by account — Hyperliquid's ten thousand, then one by dollar
    traded, past which it takes one action every ten seconds. Time gives none
    of it back.

    The allowance is read at the broker every few minutes rather than learnt
    from a refusal. Three states follow:

    - plenty left: every action goes;
    - under its reserve (`tight`): everything still goes, but a resting price is
      moved only once it is far off — moving a stop minute by minute spends
      more actions than its trade earns back, and what is left is for what
      closes;
    - spent, or a refusal saying so (`paced`): one action at a time, `pace`
      apart, in the order whoever asks comes — the engine asks for what closes
      first.

    Times are seconds, given by whoever asks: it holds no clock."""

    settings: EngineSettings = public_field(factory=EngineSettings, description="The engine's pacing.")
    _allowance_at: float = private_field(default=0.0, description="When the allowance is read next.")
    _next_action_at: float = private_field(default=0.0, description="When the next action may be sent.")
    _paced_until: float = private_field(default=0.0, description="Until when the account is paced.")
    _remaining: int | None = private_field(default=None, description="How many actions were left when last read, less those sent since.")

    def calm(self, now: float) -> None:
        """A refusal said the account sent too much: paced from now."""
        self._paced_until = now + self.settings.paced_for
        self._next_action_at = now + self.settings.pace

    def can_act(self, now: float) -> bool:
        """Whether an action may be sent now — asked before what an action costs to
        prepare, nothing taken."""
        return now >= self._next_action_at

    def least_move(self, now: float) -> Decimal:
        """How far a resting price has to be from where it is asked to be moved, a share of it."""
        return self.settings.rest_move_tight if self.tight(now) else self.settings.rest_move

    def may_act(self, now: float) -> bool:
        """Whether an action may be sent now, taken when it may: paced, none again
        before `pace`."""
        if not self.can_act(now):
            return False
        if self.paced(now):
            self._next_action_at = now + self.settings.pace
        if self._remaining is not None:
            self._remaining -= 1
        return True

    def paced(self, now: float) -> bool:
        return now < self._paced_until

    def read(self, now: float, broker: Any) -> None:
        """The account's allowance read at its broker, when it is time to and the
        broker counts one. Not read this time — the network, the broker —, what
        was known stands."""
        if not isinstance(broker, AbstractAllowanceReader) or now < self._allowance_at:
            return
        self._allowance_at = now + self.settings.allowance_every
        try:
            allowance = broker.read_allowance()
        except BrokerException:
            return
        self._remaining = allowance.remaining()
        if self._remaining is not None and self._remaining <= self.settings.allowance_margin:
            self._paced_until = now + self.settings.allowance_every + self.settings.pace
        elif self.paced(now):
            # What it traded since earned it back.
            self._paced_until = 0.0

    def tight(self, now: float) -> bool:
        return self.paced(now) or (self._remaining is not None and self._remaining <= self.settings.allowance_reserve)
