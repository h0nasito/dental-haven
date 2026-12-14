-- Daily collections audit: someone with collections.audit marks a branch's day as checked and cleared.
-- One row per branch and day; the total and count at clearing are kept so later changes show up.
CREATE TABLE collection_audits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    branch_id INTEGER NOT NULL REFERENCES branches(id),
    day TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('cleared', 'reopened')),
    total_cents INTEGER NOT NULL DEFAULT 0,
    n INTEGER NOT NULL DEFAULT 0,
    note TEXT,
    cleared_by INTEGER REFERENCES users(id),
    cleared_at TEXT,
    reopened_by INTEGER REFERENCES users(id),
    reopened_at TEXT,
    reopen_reason TEXT,
    UNIQUE (branch_id, day)
)
