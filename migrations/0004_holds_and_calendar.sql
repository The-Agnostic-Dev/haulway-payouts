CREATE TABLE payee_holds (
  id         text PRIMARY KEY,
  payee_type text NOT NULL CHECK (payee_type IN ('merchant', 'rider')),
  payee_id   text NOT NULL,
  reason     text NOT NULL,
  created_by text,
  created_at timestamptz NOT NULL DEFAULT now(),
  lifted_at  timestamptz
);
CREATE UNIQUE INDEX payee_holds_open_idx ON payee_holds (payee_type, payee_id) WHERE lifted_at IS NULL;

CREATE TABLE holidays (
  currency text NOT NULL,
  day      date NOT NULL,
  name     text NOT NULL,
  PRIMARY KEY (currency, day)
);

CREATE TABLE task_runs (
  task    text NOT NULL,
  slot    text NOT NULL,
  ran_at  timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (task, slot)
);

CREATE TABLE activity (
  id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  payout_id  text REFERENCES payouts (id),
  actor      text NOT NULL,
  action     text NOT NULL,
  detail     text,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX activity_payout_idx ON activity (payout_id, id);
