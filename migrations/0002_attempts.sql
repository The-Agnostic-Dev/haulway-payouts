-- One row per time we asked a bank provider to move money.
CREATE TABLE attempts (
  id           text PRIMARY KEY,
  payout_id    text NOT NULL REFERENCES payouts (id),
  number       integer NOT NULL,
  provider     text NOT NULL,
  reference    text NOT NULL UNIQUE,
  provider_ref text,
  status       text NOT NULL DEFAULT 'started' CHECK (status IN ('started', 'accepted', 'paid', 'failed', 'reversed')),
  error_code   text,
  error        text,
  created_at   timestamptz NOT NULL DEFAULT now(),
  updated_at   timestamptz NOT NULL DEFAULT now(),
  UNIQUE (payout_id, number)
);
CREATE INDEX attempts_provider_ref_idx ON attempts (provider, provider_ref);

CREATE TABLE provider_webhooks (
  provider    text NOT NULL,
  event_id    text NOT NULL,
  body        jsonb NOT NULL,
  received_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (provider, event_id)
);
