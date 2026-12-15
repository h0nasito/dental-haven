-- Outsourced design: the proof of payment (GCash or bank screenshot) on a payment voucher, added to the receipt sent to the designer.
ALTER TABLE design_vouchers ADD COLUMN proof_stored TEXT NOT NULL DEFAULT ''
