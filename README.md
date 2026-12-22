# Haulway payouts

> Haulway is a made-up company. This is a demo product: no real shops, riders or money.

Pays the shops and riders of Haulway. Every working day it collects what `haulway-api` says is owed, makes one payout per shop or rider, sends it to a bank provider, follows it until the money has arrived, and compares the result with the bank statement.

Python 3.13, FastAPI, psycopg 3 and Postgres. It has its own database and only talks to `haulway-api` over HTTP.

| Currency | Provider | Second route |
| --- | --- | --- |
| NGN | Kudabridge | Stanline |
| GHS, KES | Stanline | |

## Start it

`haulway-api` has to run on port 5127 first, see the README there. Then:

```sh
docker compose up --build     # http://localhost:5129
```

Or with [uv](https://docs.astral.sh/uv/) and a Postgres 16 that has an empty database `haulway_payouts`:

```sh
cp .env.example .env
uv sync
uv run haulway-payouts serve      # HTTP, runs the migrations first
uv run haulway-payouts worker     # in a second terminal
```

`INLINE_WORKER=true` runs the worker inside `serve`.

The page at `/` shows the last payouts, `/docs` lists all endpoints. They need the header `X-Service-Token` (`dev-service-token` in development).

## Command line

```sh
haulway-payouts build NGN                        # today's batch, without waiting for 6 in the morning
haulway-payouts build NGN --day 2026-11-10
haulway-payouts drain                            # do everything that waits, once
haulway-payouts statement kudabridge NGN 2026-11-10
```

## Stand-in banks

In development both banks run inside this service under `/_dev`. A transfer takes two seconds (`DEV_BANK_DELAY_SECONDS`), then they call our webhooks. The end of the account number decides what happens:

| Account ends in | Result |
| --- | --- |
| `0001` | The account does not exist |
| `0002` | The receiving bank is offline |
| `0003` | Paid, and sent back a little later |
| `0004` | We get a timeout, but the money moves |
| `0005` | The provider is down, nothing moves |
| anything else | Paid |

Set `DEV_TOOLS=false` in production.

## Tests

```sh
uv run pytest                 # needs Postgres. TEST_DATABASE_URL, default postgresql://haulway:haulway@localhost:5432/haulway
uv run ruff check src tests
uv run mypy
```

The tests use a database `haulway_payouts_test`, which they create.

## More

- [docs/how-it-works.md](docs/how-it-works.md): a payout from start to end, and why nobody is paid twice
- [docs/finance.md](docs/finance.md): fees, minimums, holds and statements, for the finance team
