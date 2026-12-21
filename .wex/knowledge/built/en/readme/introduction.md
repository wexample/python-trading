The engine of an account at a broker: the one process that acts there, and the journal of what it sent. The Python side of `symfony-trading`'s order journal.

An application decides — it writes intents about its lots — and never acts. The engine of each account reads what is asked, sends what it takes through the broker contract of `wexample-remote-market-broker`, and writes what came of it: an order sent once and only once, whatever became of the answer, and whenever the process is started again.
