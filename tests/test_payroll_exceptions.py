from test_app import Base


class TestPayrollExceptions(Base):
    def test_bulk_fix_and_approve_anyway(self):
        from app import settings
        recs = self.conn.all("SELECT * FROM time_records WHERE status = 'exception' AND time_in IS NOT NULL AND time_out IS NULL "
                             "AND time_in < '17:00' LIMIT 2")
        if len(recs) < 2:
            self.skipTest("demo data has no open time-outs")
        a = self.login("admin")
        page = a.get(f"/staff/attendance?status=exception&from=2000-01-01&to=2100-01-01").data.decode()
        self.assertIn("Fix ticked exceptions", page)
        a.post("/staff/attendance/bulk-fix", data={"ids": [r["id"] for r in recs], "action": "set_out", "time": "18:00", "reason": ""})
        self.assertEqual(self.q("SELECT status FROM time_records WHERE id = ?", (recs[0]["id"],))["status"], "exception")
        a.post("/staff/attendance/bulk-fix", data={"ids": [r["id"] for r in recs], "action": "set_out", "time": "18:00",
                                                   "reason": "Forgot to time out (demo)"})
        for r in recs:
            row = self.q("SELECT status, time_out FROM time_records WHERE id = ?", (r["id"],))
            self.assertEqual((row["status"], row["time_out"]), ("corrected", "18:00"))
        # approve anyway: needs a reason, and a different approver
        with self.app.app_context():
            settings.put("payroll.rules_confirmed", True, None, self.conn)
        pp = self.q("SELECT * FROM payroll_periods WHERE status = 'draft' LIMIT 1")
        self.conn.execute("UPDATE payroll_lines SET open_exceptions = 3 WHERE period_id = ?", (pp["id"],))
        self.conn.execute("UPDATE payroll_periods SET status = 'submitted', submitted_by = (SELECT id FROM users WHERE email LIKE 'dentist.malolos%') "
                          "WHERE id = ?", (pp["id"],))
        r = a.post(f"/staff/payroll/{pp['id']}", data={"action": "approve"}, follow_redirects=True).data.decode()
        self.assertIn("Approve anyway", r)
        self.assertEqual(self.q("SELECT status FROM payroll_periods WHERE id = ?", (pp["id"],))["status"], "submitted")
        a.post(f"/staff/payroll/{pp['id']}", data={"action": "approve", "override": "1", "override_reason": "Checked with the logbook"})
        self.assertEqual(self.q("SELECT status FROM payroll_periods WHERE id = ?", (pp["id"],))["status"], "approved")
        self.assertIsNotNone(self.q("SELECT id FROM audit_log WHERE action = 'payroll_approved_with_exceptions' AND entity_id = ?", (pp["id"],)))
