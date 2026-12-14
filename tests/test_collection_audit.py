from test_app import Base


class TestCollectionAudit(Base):
    DAY = "2021-03-09"

    def _pay(self, branch, amount):
        from app.util import now_str
        pid = self.q("SELECT id FROM patients WHERE preferred_branch_id = ? LIMIT 1", (branch,))["id"]
        inv = self.conn.insert("invoices", {"branch_id": branch, "patient_id": pid, "status": "issued", "number": f"CA-{amount}",
                                            "issued_at": self.DAY, "subtotal_cents": amount, "discount_cents": 0, "tax_cents": 0,
                                            "total_cents": amount, "created_at": now_str()})
        self.conn.insert("invoice_items", {"invoice_id": inv, "description": "Cleaning", "qty": 1, "unit_price_cents": amount,
                                           "discount_cents": 0, "amount_cents": amount})
        self.conn.insert("payments", {"invoice_id": inv, "branch_id": branch, "amount_cents": amount, "method": "cash", "status": "valid",
                                      "received_at": self.DAY, "created_at": now_str()})

    def test_clear_change_reopen(self):
        mal = self.branch("malolos")
        self._pay(mal, 150000)
        url = f"/staff/reports/collections-day?date={self.DAY}&branch={mal}"
        a = self.login("admin")
        self.assertIn("Not yet audited", a.get(url).data.decode())
        a.post("/staff/reports/collections-day/audit", data={"date": self.DAY, "branch_id": mal, "action": "clear", "note": "Cash counted"})
        page = a.get(url).data.decode()
        self.assertIn("Audited &amp; cleared", page)
        self.assertIn("Cash counted", page)
        row = self.q("SELECT * FROM collection_audits WHERE branch_id = ? AND day = ?", (mal, self.DAY))
        self.assertEqual((row["status"], row["total_cents"], row["n"]), ("cleared", 150000, 1))
        self._pay(mal, 20000)                                                   # a payment entered late
        self.assertIn("Changed after clearing", a.get(url).data.decode())
        a.post("/staff/reports/collections-day/audit", data={"date": self.DAY, "branch_id": mal, "action": "reopen", "reason": ""})
        self.assertEqual(self.q("SELECT status FROM collection_audits WHERE id = ?", (row["id"],))["status"], "cleared")
        a.post("/staff/reports/collections-day/audit", data={"date": self.DAY, "branch_id": mal, "action": "reopen", "reason": "Late GCash"})
        self.assertIn("Reopened", a.get(url).data.decode())
        a.post("/staff/reports/collections-day/audit", data={"date": self.DAY, "branch_id": mal, "action": "clear"})
        row = self.q("SELECT * FROM collection_audits WHERE id = ?", (row["id"],))
        self.assertEqual((row["status"], row["total_cents"], row["n"]), ("cleared", 170000, 2))

    def test_only_auditors_can_clear(self):
        mal, day = self.branch("malolos"), "2021-03-10"
        self.conn.execute("INSERT OR IGNORE INTO role_permissions (role, permission) VALUES ('receptionist', 'collections.daily')")
        r = self.login("reception.malolos")
        self.assertNotIn("Mark as audited", r.get(f"/staff/reports/collections-day?date={day}").data.decode())
        res = r.post("/staff/reports/collections-day/audit", data={"date": day, "branch_id": mal, "action": "clear"})
        self.assertEqual(res.status_code, 403)
        self.assertIsNone(self.q("SELECT id FROM collection_audits WHERE branch_id = ? AND day = ?", (mal, day)))
