-- Lab fee receipts: a photo (or PDF) of the lab's printed receipt for a bill line, signed by the dentist before it is uploaded.
-- dentist_signed records that the uploader confirmed the dentist's signature is on it.
CREATE TABLE lab_fee_receipts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id INTEGER NOT NULL REFERENCES invoices(id),
    invoice_item_id INTEGER NOT NULL REFERENCES invoice_items(id),
    stored_name TEXT NOT NULL,
    dentist_signed INTEGER NOT NULL DEFAULT 0 CHECK (dentist_signed = 1),
    note TEXT,
    uploaded_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL,
    removed_by INTEGER REFERENCES users(id),
    removed_at TEXT,
    remove_reason TEXT
);
CREATE INDEX idx_lab_fee_receipts_item ON lab_fee_receipts(invoice_item_id)
