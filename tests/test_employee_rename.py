from test_app import Base


class TestEmployeeRename(Base):
    def test_rename_employee_and_account(self):
        from app.util import now_str
        uid = self.q("SELECT id FROM users WHERE email LIKE 'staff.malolos%'")["id"]
        emp = self.q("SELECT * FROM employees WHERE user_id = ?", (uid,))
        if not emp:
            eid = self.conn.insert("employees", {"user_id": uid, "full_name": "Rename Demo", "primary_branch_id": self.branch("malolos"),
                                                 "active": 1, "created_at": now_str()})
            emp = self.q("SELECT * FROM employees WHERE id = ?", (eid,))
        a = self.login("admin")
        base = {"action": "details", "position": emp["position"] or "Staff", "primary_branch_id": str(emp["primary_branch_id"]),
                "employment_type": emp["employment_type"], "active": "1"}
        a.post(f"/staff/employees/{emp['id']}", data={**base, "full_name": "  Renamed   Demo Person ", "rename_account": "1"})
        self.assertEqual(self.q("SELECT full_name FROM employees WHERE id = ?", (emp["id"],))["full_name"], "Renamed Demo Person")
        self.assertEqual(self.q("SELECT name FROM users WHERE id = ?", (uid,))["name"], "Renamed Demo Person")
        # only the employee record, not the account
        a.post(f"/staff/employees/{emp['id']}", data={**base, "full_name": "Payroll Name Demo"})
        self.assertEqual(self.q("SELECT full_name FROM employees WHERE id = ?", (emp["id"],))["full_name"], "Payroll Name Demo")
        self.assertEqual(self.q("SELECT name FROM users WHERE id = ?", (uid,))["name"], "Renamed Demo Person")
        # a name another active employee already has is refused
        other = self.conn.insert("employees", {"full_name": "Twin Name Demo", "active": 1, "created_at": now_str()})
        r = a.post(f"/staff/employees/{emp['id']}", data={**base, "full_name": "twin name demo"}, follow_redirects=True)
        self.assertIn("already named", r.data.decode())
        self.assertEqual(self.q("SELECT full_name FROM employees WHERE id = ?", (emp["id"],))["full_name"], "Payroll Name Demo")
        self.assertTrue(other)
