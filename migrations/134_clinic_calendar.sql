-- Clinic calendar (not patients): clinic events and meetings, plus holidays and staff/dentist birthdays.
ALTER TABLE employees ADD COLUMN birth_date TEXT;
CREATE TABLE clinic_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'event',
    starts_on TEXT NOT NULL,
    ends_on TEXT NOT NULL,
    start_time TEXT,
    end_time TEXT,
    branch_id INTEGER REFERENCES branches(id),
    notes TEXT NOT NULL DEFAULT '',
    created_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL,
    updated_at TEXT,
    deleted_at TEXT
);
CREATE INDEX idx_clinic_events_days ON clinic_events(starts_on, ends_on);
INSERT INTO role_permissions (role, permission) SELECT DISTINCT role, 'clinic_calendar.manage' FROM role_permissions WHERE permission = 'attendance.manage'
