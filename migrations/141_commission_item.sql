-- Manual dentist commission: which bill line (procedure) it is for. A line with lab work earns commission only after its
-- lab case is marked installed.
ALTER TABLE dentist_commissions ADD COLUMN invoice_item_id INTEGER REFERENCES invoice_items(id)
