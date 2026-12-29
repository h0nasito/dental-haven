-- Org chart: positions (boxes) in a tree, and the people in each box. HR keeps it up to date.
CREATE TABLE org_positions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    parent_id INTEGER REFERENCES org_positions(id),
    branch_id INTEGER REFERENCES branches(id),
    note TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE org_members (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    position_id INTEGER NOT NULL REFERENCES org_positions(id),
    employee_id INTEGER REFERENCES employees(id),
    name TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE INDEX idx_org_members_position ON org_members(position_id);
INSERT INTO role_permissions (role, permission) SELECT DISTINCT role, 'orgchart.view' FROM role_permissions;
INSERT INTO role_permissions (role, permission) SELECT DISTINCT role, 'orgchart.manage' FROM role_permissions WHERE permission = 'attendance.manage'
