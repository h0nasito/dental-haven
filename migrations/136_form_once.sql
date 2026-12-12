-- Double-click protection: each form on a page carries a one-time code; the same code sent twice is ignored.
CREATE TABLE form_submits (
    token TEXT PRIMARY KEY,
    user_id INTEGER,
    created_at TEXT NOT NULL
)
