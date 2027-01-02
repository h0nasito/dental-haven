-- Payment follow-ups: an "Outstanding balance" follow-up can point to the bill it is about (closes when the bill is paid).
ALTER TABLE follow_ups ADD COLUMN invoice_id INTEGER REFERENCES invoices(id);
CREATE INDEX idx_followups_invoice ON follow_ups(invoice_id)
