-- Budget allocation (super admin): monthly budget lines by place (all, a branch or the laboratory), department and
-- expense category, compared with posted expenses. Expenses can name a department; empty = taken from the category.
CREATE TABLE budget_lines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    month TEXT NOT NULL,
    place TEXT NOT NULL DEFAULT 'all',
    department TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT '',
    amount_cents INTEGER NOT NULL CHECK (amount_cents >= 0),
    note TEXT NOT NULL DEFAULT '',
    created_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT
);
CREATE INDEX idx_budget_lines_month ON budget_lines(month);
ALTER TABLE expenses ADD COLUMN department TEXT NOT NULL DEFAULT '';
ALTER TABLE lab_expenses ADD COLUMN department TEXT NOT NULL DEFAULT ''
