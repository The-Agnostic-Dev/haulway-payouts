CREATE TABLE statements (
  id            text PRIMARY KEY,
  provider      text NOT NULL,
  currency      text NOT NULL,
  day           date NOT NULL,
  opening_minor bigint NOT NULL,
  closing_minor bigint NOT NULL,
  imported_at   timestamptz NOT NULL DEFAULT now(),
  UNIQUE (provider, currency, day)
);

CREATE TABLE statement_rows (
  id           text PRIMARY KEY,
  statement_id text NOT NULL REFERENCES statements (id) ON DELETE CASCADE,
  position     integer NOT NULL,
  reference    text,
  narration    text NOT NULL,
  -- Negative is money that left our account.
  amount_minor bigint NOT NULL,
  status       text NOT NULL DEFAULT 'unmatched'
               CHECK (status IN ('unmatched', 'matched', 'amount_differs', 'bank_charge', 'returned', 'ignored')),
  payout_id    text REFERENCES payouts (id),
  note         text,
  UNIQUE (statement_id, position)
);
CREATE INDEX statement_rows_open_idx ON statement_rows (status) WHERE status IN ('unmatched', 'amount_differs');
