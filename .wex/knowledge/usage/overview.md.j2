## The pieces

| Piece | What it is |
|---|---|
| `OrderIntent`, `Order`, `Fill` | The journal's three tables, declared by `symfony-trading`, generated here |
| `Lot`, `AbstractLotStore` | What the engine reads of an application's lots, and how it writes them |
| `AccountEngine` | One account's engine |
| `EngineSettings`, `ActionBudget` | Its pacing |

## Who writes what

Whoever decides — a page, a strategy — inserts a lot, `requested`, and intents about it. Nothing else: it never changes a lot, never touches an order or the broker. An intent is one of three (`OrderIntentAction`):

- `open`: the lot opened at the market;
- `close`: the lot closed at the market;
- `rest`: the prices it is to close at at the broker — `{"stop": "95.5", "target": null}`, both said each time, one left null resting no more.

The engine alone changes a lot once it is asked, ends the intents (`done`, `refused` with why, `superseded`), and writes the orders and the fills.

## Keeping lots

The package knows no lot table: an application keeps its lots as it likes, and gives the engine an `AbstractLotStore` over them. Each of its methods is handed the engine's own session and commits nothing: what the engine writes of a lot is committed with what it writes of the order that made it.

`find()` and `find_working()` read lots as `Lot` — a symbol, a side, a status (`LotStatus`), a size in the account's currency, a quantity once open, the prices asked. The rest is what the engine says happened: `entered`, `failed`, `closing`, `exited`, `close_refused`, `levels`, `resting`, `rest_refused`, `fees`, `manual_moved`.

A `Lot` with `manual` set is what the account holds beyond the application's lots, by its owner's hand at the broker: counted in what the account holds, closed as any other, never opened nor rested by the engine.

## Running an engine

```python
engine = AccountEngine(
    account="…",                     # the application's name for it: what intents and orders carry
    broker=broker,                   # wexample-remote-market-broker: an order gateway and its readings
    lots=MyLotStore(),
    sessions=session_factory.create_session,
    reporter=reporter,               # wexample-remote's RemoteReporter; optional
)

while True:
    engine.step()                    # one look at everything, one thread
    wait_for_a_tick_or_a_message()
```

`step()` is safe to call as often as wanted: with nothing to do it reads the database and sends nothing. `hint(client_order_id)` says something happened to an order at the broker — its stream said so —: the order is read back at the next step. A hint carries nothing but where to look.

One engine by account, and only one: nothing here keeps two processes from running the same account. Whoever starts engines takes a lock first.

## What a step does

1. **What is asked.** Each intent waiting is looked at against its lot: ended when the lot already says how it ended, taken up otherwise.
2. **What was sent.** Each order whose fate is not known (`sent`) is read back at the broker by the name the engine gave it. Every few seconds what the account holds is read against the books; every minute, every order resting there against the journal.
3. **What is to be done.** What the lots need of the broker, in the order that matters: what closes, what opens, what is to take off, what is to rest, what is to move.

An order is written in the journal before it is sent, under a name of its own (`clientOrderId`, its id). No other is sent for the same purpose while it is `sent`. An answer lost leaves it so: found at the broker, it is written as the broker holds it; not found, it is `lost` only once what sent it has expired there (`EngineSettings.action_expiry`, then `lost_grace`).

## What it never does

- **Send in a loop.** A step that sent an action is not tried again before a while, twice as long each time, whatever it was. A broker that does not answer is asked less and less often.
- **Correct a position.** A broker holding something else than the books for longer than a fill takes to show (`mismatch_grace`) is told — `position_mismatch` —, and the account opens nothing more until they agree again. It still closes.
- **Guess.** A fill of an order of the journal is that order's. A fill of no order of ours is the owner's, by hand: `manual_moved` says what the account holds beyond the lots moved by. Nothing is taken as traded by hand while an order's fate is not known.

## Pacing

Each order placed, moved or taken off, each leverage set, is one action of an allowance some brokers count by account (`AbstractAllowanceReader`). It is read every few minutes:

- plenty left: every action goes;
- under `allowance_reserve`: a resting price is moved only once it is `rest_move_tight` off instead of `rest_move`;
- under `allowance_margin`, or after a refusal saying the account sent too much: one action every `pace` seconds, what closes first.

## What it tells

Through `reporter`, under `remote_key`: `broker_silent` (a failure, then its recovery), `position_mismatch` and `allowance_spent` (an anomaly, then its recovery), `order_lost` and `orphan_fill` (an anomaly). Each is told once.
