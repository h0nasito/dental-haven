from io import BytesIO

from test_app import Base

PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\rIDATx\x9cc\xf8"
       b"\xcf\xc0\x00\x00\x03\x01\x01\x00\xc9\xfe\x92\xef\x00\x00\x00\x00IEND\xaeB`\x82")


class TestLabReceipt(Base):
    def _bill(self, lab_fee=114000):
        from app.util import now_str
        mal = self.branch("malolos")
        pid = self.q("SELECT id FROM patients WHERE preferred_branch_id = ? LIMIT 1", (mal,))["id"]
        inv = self.conn.insert("invoices", {"branch_id": mal, "patient_id": pid, "status": "issued", "number": f"LR-{lab_fee}-{now_str()}",
                                            "issued_at": "2026-12-10", "subtotal_cents": 456000, "discount_cents": 0, "tax_cents": 0,
                                            "total_cents": 456000, "created_at": now_str()})
        item = self.conn.insert("invoice_items", {"invoice_id": inv, "description": "Onlay (demo)", "qty": 1, "unit_price_cents": 456000,
                                                  "discount_cents": 0, "amount_cents": 456000, "lab_fee_cents": lab_fee})
        return inv, item

    def _up(self, c, inv, item, signed=True, name="r.png"):
        data = {"receipt": (BytesIO(PNG), name), "note": "Lab OR 77"}
        if signed:
            data["dentist_signed"] = "1"
        return c.post(f"/staff/invoices/{inv}/items/{item}/lab-receipt", data=data, content_type="multipart/form-data", follow_redirects=True)

    def test_upload_needs_dentist_signature_tick(self):
        inv, item = self._bill()
        a = self.login("admin")
        self.assertIn("No lab receipt yet", a.get(f"/staff/invoices/{inv}").data.decode())
        r = self._up(a, inv, item, signed=False).data.decode()
        self.assertIn("Have the dentist sign the lab receipt first", r)
        self.assertEqual(self.conn.scalar("SELECT COUNT(*) FROM lab_fee_receipts WHERE invoice_item_id = ?", (item,)), 0)
        self._up(a, inv, item)
        rid = self.q("SELECT id FROM lab_fee_receipts WHERE invoice_item_id = ?", (item,))["id"]
        page = a.get(f"/staff/invoices/{inv}").data.decode()
        self.assertIn("Lab receipt ✓ signed by dentist", page)
        self.assertIn("Lab OR 77", page)
        f = a.get(f"/staff/invoices/{inv}/lab-receipts/{rid}")
        self.assertEqual(f.status_code, 200)
        self.assertIn("no-store", f.headers["Cache-Control"])
        a.post(f"/staff/invoices/{inv}/lab-receipts/{rid}/remove", data={"reason": "Blurry"})
        self.assertIn("No lab receipt yet", a.get(f"/staff/invoices/{inv}").data.decode())
        self.assertEqual(a.get(f"/staff/invoices/{inv}/lab-receipts/{rid}").status_code, 404)

    def test_line_without_lab_fee_and_permissions(self):
        inv, item = self._bill(lab_fee=0)
        a = self.login("admin")
        self.assertNotIn("Upload lab fee receipt", a.get(f"/staff/invoices/{inv}").data.decode())
        self.assertIn("has no lab fee or lab case", self._up(a, inv, item).data.decode())
        inv2, item2 = self._bill(lab_fee=50000)
        dentist = self.login("dentist.malolos")
        res = dentist.post(f"/staff/invoices/{inv2}/items/{item2}/lab-receipt", data={"receipt": (BytesIO(PNG), "r.png"), "dentist_signed": "1"},
                           content_type="multipart/form-data")
        if not self.q("SELECT 1 AS x FROM role_permissions WHERE role = 'dentist' AND permission IN ('bills.edit', 'payments.add')"):
            self.assertEqual(res.status_code, 403)
