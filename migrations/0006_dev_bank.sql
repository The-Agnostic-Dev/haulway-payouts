-- Money moved by the two stand-in banks. Empty in production.
CREATE TABLE dev_transfers (
  bank        text NOT NULL,
  reference   text NOT NULL,
  bank_ref    text NOT NULL UNIQUE,
  currency    text NOT NULL,
  amount_minor bigint NOT NULL,
  account_number text NOT NULL,
  account_name text NOT NULL,
  narration   text NOT NULL,
  outcome     text NOT NULL,
  reason      text,
  settles_at  timestamptz NOT NULL,
  called_at   timestamptz,
  returned_at timestamptz,
  created_at  timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (bank, reference)
);
