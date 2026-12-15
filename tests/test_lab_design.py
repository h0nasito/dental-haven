"""Outsourced design: designer price list, cases with rush fee, delivered, voucher per cutoff (also a lab expense), void."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_app import PW, Base  # noqa: E402

URL = "/staff/lab/design/"


class TestLabDesign(Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        from app.auth import hash_password
        from app.util import now_str
        cls.lab = cls.conn.one("SELECT id FROM laboratories WHERE name = 'DSDL'")["id"]
        for name, role in (("dsgbill", "dsg_billing_test"), ("dsgtech", "dsg_tech_test")):
            uid = cls.conn.insert("users", {"email": f"{name}@demo.dentalhaven.test", "name": f"{name} (demo)", "password_hash": hash_password(PW),
                                            "role": "staff", "access_role": role, "active": 1, "must_change_password": 0, "created_at": now_str()})
            cls.conn.execute("INSERT INTO user_labs (user_id, lab_id) VALUES (?, ?)", (uid, cls.lab))
        for p in ("dashboard.view", "lab.works", "lab.billing"):
            cls.conn.execute("INSERT OR IGNORE INTO role_permissions (role, permission) VALUES ('dsg_billing_test', ?)", (p,))
        for p in ("dashboard.view", "lab.works"):
            cls.conn.execute("INSERT OR IGNORE INTO role_permissions (role, permission) VALUES ('dsg_tech_test', ?)", (p,))

    def _designer(self, c, name="Designer Demo A"):
        c.post(URL + "designers", data={"name": name, "contact": "0917 000 0000"})
        vid = self.q("SELECT id FROM design_vendors WHERE name = ?", (name,))["id"]
        c.post(URL + "designers", data={"id": vid, "action": "prices",
                                        "s_id": ["", "", ""], "s_name": ["Crown and bridge design", "Implant restorations", ""],
                                        "s_rate": ["100", "150", ""], "s_rush": ["1000", "1500", ""]})
        svc = {r["name"]: r["id"] for r in self.conn.all("SELECT * FROM design_vendor_services WHERE vendor_id = ?", (vid,))}
        return vid, svc

    def _case(self, c, vid, sid, units, sent, delivered="", rush=False, patient="Demo Patient One"):
        data = {"vendor_id": vid, "service_id": sid, "patient_name": patient, "dentist_name": "Dr. Demo", "clinic_name": "Demo Clinic",
                "case_type": "Zirconia crown", "units": str(units), "material": "Zirconia", "sent_on": sent, "target_on": "", "delivered_on": delivered}
        if rush:
            data["rush"] = "1"
        r = c.post(URL, data=data)
        self.assertEqual(r.status_code, 302, r.data.decode()[:300])
        return self.conn.scalar("SELECT MAX(id) FROM design_jobs")

    def test_price_list_rush_cutoff_voucher_and_void(self):
        from app.views.lab_design import cutoffs
        b = self.login("dsgbill")
        vid, svc = self._designer(b)
        self.assertEqual(len(svc), 2)                                   # the empty row is skipped
        p = cutoffs()[1]                                                # the previous cutoff
        d1, d2 = p["start"].isoformat(), p["end"].isoformat()
        tech = self.login("dsgtech")
        j1 = self._case(tech, vid, svc["Crown and bridge design"], 3, d1)                 # 3 × 100
        j2 = self._case(tech, vid, svc["Implant restorations"], 1, d1, rush=True)         # 150 + rush 1500
        j3 = self._case(tech, vid, svc["Crown and bridge design"], 2, d1)                 # still with the designer
        self.assertEqual(self.q("SELECT amount_cents FROM design_jobs WHERE id = ?", (j1,))["amount_cents"], 30000)
        self.assertEqual(self.q("SELECT amount_cents, rush_cents FROM design_jobs WHERE id = ?", (j2,))["amount_cents"], 165000)
        for j in (j1, j2):
            tech.post(URL + str(j), data={"action": "delivered", "delivered_on": d2})
        self.assertEqual(self.q("SELECT status FROM design_jobs WHERE id = ?", (j1,))["status"], "delivered")
        # the technician can't pay the designer
        self.assertEqual(tech.get(URL + "designers").status_code, 403)
        self.assertEqual(tech.post(URL + "vouchers", data={"job_id": [j1], "paid_with": "cash"}).status_code, 403)
        page = b.get(URL + f"?show=unpaid&period={p['key']}&vendor={vid}").data.decode()
        import re
        self.assertRegex(page, rf'name="job_id" value="{j1}"[^>]*data-vendor="{vid}" checked')
        self.assertNotIn(f'value="{j3}"', page)
        # a case not delivered can't be paid
        r = b.post(URL + "vouchers", data={"job_id": [j1, j3], "paid_with": "cash"}, follow_redirects=True)
        self.assertIn("Only delivered cases", r.data.decode())
        b.post(URL + "vouchers", data={"job_id": [j1, j2], "paid_with": "cash", "period": p["key"], "issued_on": d2})
        v = self.q("SELECT * FROM design_vouchers WHERE vendor_id = ?", (vid,))
        self.assertEqual((v["units"], v["total_cents"], v["period_from"], v["period_to"]), (4, 195000, d1, d2))
        exp = self.q("SELECT * FROM lab_expenses WHERE id = ?", (v["expense_id"],))
        self.assertEqual((exp["category"], exp["amount_cents"], exp["status"]), ("Outsourced design", 195000, "ok"))
        sheet = b.get(URL + f"vouchers/{v['id']}").data.decode()
        self.assertIn("Payment voucher", sheet)
        self.assertIn("Demo Patient O.", sheet)                               # the designer's copy shows a short patient name
        self.assertNotIn("Demo Patient One", sheet)
        self.assertIn("Received by (designer)", sheet)
        # the payment receipt for the designer, with the GCash screenshot added
        import io
        from PIL import Image as PILImage
        png = io.BytesIO()
        PILImage.new("RGB", (300, 500), (0, 120, 200)).save(png, "PNG")
        png.seek(0)
        b.post(URL + f"vouchers/{v['id']}", data={"action": "proof", "proof": (png, "gcash.png")}, content_type="multipart/form-data")
        self.assertTrue(self.q("SELECT proof_stored FROM design_vouchers WHERE id = ?", (v["id"],))["proof_stored"])
        pdf = b.get(URL + f"vouchers/{v['id']}/receipt.pdf")
        self.assertEqual(pdf.status_code, 200)
        self.assertTrue(pdf.data.startswith(b"%PDF"))
        self.assertIn("payment-receipt-DV-", pdf.headers["Content-Disposition"])
        self.assertEqual(tech.get(URL + f"vouchers/{v['id']}/receipt.pdf").status_code, 403)
        with open("/tmp/design-receipt-test.pdf", "wb") as fh:
            fh.write(pdf.data)
        # a paid case can't be changed
        r = tech.post(URL + str(j1), data={"action": "cancel", "reason": "x"}, follow_redirects=True)
        self.assertIn("already paid", r.data.decode())
        b.post(URL + f"vouchers/{v['id']}", data={"action": "void", "reason": "Wrong amount"})
        self.assertEqual(self.q("SELECT status FROM design_vouchers WHERE id = ?", (v["id"],))["status"], "void")
        self.assertIsNone(self.q("SELECT voucher_id FROM design_jobs WHERE id = ?", (j1,))["voucher_id"])
        self.assertEqual(self.q("SELECT status FROM lab_expenses WHERE id = ?", (v["expense_id"],))["status"], "void")
        self.assertEqual(b.get(URL + f"vouchers/{v['id']}/receipt.pdf").status_code, 404)        # no receipt for a voided voucher

    def test_cutoffs(self):
        from datetime import date

        from app.views.lab_design import cutoffs
        c = cutoffs(date(2026, 3, 20))
        self.assertEqual([(x["start"].isoformat(), x["end"].isoformat()) for x in c[:3]],
                         [("2026-03-16", "2026-03-31"), ("2026-03-01", "2026-03-15"), ("2026-02-16", "2026-02-28")])
        self.assertEqual(cutoffs(date(2026, 1, 5))[1]["start"].isoformat(), "2025-12-16")

    def test_needs_designer_and_validates(self):
        b = self.login("dsgbill")
        r = b.post(URL, data={"patient_name": "X", "case_type": "Crown", "units": "1"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("Choose the designer", r.data.decode())
        self.assertEqual(self.login("reception.malolos").get(URL).status_code, 403)
