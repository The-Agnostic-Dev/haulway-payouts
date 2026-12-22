-- Events for haulway-api. Written with the change, sent by the worker.
CREATE TABLE outbox (
  id         text PRIMARY KEY,
  payout_id  text NOT NULL REFERENCES payouts (id),
  sequence   integer NOT NULL,
  body       jsonb NOT NULL,
  attempts   integer NOT NULL DEFAULT 0,
  run_at     timestamptz NOT NULL DEFAULT now(),
  sent_at    timestamptz,
  last_error text,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (payout_id, sequence)
);
CREATE INDEX outbox_waiting_idx ON outbox (run_at) WHERE sent_at IS NULL;
