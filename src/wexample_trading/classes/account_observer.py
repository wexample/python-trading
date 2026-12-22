from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from wexample_helpers.classes.base_class import BaseClass
from wexample_helpers.classes.field import public_field
from wexample_helpers.classes.private_field import private_field
from wexample_helpers.decorator.base_class import base_class
from wexample_remote_market_broker.enums.position_mode import PositionMode
from wexample_remote_market_broker.exception.broker_exception import BrokerException

from wexample_trading.classes.abstract_lot_store import AbstractLotStore
from wexample_trading.classes.account_takeover import AccountTakeover
from wexample_trading.classes.engine_settings import EngineSettings
from wexample_trading.helper.lots import books_of, differing_books, held_of


@base_class
class AccountObserver(BaseClass):
    """An account watched while something else still runs it: what an engine would
    read of it, read; what it would find, said — and nothing done. It writes no
    lot, no order, no fill, and asks nothing of the broker but readings: given
    an account without a key, it could not.

    What it answers before an engine takes the account over:

    - do the books and the broker agree — and when they do not, for how long?
      An engine stops opening past `mismatch_grace`: an account whose books
      lag longer than that under what runs it now would be stopped for it;
    - would taking the account over find its resting orders (`AccountTakeover`)?
    - does reading it hold, for hours, within what the broker allows?

    `step()` is called as an engine's is; `report()` says what was seen since
    it started."""

    account: str = public_field(description="The account watched, as the application names it.")
    broker: Any = public_field(description="The account at its broker: read, never acted on.")
    clock: Callable[[], datetime] = public_field(factory=lambda: (lambda: datetime.now(UTC)), description="What time it is.")
    logger: logging.Logger = public_field(factory=lambda: logging.getLogger("wexample_trading"), description="Where it says what it sees.")
    lots: AbstractLotStore = public_field(description="Where the application keeps its lots.")
    position_mode: PositionMode = public_field(default=PositionMode.NET, description="How the account holds positions at its broker.")
    sessions: Callable[[], Any] = public_field(description="What opens a session on the database the lots are in.")
    settings: EngineSettings = public_field(factory=EngineSettings, description="An engine's pacing: what it is watched by.")
    _differing: dict[str, float] = private_field(factory=dict, description="The books the broker holds otherwise now, and since when.")
    _longest: float = private_field(default=0.0, description="The longest the books and the broker disagreed, in seconds.")
    _mismatches: int = private_field(default=0, description="How many times they disagreed.")
    _plan: dict[str, int] = private_field(factory=dict, description="What the last rehearsal counted.")
    _planned_at: float | None = private_field(default=None, description="When taking the account over was last rehearsed.")
    _silences: int = private_field(default=0, description="How many times the broker gave no answer.")
    _silent_pause: float = private_field(default=0.0, description="How long it last waited for a silent broker.")
    _silent_until: float = private_field(default=0.0, description="Until when nothing is asked of a silent broker.")
    _stops: int = private_field(default=0, description="How many times they disagreed for longer than an engine waits.")
    _told: set[str] = private_field(factory=set, description="The books already said to disagree for too long.")
    _watched_at: float | None = private_field(default=None, description="When the account was last read against the books.")
    _watches: int = private_field(default=0, description="How many times it was.")

    def report(self) -> dict[str, Any]:
        """What was seen since it started."""
        return {
            "watches": self._watches,
            "mismatches": self._mismatches,
            "stops": self._stops,
            "longest_mismatch": round(self._longest, 1),
            "differing_now": sorted(self._differing),
            "silences": self._silences,
            **self._plan,
        }

    def step(self) -> None:
        stamp = self.clock().timestamp()
        if stamp < self._silent_until:
            return
        try:
            if self._watched_at is None or stamp - self._watched_at >= self.settings.watch_every:
                self._watch(stamp)
            if self._planned_at is None or stamp - self._planned_at >= self.settings.audit_every:
                self._rehearse(stamp)
        except BrokerException as silence:
            self._silences += 1
            self._silent_pause = min(60.0, self._silent_pause * 2) if self._silent_pause else self.settings.unreachable_pause
            self._silent_until = stamp + self._silent_pause
            self.logger.warning("%s: the broker gave no answer (%s); asked again in %g s", self.account, silence, self._silent_pause)
            return
        self._silent_pause = 0.0

    def _rehearse(self, stamp: float) -> None:
        """Taking the account over, rehearsed: read, counted, nothing written."""
        self._planned_at = stamp
        plan = AccountTakeover(
            account=self.account, broker=self.broker, lots=self.lots, sessions=self.sessions, clock=self.clock,
            position_mode=self.position_mode, settings=self.settings, logger=self.logger,
        ).plan()
        counted = {"resting_matched": len(plan["matched"]), "resting_strays": len(plan["strays"]), "prices_bare": len(plan["bare"]), "books_beyond": len(plan["beyond"])}
        if counted != self._plan:
            self._plan = counted
            self.logger.info("%s: taking it over would find %s", self.account, counted)

    def _watch(self, stamp: float) -> None:
        """What the broker holds against the books. The books are read first: a lot
        opened between the two readings would look missing from a broker read
        before its fill."""
        self._watched_at = stamp
        with self.sessions() as session:
            books = books_of(self.lots.find_working(session, self.account), self.position_mode)
        differing = differing_books(held_of(self.broker.read_positions(), self.position_mode), books, self.settings.dust)
        self._watches += 1
        for book in [book for book in self._differing if book not in differing]:
            lasted = stamp - self._differing.pop(book)
            self._longest = max(self._longest, lasted)
            self._told.discard(book)
            self.logger.info("%s: %s agrees again after %.0f s", self.account, book, lasted)
        for book, (held, said) in differing.items():
            if book not in self._differing:
                self._differing[book] = stamp
                self._mismatches += 1
            lasted = stamp - self._differing[book]
            self._longest = max(self._longest, lasted)
            if lasted >= self.settings.mismatch_grace and book not in self._told:
                self._told.add(book)
                self._stops += 1
                self.logger.warning(
                    "%s: %s held %s at the broker, %s in the books, for %.0f s: an engine would open nothing more",
                    self.account, book, held, said, lasted,
                )
