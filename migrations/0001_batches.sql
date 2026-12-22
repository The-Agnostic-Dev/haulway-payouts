CREATE TABLE batches (
  id            text PRIMARY KEY,
  business_date date NOT NULL,
  currency      text NOT NULL CHECK (currency IN ('NGN', 'GHS', 'KES')),
  status        text NOT NULL DEFAULT 'building' CHECK (status IN ('building', 'ready', 'sending', 'done')),
  created_at    timestamptz NOT NULL DEFAULT now(),
  finished_at   timestamptz,
  UNIQUE (business_date, currency)
);

CREATE TABLE payouts (
  id             text PRIMARY KEY,
  batch_id       text NOT NULL REFERENCES batches (id),
  payee_type     text NOT NULL CHECK (payee_type IN ('merchant', 'rider')),
  payee_id       text NOT NULL,
  payee_name     text NOT NULL,
  currency       text NOT NULL,
  gross_minor    bigint NOT NULL,
  fee_minor      bigint NOT NULL DEFAULT 0 CHECK (fee_minor >= 0),
  net_minor      bigint NOT NULL,
  status         text NOT NULL DEFAULT 'pending'
                 CHECK (status IN ('pending', 'processing', 'sent', 'paid', 'failed', 'reversed', 'held')),
  bank_code      text,
  bank_name      text,
  account_number text,
  account_name   text,
  provider       text,
  provider_ref   text,
  failure_code   text,
  failure_reason text,
  hold_reason    text,
  attempts       integer NOT NULL DEFAULT 0,
  next_check_at  timestamptz,
  business_date  date NOT NULL,
  event_sequence integer NOT NULL DEFAULT 0,
  created_at     timestamptz NOT NULL DEFAULT now(),
  updated_at     timestamptz NOT NULL DEFAULT now(),
  sent_at        timestamptz,
  paid_at        timestamptz,
  CHECK (gross_minor = fee_minor + net_minor)
);
CREATE UNIQUE INDEX payouts_batch_payee_idx ON payouts (batch_id, payee_type, payee_id);
CREATE INDEX payouts_status_idx ON payouts (status, next_check_at);
CREATE INDEX payouts_payee_idx ON payouts (payee_type, payee_id, created_at DESC);

CREATE TABLE payout_lines (
  line_id      text NOT NULL,
  payout_id    text NOT NULL REFERENCES payouts (id) ON DELETE CASCADE,
  order_id     text,
  kind         text NOT NULL,
  amount_minor bigint NOT NULL,
  PRIMARY KEY (payout_id, line_id)
);
