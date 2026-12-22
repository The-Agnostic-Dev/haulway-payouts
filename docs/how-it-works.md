# How it works

## A payout from start to end

1. At 06:00 in each city, on working days, `batches/builder.py` asks the API for all open settlement lines up to yesterday. On Monday that includes the weekend.
2. Lines are grouped per shop or rider. Small amounts and negative balances wait for another day.
3. Each payout is saved here, and then its lines are claimed at the API. A claimed line can be in no other payout.
4. When all payouts have been claimed, the batch is `ready` and the worker starts to send.
5. The provider answers "accepted". The final result comes with a webhook. If it does not come, `payouts/checker.py` asks after one minute, and then less and less often for two days.
6. Every change of status is an event for the API, which moves the money in its ledger and tells the shop.

```
held <-> pending -> processing -> sent -> paid -> reversed
              ^          |          |
              +----------+----------+-> failed -> pending (sent again by finance)
```

## Why nobody is paid twice

- There is one batch per day and currency, and one payout per payee in it.
- An attempt is saved with its own reference before we call the bank. If the answer gets lost, the payout stays in `processing` and we look the reference up.
- A new attempt gets a new reference. It is only made when the provider said the last one failed, or does not know it at all.
- Webhooks are saved by event id, together with what they changed.

## Events

`payouts/transition.py` is the only place that changes a status. It writes a row in `outbox` in the same transaction. The worker sends them in order per payout, and `sequence` lets the API ignore old ones.

When the API is down, events wait and are tried again with growing pauses. Nothing is lost, but shops see the result later.
