"""The journal's entities are PHP's: generated from what symfony-trading exports of them."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlalchemy import inspect

from wexample_trading import (
    EngineAccount,
    EngineHold,
    Fill,
    Order,
    OrderIntent,
    OrderIntentAction,
    OrderIntentStatus,
    OrderJournalStatus,
    OrderPurpose,
    PaperLedger,
)

EXPORTS = Path(__file__).parent.parent / "src" / "wexample_trading" / "data" / "entity"


@pytest.mark.parametrize(
    ("entity", "export", "table"),
    [
        (OrderIntent, "order_intent", "trading_order_intent"),
        (Order, "order", "trading_order"),
        (Fill, "fill", "trading_fill"),
        (EngineAccount, "engine_account", "trading_engine_account"),
        (PaperLedger, "paper_ledger", "trading_paper_ledger"),
    ],
)
def test_a_generated_entity_has_the_table_and_every_column_of_its_export(entity: type, export: str, table: str) -> None:
    exported = json.loads((EXPORTS / f"{export}.json").read_text(encoding="utf-8"))["orm"]
    columns = {column.name for column in inspect(entity).columns}

    assert entity.__tablename__ == table == exported["table"]
    assert {field["column"] for field in exported["fields"].values()} <= columns
    # An entity without a relation exports an empty list, PHP's empty array.
    for association in (exported["associations"] or {}).values():
        assert {join["name"] for join in association["join_columns"]} <= columns


def test_an_order_names_its_intent_and_a_fill_its_order() -> None:
    assert {key.target_fullname for key in Order.__table__.foreign_keys} == {"trading_order_intent.id"}
    assert {key.target_fullname for key in Fill.__table__.foreign_keys} == {"trading_order.id"}


def test_the_values_written_are_those_php_reads() -> None:
    # symfony-trading's enums, value for value.
    assert [action.value for action in OrderIntentAction] == ["open", "close", "rest"]
    assert [status.value for status in OrderIntentStatus] == ["pending", "done", "refused", "superseded"]
    assert [status.value for status in OrderJournalStatus] == ["sent", "open", "filled", "cancelled", "refused", "lost"]
    assert [purpose.value for purpose in OrderPurpose] == ["entry", "exit", "stop", "target"]
    assert [hold.value for hold in EngineHold] == ["none", "observing", "holding"]
