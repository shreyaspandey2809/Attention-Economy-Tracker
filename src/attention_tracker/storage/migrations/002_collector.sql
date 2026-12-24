-- M9a: consent withdrawal and collector heartbeats.

ALTER TABLE users ADD COLUMN consent_withdrawn_at TEXT;  -- NULL while consent is active

-- One row per withdrawal. Events and covered time inside [withdrawn_at, reconsented_at)
-- must never be used, even if a phone uploads them after consenting again.
CREATE TABLE consent_withdrawals (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    withdrawn_at    TEXT NOT NULL,
    reconsented_at  TEXT
);
CREATE INDEX idx_withdrawals_user ON consent_withdrawals(user_id);

CREATE TABLE heartbeats (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id           TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    device_id         TEXT NOT NULL REFERENCES devices(device_id) ON DELETE CASCADE,
    received_at       TEXT NOT NULL,
    usage_access      TEXT NOT NULL CHECK (usage_access IN ('granted', 'not_granted', 'revoked')),
    app_version       TEXT NOT NULL,
    pending_sessions  INTEGER NOT NULL CHECK (pending_sessions >= 0),
    tz_offset_minutes INTEGER NOT NULL,
    -- UTC interval the collector actually read on this run; both NULL when it read nothing.
    covered_from      TEXT,
    covered_until     TEXT,
    CHECK ((covered_from IS NULL) = (covered_until IS NULL))
);
CREATE INDEX idx_heartbeats_user ON heartbeats(user_id, id);
