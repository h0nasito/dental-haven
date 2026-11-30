-- Merchandise given for free (e.g. a freebie with braces): ₱0, no payment, but the stock is still deducted.
ALTER TABLE merch_sales ADD COLUMN free_reason TEXT NOT NULL DEFAULT ''
