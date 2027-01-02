from test_app import Base


class TestUnpaidBalances(Base):
    def _bill(self, pid, mal, svc, amount, number, paid=0):
        from app.util import now_str
        inv = self.conn.insert("invoices", {"branch_id": mal, "patient_id": pid, "number": number, "status": "issued", "issued_at": "2026-10-01",
                                            "subtotal_cents": amount, "discount_cents": 0, "tax_cents": 0, "total_cents": amount, "created_at": now_str()})
        self.conn.insert("invoice_items", {"invoice_id": inv, "service_id": svc, "description": "Metal braces (demo line)", "qty": 1,
                                           "unit_price_cents": amount, "discount_cents": 0, "amount_cents": amount})
        if paid:
            self.conn.insert("payments", {"invoice_id": inv, "branch_id": mal, "kind": "payment", "amount_cents": paid, "method": "cash",
                                          "received_at": "2026-10-02 10:00", "status": "valid", "created_at": now_str()})
        return inv

    def test_grouped_by_treatment_and_payment_followups(self):
        from app.util import now_str
        mal = self.branch("malolos")
        ortho = self.q("SELECT id, name FROM services WHERE category LIKE 'Ortho%' LIMIT 1")
        pid = self.conn.insert("patients", {"chart_no": "UB-1", "first_name": "Unpaid", "last_name": "Balancedemo", "preferred_branch_id": mal,
                                            "created_at": now_str()})
        inv = self._bill(pid, mal, ortho["id"], 4000000, "UB-TEST-1", paid=1000000)
        paid_inv = self._bill(pid, mal, ortho["id"], 50000, "UB-TEST-2", paid=50000)
        r = self.login("admin")
        page = r.get("/staff/followups/unpaid").data.decode()
        self.assertIn("UB-TEST-1", page)
        self.assertNotIn("UB-TEST-2", page)                          # fully paid
        self.assertIn(ortho["name"].replace("&", "&amp;"), page.split("UB-TEST-1")[0].rsplit("<h2>", 1)[1])    # under its treatment
        self.assertIn("₱30,000.00", page)
        r.post("/staff/followups/unpaid", data={"ids": [inv, paid_inv], "show": "todo"})
        fu = self.q("SELECT * FROM follow_ups WHERE invoice_id = ?", (inv,))
        self.assertEqual((fu["kind"], fu["status"], fu["patient_id"]), ("balance", "open", pid))
        self.assertIsNone(self.q("SELECT id FROM follow_ups WHERE invoice_id = ?", (paid_inv,)))
        self.assertNotIn("UB-TEST-1", r.get("/staff/followups/unpaid").data.decode())             # has a follow-up now
        self.assertIn("UB-TEST-1", r.get("/staff/followups/unpaid?show=all").data.decode())
        # "Paid the balance" is refused while there is still a balance
        r.post(f"/staff/followups/{fu['id']}", data={"action": "complete", "result": "paid", "outcome": "Says paid"})
        self.assertEqual(self.q("SELECT status FROM follow_ups WHERE id = ?", (fu["id"],))["status"], "open")
        self.assertIn("Promised to pay", r.get(f"/staff/followups/{fu['id']}").data.decode())
        # paying the rest closes it by itself
        self.conn.insert("payments", {"invoice_id": inv, "branch_id": mal, "kind": "payment", "amount_cents": 3000000, "method": "cash",
                                      "received_at": "2026-12-02 10:00", "status": "valid", "created_at": now_str()})
        r.get("/staff/followups")
        self.assertEqual(self.q("SELECT status, result FROM follow_ups WHERE id = ?", (fu["id"],))["result"], "paid")
        # balances need billing access; without follow-ups access you can look but not create
        self.assertEqual(self.login("reception.malolos").get("/staff/followups/unpaid").status_code, 403)
