-- Suppliers (Inventory → Suppliers) and the supplier of each item on a monthly order list; the order prints as a
-- checklist grouped by supplier so staff can tick what arrived.
CREATE TABLE suppliers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'online',
    contact TEXT NOT NULL DEFAULT '',
    link TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1,
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
INSERT INTO suppliers (name, kind, sort_order, created_at) VALUES ('Shopee', 'online', 1, datetime('now'));
INSERT INTO suppliers (name, kind, sort_order, created_at) VALUES ('Lazada', 'online', 2, datetime('now'));
INSERT INTO suppliers (name, kind, sort_order, created_at) VALUES ('Pinduoduo', 'online', 3, datetime('now'));
INSERT INTO suppliers (name, kind, sort_order, created_at) VALUES ('Alphadent', 'distributor', 4, datetime('now'));
ALTER TABLE inventory_order_lines ADD COLUMN supplier TEXT NOT NULL DEFAULT ''
