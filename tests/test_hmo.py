from test_app import Base


class TestHmo(Base):
    def _bill(self, branch, amount):
        from app.util import now_str
        pid = self.q("SELECT id FROM patients WHERE preferred_branch_id = ? LIMIT 1", (branch,))["id"]
        inv = self.conn.insert("invoices", {"branch_id": branch, "patient_id": pid, "status": "issued", "number": f"HM-{amount}",
                                            "issued_at": "2026-11-05", "subtotal_cents": amount, "discount_cents": 0, "tax_cents": 0,
                                            "total_cents": amount, "created_at": now_str()})
        self.conn.insert("invoice_items", {"invoice_id": inv, "description": "Oral prophylaxis", "qty": 1, "unit_price_cents": amount,
                                           "discount_cents": 0, "amount_cents": amount})
        return inv

    def test_default_list_and_payment_shows_hmo(self):
        from app.billing import hmos, parse_pay, pay_label
        with self.app.app_context():
            self.assertEqual(hmos()[:2], ["ETIQA", "Pacific Cross"])
            self.assertEqual(parse_pay("hmo:ETIQA"), ("hmo", "ETIQA"))
            self.assertIsNone(parse_pay("hmo:Unknown HMO"))
            self.assertIsNone(parse_pay("hmo"))                                 # an HMO has to be picked
        self.assertEqual(pay_label("hmo", "iCARE"), "HMO – iCARE")
        mal = self.branch("malolos")
        inv = self._bill(mal, 251700)
        a = self.login("admin")
        self.assertIn('value="hmo:Lacson Card"', a.get(f"/staff/invoices/{inv}").data.decode())
        from io import BytesIO
        a.post(f"/staff/invoices/{inv}/payments", data={"action": "multi", "method": "hmo:Lacson Card", "amount": "2517", "received_at": "2026-11-05",
                                                        "reference": "LOA-5531", "not_signed_reason": "test",
                                                        "proof": (BytesIO(b"\x89PNG\r\n\x1a\n" + b"0" * 64), "loa.png")},
               content_type="multipart/form-data")
        p = self.q("SELECT method, account FROM payments WHERE invoice_id = ? AND status = 'valid'", (inv,))
        self.assertEqual((p["method"], p["account"]), ("hmo", "Lacson Card"))
        self.assertIn("HMO – Lacson Card", a.get(f"/staff/invoices/{inv}").data.decode())
        rep = a.get(f"/staff/reports/hmo?from=2026-11-01&to=2026-11-30&branch={mal}").data.decode()
        self.assertIn("Lacson Card", rep)
        self.assertIn("LOA-5531", rep)
        self.assertIn("2,517.00", rep)
        csv = a.get(f"/staff/reports/hmo?from=2026-11-01&to=2026-11-30&hmo=Lacson+Card&format=csv").data.decode()
        self.assertIn("Lacson Card", csv)
        self.assertNotIn("ETIQA", csv)

    def test_setup_add_rename_hide(self):
        mal = self.branch("malolos")
        inv = self._bill(mal, 99900)
        from app.util import now_str
        self.conn.insert("payments", {"invoice_id": inv, "branch_id": mal, "amount_cents": 99900, "method": "hmo", "account": "HPPI",
                                      "status": "valid", "received_at": "2026-11-06", "created_at": now_str()})
        a = self.login("admin")
        self.assertIn("InLife (Insular Health Care)", a.get("/staff/setup/hmos").data.decode())
        a.post("/staff/setup/hmos", data={"action": "add", "name": "Maxicare"})
        from app.billing import hmos
        with self.app.app_context():
            self.assertIn("Maxicare", hmos())
        i = [h["name"] for h in self._list()].index("HPPI")
        a.post("/staff/setup/hmos", data={"action": "rename", "i": i, "name": "HPPI Health"})
        self.assertEqual(self.q("SELECT account FROM payments WHERE invoice_id = ?", (inv,))["account"], "HPPI Health")
        a.post("/staff/setup/hmos", data={"action": "hide", "i": i})
        with self.app.app_context():
            self.assertNotIn("HPPI Health", hmos())
            self.assertIn("HPPI Health", hmos(include_inactive=True))
        self.assertIn("HMO – HPPI Health", a.get(f"/staff/invoices/{inv}").data.decode())   # old payments keep the name
        r = self.login("reception.malolos")
        self.assertEqual(r.get("/staff/setup/hmos").status_code, 403)

    def _list(self):
        from app import settings
        with self.app.app_context():
            return settings.get("finance.hmos")
