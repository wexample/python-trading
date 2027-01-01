## Architecture

### The entities are PHP's

src/wexample_trading/entity/order.py and those beside it are generated, not written: `wexample-orm`'s `EntityGenerator` reads src/wexample_trading/data/entity — what `symfony-trading` ships of `OrderIntent`, `Order`, `Fill`, `EngineAccount` and `PaperLedger`, exported with their tables and columns — and writes src/wexample_trading/entity/generated, rewritten at each run. Their attributes keep the PHP property names (`clientOrderId`).

When one of them changes, `symfony-trading` exports it again (its `EntityExportTest` fails until it does); the json is copied here and the generator run again:

```bash
cp ../../../PHP/packages/wexample/symfony-trading/assets/data/entity/{order_intent,order,fill,engine_account,paper_ledger}.json src/wexample_trading/data/entity/
python -c "from pathlib import Path; from wexample_orm.generator.entity_generator import EntityGenerator; EntityGenerator(package_dir=Path('src/wexample_trading'), package_name='wexample_trading').generate()"
```

The enums under src/wexample_trading/enums are `symfony-trading`'s, value for value; tests/test_entities.py says so.

### The engine keeps nothing

src/wexample_trading/classes/account_engine.py holds no progress of its own. At each step it reads what is asked (intents, lots), what was sent (the journal) and what is held (the broker), and does what brings them together. What it does keep in memory only spares the broker: when it last read what, what it already told, how long to wait before a step is tried again. A process started again reads the same three things and goes on.

Two rules make an order sent once:

- `_send()` writes the order, commits, then calls the broker, then writes the answer. Between the commit and the answer the order is `sent`, and `_act()` plans nothing for a purpose that has a live order.
- `_apply()` writes what the broker says of an order and what it does to its lot in one transaction, and counts only what was filled since the last time.

Every call to the broker goes through `_reach()`: a refusal is an answer and goes on to whoever asked; no answer raises `BrokerSilentException`, which ends the step where it is — everything before it is committed — and pauses the engine.

### One reading of the books

src/wexample_trading/helper/lots.py holds what the engine, the observer and the takeover all read the same way: where a holding is summed (`book_of`), what the books and the broker say (`books_of`, `held_of`), where they differ (`differing_books`), and which resting order is which lot's (`match_resting`).

Fills are kept first (`_keep_fills()`), then counted (`_book_fills()`), each step committed: one kept and not counted — the engine stopped between the two, an order's fate not known — is counted at the next reading. Before a settlement is counted, its market's orders are read back: a stop filled just before closed its own lot, at its own price.

A lot is read before its order's answer is written (`_apply()`): a store may say what a lot still holds from the journal — what it was filled for, less what its closing orders were — rather than keep a column for it, and must not see this answer counted twice.

### Tests

tests/harness.py is one account as a test drives it: an application's lots in a table of its own, the journal in SQLite, a `PaperBroker` wrapped in a `FaultyBroker`, a clock moved by hand. `restart()` builds the engine again over the same database and the same broker.

Each incident of the first engine is a scenario: a closing whose answer was lost (tests/test_engine_recovery.py), a restart with prices resting, an order asked off that the broker no longer held (tests/test_engine_resting.py), an allowance spent (tests/test_engine_budget.py), an order filled in pieces (tests/test_engine_pieces.py), a long and a short side by side and a trade by hand (tests/test_engine_books.py), a market its broker settled (tests/test_engine_settlement.py). `left_by_another()` leaves a lot as whatever ran the account before left it — open, held, its prices resting under names the journal knows nothing of —, which tests/test_account_takeover.py and tests/test_account_observer.py start from.

SQLite keeps a decimal as a float: quantities come back a hair off. The engine counts under `EngineSettings.dust` as nothing and puts a quantity back on its market's step before sending it, which is what a real database needs too; the tests compare through `near()`.
