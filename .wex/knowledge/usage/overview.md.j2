## The pieces

| Piece | What it is |
|---|---|
| `OrderIntent`, `Order`, `Fill` | The journal's three tables, declared by `symfony-trading`, generated here |
| `Lot`, `AbstractLotStore` | What the engine reads of an application's lots, and how it writes them |
| `AccountEngine` | One account's engine |
| `EngineSettings`, `ActionBudget` | Its pacing |
| `EngineAccount`, `EngineAccounts`, `EngineHold` | How each account is held: who acts on it |
| `AccountLock` | What keeps an account to one engine |
| `AccountObserver`, `AccountTakeover` | An account watched, then taken over, from whatever ran it before |
| `PaperLedger`, `OrmPaperLedger` | A simulated account kept in the database |

## Who writes what

Whoever decides — a page, a strategy — inserts a lot, `requested`, and intents about it. Nothing else: it never changes a lot, never touches an order or the broker. An intent is one of three (`OrderIntentAction`):

- `open`: the lot opened at the market;
- `close`: the lot closed at the market;
- `rest`: the prices it is to close at at the broker — `{"stop": "95.5", "target": null}`, both said each time, one left null resting no more.

The engine alone changes a lot once it is asked, ends the intents (`done`, `refused` with why, `superseded`), and writes the orders and the fills.

## Keeping lots

The package knows no lot table: an application keeps its lots as it likes, and gives the engine an `AbstractLotStore` over them. Each of its methods is handed the engine's own session and commits nothing: what the engine writes of a lot is committed with what it writes of the order that made it.

`find()` and `find_working()` read lots as `Lot` — a symbol, a side, a status (`LotStatus`), a size in the account's currency, a quantity once open, the prices asked. The rest is what the engine says happened: `entered`, `failed`, `closing`, `exited`, `close_refused`, `settled`, `levels`, `resting`, `rest_refused`, `fees`, `manual_moved`.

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

One engine by account, and only one. Whoever starts an engine takes the account's lock first, and starts nothing without it:

```python
lock = AccountLock(account="…", engine=session_factory.get_engine())
if not lock.acquire():
    raise SystemExit("Another engine runs this account.")
```

It is a PostgreSQL advisory lock held by a connection of its own: a process that dies gives it back with its connection.

## Who acts on an account

`trading_engine_account` says how each account is held (`EngineHold`), set by the application's operator and read by everything else through `EngineAccounts`:

- `none`, or no row: no engine — whatever ran the account before still does;
- `observing`: an `AccountObserver` reads the account and says what it sees, acting on nothing;
- `holding`: an `AccountEngine` is the one acting there. Whoever decides writes intents for that account, and only for it (`EngineAccounts.is_held()`).

## Taking an account over

An account something else has been running is not started on cold: its lots are open, its prices rest at the broker under names the journal knows nothing of.

**Watching first.** `AccountObserver` is stepped as an engine is, given the account's broker without a key. It writes nothing and asks only readings. `report()` says, since it started: how many times the books and the broker disagreed, the longest they did, how many times for longer than an engine waits before it stops opening (`stops`), and what taking the account over would find.

**Then taking it.** With nothing running the account:

```python
takeover = AccountTakeover(account="…", broker=broker, lots=MyLotStore(), sessions=session_factory.create_session)
takeover.plan()                               # what it would do, nothing written
if not takeover.taken():
    takeover.apply(asked_before=held_since)   # once: the journal knows the account from then on
else:
    takeover.end_stale(held_since)
```

`apply()` writes in the journal the orders resting at the broker for the lots open, each under the name it already has there — an order named by its sender, only reducing, waiting for a trigger, on the lot's market, closing its side, for what it holds, the nearest the price the lot asks —; keeps the account's recent fills as counted already; writes what the broker holds beyond the lots as held by hand; and ends as superseded what was asked before `asked_before` — before the account was the engine's — and never answered. A lot asked then and never opened — asked of whatever ran the account before, no intent of the engine's naming it — is said failed: nothing else would open it, and left as asked it would count as held for ever. It sends nothing: an order resting for no lot is told and left.

The engine started next finds its resting orders and rests none again; a price asked that nothing rested at, it rests.

## Paper accounts

A `PaperBroker` (`wexample-remote-market-broker`) given an `OrmPaperLedger` keeps its account in `trading_paper_ledger`: started again, it holds what it held, each resting order under the name the engine gave it — which is what lets the engine find them.

No broker settles a simulated account: whoever knows that a market splits has it done there (`PaperBroker.settle_market()`), and the engine finds it as it would at the broker.

A simulated account taken over has nothing at any broker to be read: `PaperBroker.seed()` makes one never opened hold what its lots hold, each at its entry price, before the engine's first step — the books and the account then agree, and the prices the lots ask are rested by the engine.

## What a step does

1. **What is asked.** Each intent waiting is looked at against its lot: ended when the lot already says how it ended, taken up otherwise.
2. **What was sent.** Each order whose fate is not known (`sent`), and each one something was said of (`hint()`), is read back at the broker by the name the engine gave it.
3. **What is to be done.** What the lots need of the broker, in the order that matters: what closes, what opens, what is to take off, what is to rest, what is to move.
4. **The account looked over.** Every few seconds what the account holds is read against the books; every minute, every order resting there against the journal. Readings that can wait: none is asked while the broker keeps what the account may still read for those that cannot (`AbstractReadingBudget.can_spare_reading()`).

What it has to do comes before what it checks: a doubt looked over again and again never keeps a lot from being closed. What the look finds — a stop filled at the broker — is acted on at the next step, a second later. A reading the account has no share left for (`BrokerThrottledException`) stops the pass, no more: nothing was asked of the broker, nothing is told, and the pass goes on at the next step.

An order is written in the journal before it is sent, under a name of its own (`clientOrderId`, its id). No other is sent for the same purpose while it is `sent`. An answer lost leaves it so: found at the broker, it is written as the broker holds it; not found, it is `lost` only once what sent it has expired there (`EngineSettings.action_expiry`, then `lost_grace`).

## What it never does

- **Send in a loop.** A step that sent an action is not tried again before a while, twice as long each time, whatever it was. A broker that does not answer is asked less and less often.
- **Give a price up for good.** A stop or a target the broker refuses to rest, or drops once resting, is said on its lot (`rest_refused`) and asked again later — after `rest_retry`, twice as long each time, a day at most: each asking is one action of the account's allowance. The lot's other price rests all the same, and what is said of the refusal is taken back once all the lot asks rests.
- **Correct a position.** A broker holding something else than the books on a market for longer than a fill takes to show (`mismatch_grace`) is told — `position_mismatch` —, and nothing more is opened on that market (`books_in_doubt()`) until its books agree again: an opening asked there is refused, saying why. The other markets go on, and what closes goes on everywhere. What the doubt is looked into for — the market's resting orders, the account's fills — is read when it shows or changes, then less and less often.
- **Take a settlement for a mismatch.** A broker sometimes settles a whole market — a share that splits —: it closes every position there at one price, by no order of ours, and takes every order off. Its fill says so (`settlement`): each lot held there is closed for what it still held, as of that moment (`settled`), a long and a short of one market alike. What was opened there since is left alone, however late the fill is read. Lots that offset one another are in no fill, the account holding nothing there: an application that knows of the settlement closes them with `settle_offsetting()`.
- **Guess.** A fill of an order of the journal is that order's. A fill of no order of ours is the owner's, by hand: `manual_moved` says what the account holds beyond the lots moved by. Nothing is taken as traded by hand while an order's fate is not known.

## Pacing

Each order placed, moved or taken off, each leverage set, is one action of an allowance some brokers count by account (`AbstractAllowanceReader`). It is read every few minutes:

- plenty left: every action goes;
- under `allowance_reserve`: a resting price is moved only once it is `rest_move_tight` off instead of `rest_move`;
- under `allowance_margin`, or after a refusal saying the account sent too much: one action every `pace` seconds, what closes first.

## What it tells

Through `reporter`, under `remote_key`: `broker_silent` (a failure, then its recovery), `position_mismatch` and `allowance_spent` (an anomaly, then its recovery), `order_lost` and `orphan_fill` (an anomaly). Each is told once.
