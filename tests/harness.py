"""What the engine's tests share: an application's lots in a table of their own, a paper
account that fails on demand, a clock moved by hand, and one engine over them — built again
as often as a test restarts the process."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import Boolean, DateTime, Integer, Numeric, String, Text, select
from sqlalchemy.orm import Mapped, mapped_column
from wexample_orm.entity.abstract_entity import AbstractEntity
from wexample_orm.session.abstract_session_factory import AbstractSessionFactory
from wexample_remote import RemoteReporter, RemoteSignal
from wexample_remote_market_broker import (
    BrokerCapabilities,
    BrokerFees,
    FakeBroker,
    FaultyBroker,
    FillSide,
    ListedMarket,
    MarketKind,
    OrderRequest,
    OrderType,
    PaperBroker,
    PositionMode,
    PositionSide,
)

from wexample_trading.classes.abstract_lot_store import AbstractLotStore
from wexample_trading.classes.account_engine import AccountEngine
from wexample_trading.classes.engine_settings import EngineSettings
from wexample_trading.classes.lot import Lot
from wexample_trading.entity.engine_account import EngineAccount
from wexample_trading.entity.fill import Fill
from wexample_trading.entity.order import Order
from wexample_trading.entity.order_intent import OrderIntent
from wexample_trading.entity.paper_ledger import PaperLedger
from wexample_trading.enums.lot_status import LotStatus
from wexample_trading.enums.order_intent_action import OrderIntentAction
from wexample_trading.enums.order_intent_status import OrderIntentStatus

ACCOUNT = "account-1"
WORKING = ("requested", "open", "closing")


def near(value: Any) -> Decimal | None:
    """A quantity or a price as a test compares it: what SQLite's floats leave of it, rounded off."""
    return None if value is None else Decimal(str(value)).quantize(Decimal("1e-9")).normalize()


def _uuid(lot_id: str) -> Any:
    from uuid import UUID

    return UUID(lot_id)


class LotRow(AbstractEntity):
    """An application's lot, as a test keeps it."""
    account: Mapped[str] = mapped_column(String(64))
    date_closed: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    date_opened: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    entry_price: Mapped[Decimal | None] = mapped_column(Numeric(36, 18), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    exit_price: Mapped[Decimal | None] = mapped_column(Numeric(36, 18), nullable=True)
    fees: Mapped[Decimal | None] = mapped_column(Numeric(36, 18), nullable=True)
    leverage: Mapped[int] = mapped_column(Integer, default=1)
    manual: Mapped[bool] = mapped_column(Boolean, default=False)
    notional: Mapped[Decimal] = mapped_column(Numeric(36, 18), default=Decimal(0))
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(36, 18), nullable=True)
    resting_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    resting_stop: Mapped[Decimal | None] = mapped_column(Numeric(36, 18), nullable=True)
    resting_target: Mapped[Decimal | None] = mapped_column(Numeric(36, 18), nullable=True)
    settled: Mapped[bool] = mapped_column(Boolean, default=False)
    side: Mapped[str] = mapped_column(String(8))
    status: Mapped[str] = mapped_column(String(16))
    stop_price: Mapped[Decimal | None] = mapped_column(Numeric(36, 18), nullable=True)
    symbol: Mapped[str] = mapped_column(String(64))
    target_price: Mapped[Decimal | None] = mapped_column(Numeric(36, 18), nullable=True)
    __tablename__ = "test_lot"


class SqlLotStore(AbstractLotStore):
    @staticmethod
    def _lot(row: LotRow) -> Lot:
        return Lot(
            id=row.id.hex,
            symbol=row.symbol,
            side=PositionSide(row.side),
            status=LotStatus(row.status),
            notional=row.notional or Decimal(0),
            leverage=row.leverage,
            manual=bool(row.manual),
            quantity=row.quantity,
            stop_price=row.stop_price,
            target_price=row.target_price,
            resting_error=row.resting_error,
        )

    @staticmethod
    def _row(session: Any, lot_id: str) -> LotRow:
        return session.get(LotRow, _uuid(lot_id))

    def close_refused(self, session: Any, lot_id: str, reason: str) -> None:
        row = self._row(session, lot_id)
        row.status, row.error = "open", reason

    def closing(self, session: Any, lot_id: str) -> None:
        self._row(session, lot_id).status = "closing"

    def entered(self, session: Any, lot_id: str, quantity: Decimal, price: Decimal, at: datetime) -> None:
        row = self._row(session, lot_id)
        row.status, row.quantity, row.entry_price, row.date_opened, row.error = "open", quantity, price, at, None

    def exited(self, session: Any, lot_id: str, quantity_left: Decimal, price: Decimal, at: datetime) -> None:
        row = self._row(session, lot_id)
        row.quantity, row.exit_price = quantity_left, price
        if quantity_left == 0:
            row.status, row.date_closed, row.error = "closed", at, None

    def failed(self, session: Any, lot_id: str, reason: str) -> None:
        row = self._row(session, lot_id)
        row.status, row.error = "failed", reason

    def fees(self, session: Any, lot_id: str, total: Decimal) -> None:
        self._row(session, lot_id).fees = total
    def find(self, session: Any, account: str, lot_id: str) -> Lot | None:
        row = session.scalar(select(LotRow).where(LotRow.account == account, LotRow.id == _uuid(lot_id)))
        return None if row is None else self._lot(row)

    def find_working(self, session: Any, account: str) -> list[Lot]:
        rows = session.scalars(select(LotRow).where(LotRow.account == account, LotRow.status.in_(WORKING)).order_by(LotRow.id))
        return [self._lot(row) for row in rows]

    def levels(self, session: Any, lot_id: str, stop: Decimal | None, target: Decimal | None) -> None:
        row = self._row(session, lot_id)
        row.stop_price, row.target_price = stop, target

    def manual_moved(self, session: Any, account: str, symbol: str, side: PositionSide | None, moved: Decimal, price: Decimal, at: datetime) -> None:
        """What is held by hand on a market, kept as one lot: its quantity moved, turned over, or closed."""
        rows = list(session.scalars(select(LotRow).where(LotRow.account == account, LotRow.symbol == symbol, LotRow.manual.is_(True), LotRow.status == "open")))
        net = sum(((row.quantity if row.side == "long" else -row.quantity) for row in rows), Decimal(0)) + moved
        for row in rows:
            row.status, row.date_closed = "closed", at
        session.flush()
        if abs(net) > Decimal("1e-9"):
            session.add(LotRow(account=account, symbol=symbol, side="long" if net > 0 else "short", status="open", manual=True, quantity=abs(net), entry_price=price, date_opened=at))

    def rest_refused(self, session: Any, lot_id: str, reason: str | None) -> None:
        self._row(session, lot_id).resting_error = reason

    def resting(self, session: Any, lot_id: str, stop: Decimal | None, target: Decimal | None) -> None:
        row = self._row(session, lot_id)
        row.resting_stop, row.resting_target = stop, target

    def settled(self, session: Any, lot_id: str, price: Decimal, at: datetime) -> None:
        row = self._row(session, lot_id)
        row.status, row.exit_price, row.date_closed, row.settled, row.error, row.resting_error = "closed", price, at, True, None, None


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def pass_seconds(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


class Harness:
    """One account, as a test drives it: `ask_*` is what a decider writes, `step` and `run`
    what the engine's process does, `restart` a process started again with nothing kept."""

    def __init__(self, directory: Path, settings: EngineSettings | None = None, position_mode: PositionMode = PositionMode.NET, **paper: Any) -> None:
        self.clock = Clock()
        self.settings = settings or EngineSettings()
        self.position_mode = position_mode
        self.factory = AbstractSessionFactory(dsn=f"sqlite:///{directory / 'app.db'}")
        AbstractEntity.metadata.create_all(
            self.factory.get_engine(),
            tables=[OrderIntent.__table__, Order.__table__, Fill.__table__, EngineAccount.__table__, PaperLedger.__table__, LotRow.__table__],
        )
        self.source = FakeBroker(
            name="hyperliquid",
            prices={"BTC": Decimal("100"), "ETH": Decimal("10"), "xyz:GOLD": Decimal("50")},
            fees=BrokerFees(currency_code="USD", maker_rate="0", taker_rate="0.001"),
            capabilities=BrokerCapabilities(can_short=True, max_leverage=20),
            markets=[
                ListedMarket(symbol="BTC", base_asset="BTC", quote_asset="USD", kind=MarketKind.PERPETUAL, min_notional="10", quantity_step="0.001", max_leverage="20"),
                ListedMarket(symbol="ETH", base_asset="ETH", quote_asset="USD", kind=MarketKind.PERPETUAL, min_notional="10", quantity_step="0.01", max_leverage="20"),
                ListedMarket(symbol="xyz:GOLD", base_asset="GOLD", quote_asset="USD", kind=MarketKind.PERPETUAL, min_notional="10", quantity_step="0.01", max_leverage="10"),
            ],
        )
        self.paper = PaperBroker(source=self.source, clock=self.clock, position_mode=position_mode, **paper)
        self.broker = FaultyBroker(broker=self.paper)
        self.signals: list[RemoteSignal] = []
        self.reporter = RemoteReporter(listeners=[lambda told: self.signals.append(told) if isinstance(told, RemoteSignal) else None])
        self.engine = self._engine()

    def ask_close(self, lot_id: str) -> None:
        self._ask(lot_id, OrderIntentAction.CLOSE, {})

    # What a decider writes
    def ask_open(self, symbol: str = "BTC", side: str = "long", notional: str = "50", leverage: int = 1) -> str:
        with self.factory.create_session() as session:
            row = LotRow(account=ACCOUNT, symbol=symbol, side=side, status="requested", notional=Decimal(notional), leverage=leverage)
            session.add(row)
            session.flush()
            lot_id = row.id.hex
            session.add(self._intent(lot_id, OrderIntentAction.OPEN, {}))
            session.commit()
        return lot_id

    def ask_rest(self, lot_id: str, stop: str | None = None, target: str | None = None) -> None:
        self._ask(lot_id, OrderIntentAction.REST, {"stop": stop, "target": target})

    def by_hand(self, symbol: str, side: FillSide, quantity: str, **options: Any) -> None:
        """The account's owner trading at the broker, outside the engine: an order under no name of ours."""
        self.paper.place_order(OrderRequest(symbol=symbol, side=side, quantity=quantity, kind=MarketKind.PERPETUAL, **options))

    def codes(self, kind: str | None = None) -> list[str]:
        return [signal.code for signal in self.signals if kind is None or signal.kind.value == kind]

    def fills(self) -> list[Fill]:
        with self.factory.create_session() as session:
            return list(session.scalars(select(Fill).order_by(Fill.dateExecuted, Fill.id)))

    def held(self) -> dict[str, Decimal]:
        """What the account holds at its broker, by market — or by side of it —, above zero long."""
        held: dict[str, Decimal] = {}
        for position in self.paper.read_positions():
            key = position.symbol if self.position_mode is PositionMode.NET else f"{position.symbol}|{position.side.value}"
            held[key] = near(position.signed_quantity())
        return held

    def intents(self, lot_id: str) -> list[OrderIntent]:
        with self.factory.create_session() as session:
            return list(session.scalars(select(OrderIntent).where(OrderIntent.subject == lot_id).order_by(OrderIntent.id)))

    def left(self, remaining: int) -> None:
        """The account as if it had only that many actions left of its allowance."""
        state = self.paper.ledger.load(self.paper.account)
        state.actions = self.paper.allowance + int(state.volume) - remaining
        self.paper.ledger.save(self.paper.account, state)

    def left_by_another(self, symbol: str, side: str, quantity: str, stop: str | None = None, target: str | None = None, rested: bool = True) -> str:
        """A lot as whatever ran the account before left it: open in the application's table, held at the
        broker, its prices resting there under names the journal knows nothing of — or, `rested` false,
        asked and resting nowhere."""
        buys = side == "long"
        self.paper.place_order(OrderRequest(symbol=symbol, side=FillSide.BUY if buys else FillSide.SELL, quantity=quantity, kind=MarketKind.PERPETUAL, client_order_id=self._name()))
        price = self.source.prices[symbol]
        with self.factory.create_session() as session:
            row = LotRow(
                account=ACCOUNT, symbol=symbol, side=side, status="open", notional=Decimal(quantity) * price, quantity=Decimal(quantity), entry_price=price,
                stop_price=None if stop is None else Decimal(stop), target_price=None if target is None else Decimal(target),
                resting_stop=Decimal(stop) if stop is not None and rested else None, resting_target=Decimal(target) if target is not None and rested else None,
                date_opened=self.clock.now.replace(tzinfo=None),
            )
            session.add(row)
            session.commit()
            lot_id = row.id.hex
        if rested:
            for kind, level in ((OrderType.STOP_MARKET, stop), (OrderType.TAKE_PROFIT_MARKET, target)):
                if level is not None:
                    self.rested_by_another(symbol, FillSide.SELL if buys else FillSide.BUY, quantity, kind, level)
        return lot_id

    # What a test reads
    def lot(self, lot_id: str) -> LotRow:
        with self.factory.create_session() as session:
            return session.get(LotRow, _uuid(lot_id))

    def lots(self, **where: Any) -> list[LotRow]:
        with self.factory.create_session() as session:
            return list(session.scalars(select(LotRow).filter_by(**where).order_by(LotRow.id)))

    def opened(self, symbol: str = "BTC", side: str = "long", notional: str = "50", stop: str | None = None, target: str | None = None) -> str:
        """A lot asked and opened, its prices resting if any are given."""
        lot_id = self.ask_open(symbol, side, notional)
        self.step()
        if stop is not None or target is not None:
            self.ask_rest(lot_id, stop, target)
            self.step(1)
        return lot_id

    def orders(self, lot_id: str | None = None, **where: Any) -> list[Order]:
        with self.factory.create_session() as session:
            query = select(Order).filter_by(**where).order_by(Order.id)
            return list(session.scalars(query if lot_id is None else query.where(Order.subject == lot_id)))

    def restart(self) -> None:
        """The process started again: nothing kept but the database and what is at the broker."""
        self.engine = self._engine()

    def rested_by_another(self, symbol: str, side: FillSide, quantity: str, kind: OrderType, level: str) -> str:
        """An order resting at the broker under a name the journal knows nothing of."""
        name = self._name()
        self.paper.place_order(OrderRequest(
            symbol=symbol, side=side, quantity=quantity, type=kind, trigger_price=level, reduce_only=True, kind=MarketKind.PERPETUAL, client_order_id=name,
        ))
        return name

    def resting(self) -> list[tuple[str, Decimal, Decimal]]:
        """What rests at the broker: each order's type, quantity and trigger."""
        return sorted((order.type.value, near(order.quantity), near(order.trigger_price)) for order in self.paper.read_open_orders())

    def run(self, seconds: float, every: float = 1.0) -> None:
        """The engine's process for a while: a step every `every` seconds."""
        for _ in range(int(seconds / every)):
            self.step(every)

    def sent(self, method: str) -> int:
        """How many times the engine called that method of its broker."""
        return self.broker.calls.count(method)

    def step(self, seconds: float = 0) -> None:
        self.clock.pass_seconds(seconds)
        self.engine.step()

    def _ask(self, lot_id: str, action: OrderIntentAction, parameters: dict[str, Any]) -> None:
        with self.factory.create_session() as session:
            session.add(self._intent(lot_id, action, parameters))
            session.commit()

    def _engine(self) -> AccountEngine:
        return AccountEngine(
            account=ACCOUNT,
            broker=self.broker,
            lots=SqlLotStore(),
            sessions=self.factory.create_session,
            clock=self.clock,
            reporter=self.reporter,
            position_mode=self.position_mode,
            settings=self.settings,
        )

    def _intent(self, lot_id: str, action: OrderIntentAction, parameters: dict[str, Any]) -> OrderIntent:
        return OrderIntent(
            account=ACCOUNT, subject=lot_id, action=action.value, parameters=parameters, source="test",
            status=OrderIntentStatus.PENDING.value, dateCreated=self.clock.now.replace(tzinfo=None),
        )

    def _name(self) -> str:
        self._names = getattr(self, "_names", 0) + 1
        return f"{self._names:032x}"
