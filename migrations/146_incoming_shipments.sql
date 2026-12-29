-- Incoming shipments: when a supply order is placed, each supplier's items become one shipment (courier, tracking no.,
-- expected date). Staff tick items as they arrive (with a photo); received quantities go into stock.
CREATE TABLE shipments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL REFERENCES inventory_orders(id),
    location_id INTEGER NOT NULL REFERENCES inventory_locations(id),
    supplier TEXT NOT NULL DEFAULT '',
    courier TEXT NOT NULL DEFAULT '',
    tracking_no TEXT NOT NULL DEFAULT '',
    expected_on TEXT,
    status TEXT NOT NULL DEFAULT 'on_the_way' CHECK (status IN ('on_the_way', 'partial', 'arrived', 'cancelled')),
    photo_stored TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    received_by INTEGER REFERENCES users(id),
    received_at TEXT,
    created_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT
);
CREATE INDEX idx_shipments_status ON shipments(status, location_id);
CREATE INDEX idx_shipments_order ON shipments(order_id);
CREATE TABLE shipment_lines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    shipment_id INTEGER NOT NULL REFERENCES shipments(id) ON DELETE CASCADE,
    order_line_id INTEGER REFERENCES inventory_order_lines(id),
    item_id INTEGER REFERENCES inventory_items(id),
    name TEXT NOT NULL,
    unit TEXT NOT NULL DEFAULT '',
    qty REAL NOT NULL,
    received_qty REAL NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT ''
)
