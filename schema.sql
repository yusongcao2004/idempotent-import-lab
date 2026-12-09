CREATE TABLE IF NOT EXISTS receipts (
    receipt_id TEXT PRIMARY KEY NOT NULL,
    bin        TEXT NOT NULL,
    part       TEXT NOT NULL,
    units      INTEGER NOT NULL CHECK (typeof(units) = 'integer' AND units > 0)
);
