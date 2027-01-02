-- Absences and leave taken on the Employees list: HR (and the super admin) only.
INSERT INTO role_permissions (role, permission) SELECT DISTINCT role, 'attendance.summary' FROM role_permissions WHERE role = 'hr'
