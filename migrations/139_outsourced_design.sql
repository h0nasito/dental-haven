-- Outsourced design: cases (from branches or outside clinics) sent to an outside designer for the design only, paid per unit.
-- Each designer has a price per unit for each kind of design, plus a rush fee per case.
-- The lab pays the designer with a payment voucher that the designer signs; the voucher is also recorded as a lab expense.
CREATE TABLE design_vendors (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lab_id INTEGER NOT NULL REFERENCES laboratories(id),
    name TEXT NOT NULL,
    contact TEXT NOT NULL DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);
CREATE TABLE design_vendor_services (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vendor_id INTEGER NOT NULL REFERENCES design_vendors(id),
    name TEXT NOT NULL,
    rate_cents INTEGER NOT NULL DEFAULT 0,
    rush_cents INTEGER NOT NULL DEFAULT 0,
    active INTEGER NOT NULL DEFAULT 1,
    sort_order INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE design_vouchers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    number TEXT NOT NULL UNIQUE,
    lab_id INTEGER NOT NULL REFERENCES laboratories(id),
    vendor_id INTEGER NOT NULL REFERENCES design_vendors(id),
    issued_on TEXT NOT NULL,
    units INTEGER NOT NULL DEFAULT 0,
    total_cents INTEGER NOT NULL DEFAULT 0,
    method TEXT NOT NULL DEFAULT 'cash',
    account TEXT NOT NULL DEFAULT '',
    reference TEXT NOT NULL DEFAULT '',
    period_from TEXT,
    period_to TEXT,
    notes TEXT NOT NULL DEFAULT '',
    expense_id INTEGER REFERENCES lab_expenses(id),
    signed_stored TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'issued' CHECK (status IN ('issued', 'void')),
    void_reason TEXT NOT NULL DEFAULT '',
    voided_by INTEGER REFERENCES users(id),
    voided_at TEXT,
    created_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL
);
CREATE TABLE design_jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lab_id INTEGER NOT NULL REFERENCES laboratories(id),
    vendor_id INTEGER NOT NULL REFERENCES design_vendors(id),
    lab_case_id INTEGER REFERENCES lab_cases(id),
    lab_work_id INTEGER REFERENCES lab_works(id),
    patient_name TEXT NOT NULL,
    dentist_name TEXT NOT NULL DEFAULT '',
    clinic_name TEXT NOT NULL DEFAULT '',
    case_type TEXT NOT NULL,
    teeth TEXT NOT NULL DEFAULT '',
    units INTEGER NOT NULL DEFAULT 1 CHECK (units > 0),
    material TEXT NOT NULL DEFAULT '',
    service_id INTEGER REFERENCES design_vendor_services(id),
    service TEXT NOT NULL DEFAULT '',
    rate_cents INTEGER NOT NULL DEFAULT 0,
    rush INTEGER NOT NULL DEFAULT 0,
    rush_cents INTEGER NOT NULL DEFAULT 0,
    amount_cents INTEGER NOT NULL DEFAULT 0,
    sent_on TEXT NOT NULL,
    target_on TEXT,
    delivered_on TEXT,
    status TEXT NOT NULL DEFAULT 'sent' CHECK (status IN ('sent', 'delivered', 'cancelled')),
    voucher_id INTEGER REFERENCES design_vouchers(id),
    notes TEXT NOT NULL DEFAULT '',
    created_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT
);
CREATE INDEX idx_design_jobs_vendor ON design_jobs(vendor_id, status);
CREATE INDEX idx_design_jobs_voucher ON design_jobs(voucher_id)
