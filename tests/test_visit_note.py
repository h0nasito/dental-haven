"""New progress note: services per tooth, notes, recall, attachments, bill with discounts, patient signature, drafts."""
from __future__ import annotations

import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_app import Base  # noqa: E402
from test_patient_profile import PNG  # noqa: E402

JPG = b"\xff\xd8\xff\xe0" + b"0" * 200


class TestVisitNote(Base):
    def setUp(self):
        Base.setUp(self)
        self.doc = self.q("SELECT id FROM users WHERE email = 'dentist.sjdm@demo.dentalhaven.test'")["id"]
        self.pid = self.q("SELECT patient_id AS id FROM patient_assignments WHERE dentist_id = ? LIMIT 1", (self.doc,))["id"]
        self.sjdm = self.branch("sjdm")

    def _post(self, client, **extra):
        data = {"visit_date": "2025-06-03", "recall_date": "2025-07-03", "recall_reason": "Braces adjustment",
                "dentist_id": str(self.doc), "branch_id": str(self.sjdm), "body": "Adjusted wires. Patient tolerated well.",
                "line_service_id": ["", ""], "line_desc": ["Rebracket - Ordinary", "Braces Adjustment"], "line_tooth": ["35, 46", ""],
                "line_qty": ["", ""], "line_price": ["450", "1000"], "line_disc": ["10", ""], "bill_disc": "5", "create_bill": "1",
                "signature": "data:image/png;base64," + PNG, "action": "save"}
        data.update(extra)
        return client.post(f"/staff/patients/{self.pid}/visit-note", data=data, content_type="multipart/form-data")

    def test_save_note_creates_everything(self):
        admin = self.login("admin")
        page = admin.get(f"/staff/patients/{self.pid}?tab=notes").data.decode()
        self.assertIn('id="dlg-pn"', page)
        self.assertIn('id="pn-services"', page)
        r = self._post(admin, files=[(io.BytesIO(JPG), "xray.jpg")])
        self.assertEqual(r.status_code, 302)
        v = self.q("SELECT * FROM visit_notes WHERE patient_id = ? AND status = 'saved' ORDER BY id DESC", (self.pid,))
        self.assertTrue(v["signature_name"].startswith("signatures/"))
        procs = self.conn.all("SELECT * FROM procedures WHERE visit_note_id = ? ORDER BY id", (v["id"],))
        self.assertEqual([(p["description"], p["tooth"], p["performed_at"], p["performed_by"]) for p in procs],
                         [("Rebracket - Ordinary", "35, 46", "2025-06-03", self.doc), ("Braces Adjustment", "", "2025-06-03", self.doc)])
        self.assertIn("Adjusted wires", self.q("SELECT body FROM clinical_notes WHERE id = ?", (v["note_id"],))["body"])
        fu = self.q("SELECT * FROM follow_ups WHERE id = ?", (v["followup_id"],))
        self.assertEqual((fu["kind"], fu["due_at"][:10], fu["title"]), ("recall", "2025-07-03", "Recall: Braces adjustment"))
        self.assertEqual(self.q("SELECT COUNT(*) AS n FROM patient_documents WHERE visit_note_id = ?", (v["id"],))["n"], 1)
        # bill: 2 teeth x 450 = 900 - 10% = 810; + 1,000 = 1,810; bill discount 5% = 90.50 -> 1,719.50
        inv = self.q("SELECT * FROM invoices WHERE id = ?", (v["invoice_id"],))
        self.assertEqual((inv["status"], inv["subtotal_cents"], inv["discount_cents"], inv["total_cents"]), ("issued", 181000, 9050, 171950))
        items = self.conn.all("SELECT * FROM invoice_items WHERE invoice_id = ? ORDER BY id", (inv["id"],))
        self.assertEqual([(i["qty"], i["unit_price_cents"], i["discount_cents"], i["amount_cents"], i["tooth"], i["dentist_id"], i["done_on"])
                          for i in items], [(2, 45000, 9000, 81000, "35, 46", self.doc, "2025-06-03"),
                                            (1, 100000, 0, 100000, "", self.doc, "2025-06-03")])
        notes = admin.get(f"/staff/patients/{self.pid}?tab=notes").data.decode()
        for part in ("Signed by patient", "Recall Jul 3, 2025", "₱810.00", "1 file"):
            self.assertIn(part, notes)
        # the note text sits in the same row as the services (one row for the visit)
        row = notes.split("Jun 3, 2025")[1].split("</tr>")[0]
        self.assertIn("Adjusted wires", row)
        self.assertIn("Rebracket - Ordinary", row)
        sig = admin.get(f"/staff/patients/{self.pid}/visit-notes/{v['id']}/signature")
        self.assertEqual((sig.status_code, sig.mimetype), (200, "image/png"))

    def test_cancel_visit_hides_it_and_cancels_recall(self):
        admin = self.login("admin")
        self.conn.execute("UPDATE appointments SET status = 'cancelled' WHERE patient_id = ?", (self.pid,))   # no later visit: the recall stays open
        self._post(admin, recall_date="2025-08-09", create_bill="", visit_date="2025-06-09")
        v = self.q("SELECT * FROM visit_notes WHERE patient_id = ? AND status = 'saved' AND visit_date = '2025-06-09'", (self.pid,))
        self.assertIsNotNone(v)
        page = admin.get(f"/staff/patients/{self.pid}?tab=notes").data.decode()
        self.assertIn("Recall Aug 9, 2025", page)
        self.assertIn("Cancel visit", page)
        admin.post(f"/staff/patients/{self.pid}/visit-notes/{v['id']}/cancel", data={"reason": ""})          # needs a reason
        self.assertIsNone(self.q("SELECT cancelled_at FROM visit_notes WHERE id = ?", (v["id"],))["cancelled_at"])
        admin.post(f"/staff/patients/{self.pid}/visit-notes/{v['id']}/cancel", data={"reason": "Entered by mistake"})
        v2 = self.q("SELECT * FROM visit_notes WHERE id = ?", (v["id"],))
        self.assertIsNotNone(v2["cancelled_at"])
        self.assertTrue(v2["signature_name"])                                        # the signed record is kept
        self.assertEqual(self.q("SELECT status FROM follow_ups WHERE id = ?", (v["followup_id"],))["status"], "cancelled")
        self.assertNotIn("Recall Aug 9, 2025", admin.get(f"/staff/patients/{self.pid}?tab=notes").data.decode())
        # a receptionist can't
        self.assertEqual(self.login("reception.sjdm").post(f"/staff/patients/{self.pid}/visit-notes/{v['id']}/cancel",
                                                            data={"reason": "x y z"}).status_code, 403)

    def test_no_bill_without_billing_permission_and_dentist_is_self(self):
        doc = self.login("dentist.sjdm")
        self._post(doc, dentist_id="", signature="")
        v = self.q("SELECT * FROM visit_notes WHERE patient_id = ? AND status = 'saved' ORDER BY id DESC", (self.pid,))
        self.assertEqual(v["dentist_id"], self.doc)
        if not self.q("SELECT 1 AS x FROM role_permissions WHERE role = 'dentist' AND permission = 'billing.manage'"):
            self.assertIsNone(v["invoice_id"])
        self.assertEqual(v["signature_name"], "")

    def test_draft_then_errors_keep_input_then_save(self):
        admin = self.login("admin")
        self._post(admin, action="draft", signature="")
        d = self.q("SELECT * FROM visit_notes WHERE patient_id = ? AND status = 'draft' ORDER BY id DESC", (self.pid,))
        self.assertIsNotNone(d)
        self.assertIsNone(self.q("SELECT id FROM procedures WHERE visit_note_id = ?", (d["id"],)))
        self.assertIsNone(d["invoice_id"])
        page = admin.get(f"/staff/patients/{self.pid}?tab=notes&draft={d['id']}").data.decode()
        self.assertIn("data-autoopen", page)
        self.assertIn('value="Rebracket - Ordinary"', page)
        # a mistake (future date) keeps the input in the same draft
        r = self._post(admin, draft_id=str(d["id"]), visit_date="2099-01-01")
        self.assertIn(f"draft={d['id']}", r.headers["Location"])
        self.assertEqual(self.q("SELECT status FROM visit_notes WHERE id = ?", (d["id"],))["status"], "draft")
        self.assertEqual(self.q("SELECT COUNT(*) AS n FROM visit_notes WHERE patient_id = ? AND status = 'draft'", (self.pid,))["n"], 1)
        # bad discount
        self._post(admin, draft_id=str(d["id"]), line_disc=["abc", ""])
        self.assertEqual(self.q("SELECT status FROM visit_notes WHERE id = ?", (d["id"],))["status"], "draft")
        # now save the draft
        self._post(admin, draft_id=str(d["id"]))
        self.assertEqual(self.q("SELECT status FROM visit_notes WHERE id = ?", (d["id"],))["status"], "saved")
        self.assertEqual(self.q("SELECT COUNT(*) AS n FROM procedures WHERE visit_note_id = ?", (d["id"],))["n"], 2)

    def test_delete_draft_and_access(self):
        admin = self.login("admin")
        self._post(admin, action="draft", signature="")
        d = self.q("SELECT id FROM visit_notes WHERE patient_id = ? AND status = 'draft' ORDER BY id DESC", (self.pid,))["id"]
        front = self.login("staff.malolos")
        self.assertIn(front.post(f"/staff/patients/{self.pid}/visit-note", data={"action": "save"}).status_code, (403, 404))
        admin.post(f"/staff/patients/{self.pid}/visit-notes/{d}/delete")
        self.assertIsNone(self.q("SELECT id FROM visit_notes WHERE id = ?", (d,)))


class TestNoteToBill(TestVisitNote):
    """A dentist saves services; the cashier creates the bill from the note."""

    def test_dentist_note_waits_for_cashier(self):
        from app.util import today
        t = today().isoformat()
        doc = self.login("dentist.sjdm")
        r = self._post(doc, visit_date=t, recall_date="", signature="", create_bill="1")
        self.assertEqual(r.status_code, 302)
        v = self.q("SELECT * FROM visit_notes WHERE patient_id = ? AND status = 'saved' ORDER BY id DESC", (self.pid,))
        self.assertIsNone(v["invoice_id"])
        self.assertEqual(v["create_bill"], 1)
        # billing staff of the branch are notified (no patient name in the notification)
        n = self.q("SELECT * FROM notifications WHERE kind = 'to_bill' ORDER BY id DESC LIMIT 1")
        self.assertIn("Progress note to bill", n["title"])
        self.assertNotIn(self.q("SELECT last_name FROM patients WHERE id = ?", (self.pid,))["last_name"], n["title"] + n["body"])
        admin = self.login("admin")
        page = admin.get(f"/staff/patients/{self.pid}?tab=billing").data.decode()
        self.assertIn("Progress notes waiting for a bill", page)
        self.assertIn("₱1,719.50", page)
        self.assertIn("Progress notes waiting for a bill", admin.get("/staff/invoices").data.decode())
        r = admin.post(f"/staff/patients/{self.pid}/visit-note/{v['id']}/bill", data={})
        self.assertEqual(r.status_code, 302)
        v = self.q("SELECT * FROM visit_notes WHERE id = ?", (v["id"],))
        inv = self.q("SELECT * FROM invoices WHERE id = ?", (v["invoice_id"],))
        self.assertEqual((inv["status"], inv["subtotal_cents"], inv["discount_cents"], inv["total_cents"]), ("issued", 181000, 9050, 171950))
        items = self.conn.all("SELECT qty, tooth, dentist_id, done_on FROM invoice_items WHERE invoice_id = ? ORDER BY id", (inv["id"],))
        self.assertEqual([(i["qty"], i["tooth"], i["dentist_id"], i["done_on"]) for i in items], [(2, "35, 46", self.doc, t), (1, "", self.doc, t)])
        from app.views.patients import notes_to_bill
        with self.app.test_request_context():
            from flask import g
            from app.db import get_db
            waiting = notes_to_bill(get_db(), [self.sjdm], self.pid)
        self.assertFalse([w for w in waiting if w["kind"] == "note" and w["id"] == v["id"]])
        # twice: no second bill
        admin.post(f"/staff/patients/{self.pid}/visit-note/{v['id']}/bill", data={})
        self.assertEqual(self.conn.scalar("SELECT COUNT(*) FROM visit_notes WHERE invoice_id = ?", (inv["id"],)), 1)
        # a dentist can't create bills
        self.assertEqual(doc.post(f"/staff/patients/{self.pid}/visit-note/{v['id']}/bill", data={}).status_code, 403)

    def test_plan_and_recorded_procedures_wait_too(self):
        """Generate progress note (treatment plan) and Record procedure by a dentist also reach the cashier."""
        from app.util import now_str, today
        doc = self.login("dentist.sjdm")
        self.conn.execute("UPDATE patients SET preferred_branch_id = ? WHERE id = ?", (self.sjdm, self.pid))
        plan = self.conn.insert("treatment_plans", {"patient_id": self.pid, "title": "Plan T2B", "status": "accepted", "created_at": now_str(),
                                                    "updated_at": now_str()})
        item = self.conn.insert("treatment_plan_items", {"plan_id": plan, "description": "Composite filling T2B", "tooth": "16",
                                                         "estimate_cents": 150000, "status": "pending", "seq": 1})
        doc.post(f"/staff/patients/{self.pid}/plans", data={"action": "generate", "plan_id": plan, "item_id": item})
        pr = self.q("SELECT * FROM procedures WHERE description = 'Composite filling T2B'")
        self.assertIsNotNone(pr, "plan item was not generated")
        self.assertEqual(pr["price_cents"], 150000)
        from app.views.patients import notes_to_bill
        with self.app.test_request_context():
            from app.db import get_db
            waiting = [w for w in notes_to_bill(get_db(), [self.sjdm], self.pid) if w["kind"] == "proc" and pr["id"] in w["proc_ids"]]
        self.assertEqual(len(waiting), 1)
        admin = self.login("admin")
        r = admin.post(f"/staff/patients/{self.pid}/procedures/bill", data={"ids": ",".join(str(i) for i in waiting[0]["proc_ids"])})
        self.assertEqual(r.status_code, 302)
        inv_id = self.q("SELECT invoice_id FROM procedures WHERE id = ?", (pr["id"],))["invoice_id"]
        self.assertTrue(inv_id)
        lines = self.conn.all("SELECT description, amount_cents FROM invoice_items WHERE invoice_id = ?", (inv_id,))
        self.assertIn(("Composite filling T2B", 150000), [(l["description"], l["amount_cents"]) for l in lines])

    def test_no_bill_needed(self):
        from app.util import today
        doc = self.login("dentist.sjdm")
        self._post(doc, visit_date=today().isoformat(), recall_date="", signature="")
        v = self.q("SELECT * FROM visit_notes WHERE patient_id = ? AND status = 'saved' ORDER BY id DESC", (self.pid,))
        admin = self.login("admin")
        admin.post(f"/staff/patients/{self.pid}/visit-note/{v['id']}/bill", data={"action": "skip"})
        self.assertTrue(self.q("SELECT bill_skipped_at FROM visit_notes WHERE id = ?", (v["id"],))["bill_skipped_at"])
        self.assertIsNone(self.q("SELECT invoice_id FROM visit_notes WHERE id = ?", (v["id"],))["invoice_id"])


for _n in [n for n in dir(TestVisitNote) if n.startswith("test_")]:
    setattr(TestNoteToBill, _n, None)


class TestEnteredBy(TestVisitNote):
    def test_shows_who_entered_the_note(self):
        admin = self.login("admin")
        self._post(admin, signature="")
        notes = admin.get(f"/staff/patients/{self.pid}?tab=notes").data.decode()
        row = notes.split("Jun 3, 2025")[1].split("</td>")[0]
        self.assertIn("Entered by Demo Super Admin", row)
        # the dentist's own note doesn't repeat their name
        doc = self.login("dentist.sjdm")
        self._post(doc, visit_date="2025-06-04", recall_date="", signature="")
        notes = doc.get(f"/staff/patients/{self.pid}?tab=notes").data.decode()
        self.assertNotIn("Entered by", notes.split("Jun 4, 2025")[1].split("</td>")[0])


for _n in [n for n in dir(TestVisitNote) if n.startswith("test_")]:
    setattr(TestEnteredBy, _n, None)


class TestVisitNoteXray(Base):
    """X-rays added in a progress note: kept in the dentist's record, paid in the X-ray section (not the patient's bill)."""
    _post = TestVisitNote._post

    def setUp(self):
        self.doc = self.q("SELECT id FROM users WHERE email = 'dentist.sjdm@demo.dentalhaven.test'")["id"]
        self.pid = self.q("SELECT patient_id AS id FROM patient_assignments WHERE dentist_id = ? LIMIT 1", (self.doc,))["id"]
        self.sjdm = self.branch("sjdm")

    def test_xray_in_progress_note_goes_to_xray_section(self):
        from app.views.patients import notes_to_bill
        doc = self.login("dentist.sjdm")
        invs = self.conn.scalar("SELECT COUNT(*) FROM invoices WHERE patient_id = ?", (self.pid,))
        from datetime import date
        r = self._post(doc, dentist_id="", signature="", recall_date="", visit_date=date.today().isoformat(), line_service_id=["", "", ""],
                       line_desc=["PANORAMIC XRAY", "Xray - Periapical", "Oral prophylaxis (Mild)"], line_tooth=["", "36", ""],
                       line_qty=["", "", ""], line_price=["1000", "300", "800"], line_disc=["", "", ""], bill_disc="")
        self.assertEqual(r.status_code, 302)
        v = self.q("SELECT * FROM visit_notes WHERE patient_id = ? AND status = 'saved' ORDER BY id DESC", (self.pid,))
        x = self.q("SELECT * FROM xrays WHERE visit_note_id = ?", (v["id"],))
        self.assertIsNotNone(x)
        self.assertEqual((x["total_cents"], x["requested_by"], x["patient_id"]), (100000, self.doc, self.pid))
        self.assertEqual([i["description"] for i in self.conn.all("SELECT description FROM xray_items WHERE xray_id = ?", (x["id"],))],
                         ["Panoramic"])
        procs = self.conn.all("SELECT description, xray_id FROM procedures WHERE visit_note_id = ? ORDER BY id", (v["id"],))
        self.assertEqual([(p["description"], bool(p["xray_id"])) for p in procs],
                         [("PANORAMIC XRAY", True), ("Xray - Periapical", False), ("Oral prophylaxis (Mild)", False)])
        # the cashier's "to bill" has the periapical and prophylaxis only
        with self.app.test_request_context():
            entry = next(e for e in notes_to_bill(self.conn, [self.sjdm], self.pid) if e["kind"] == "note" and e["id"] == v["id"])
        self.assertEqual(entry["services"], "Xray - Periapical, Oral prophylaxis (Mild)")
        self.assertEqual(entry["estimate"], 110000)
        admin = self.login("admin")
        admin.post(f"/staff/patients/{self.pid}/visit-note/{v['id']}/bill", data={"action": "create"})
        inv = self.q("SELECT * FROM invoices WHERE patient_id = ? ORDER BY id DESC", (self.pid,))
        self.assertEqual(self.conn.scalar("SELECT COUNT(*) FROM invoices WHERE patient_id = ?", (self.pid,)), invs + 1)
        self.assertEqual(inv["total_cents"], 110000)
        # the progress note links to the X-ray record
        notes = admin.get(f"/staff/patients/{self.pid}?tab=notes").data.decode()
        self.assertIn(f"X-ray {x['number']}", notes)
        # cancelling the visit voids the unpaid X-ray
        admin.post(f"/staff/patients/{self.pid}/visit-notes/{v['id']}/cancel", data={"reason": "wrong patient"})
        self.assertEqual(self.q("SELECT status FROM xrays WHERE id = ?", (x["id"],))["status"], "void")


class TestProgressNotePrice(Base):
    """Changing a saved progress note's price changes its bill, as long as the bill has no payment."""
    _post = TestVisitNote._post

    def setUp(self):
        self.doc = self.q("SELECT id FROM users WHERE email = 'dentist.sjdm@demo.dentalhaven.test'")["id"]
        self.pid = self.q("SELECT patient_id AS id FROM patient_assignments WHERE dentist_id = ? LIMIT 1", (self.doc,))["id"]
        self.sjdm = self.branch("sjdm")

    def test_change_price_until_paid(self):
        from app.util import now_str
        admin = self.login("admin")
        self._post(admin, signature="", recall_date="", line_service_id=[""], line_desc=["Pasta (demo price test)"], line_tooth=["16"],
                   line_qty=[""], line_price=["1000"], line_disc=[""], bill_disc="")
        v = self.q("SELECT * FROM visit_notes WHERE patient_id = ? AND status = 'saved' ORDER BY id DESC", (self.pid,))
        pr = self.q("SELECT * FROM procedures WHERE visit_note_id = ?", (v["id"],))
        self.assertIn(f'id="epr{pr["id"]}"', admin.get(f"/staff/patients/{self.pid}?tab=notes").data.decode())
        admin.post(f"/staff/patients/{self.pid}/procedures/{pr['id']}", data={"action": "edit", "description": pr["description"], "tooth": "16",
                                                                             "performed_at": pr["performed_at"], "price": "1500", "price_was": "1000.00"})
        inv = self.q("SELECT * FROM invoices WHERE id = ?", (v["invoice_id"],))
        self.assertEqual(inv["total_cents"], 150000)
        # once paid, the price stays
        self.conn.insert("payments", {"invoice_id": inv["id"], "branch_id": self.sjdm, "kind": "payment", "amount_cents": 50000, "method": "cash",
                                      "received_at": now_str(), "status": "valid", "created_at": now_str()})
        r = admin.post(f"/staff/patients/{self.pid}/procedures/{pr['id']}", data={"action": "edit", "description": pr["description"], "tooth": "16",
                                                                                 "performed_at": pr["performed_at"], "price": "900", "price_was": "1500.00"},
                       follow_redirects=True)
        self.assertIn("already has a payment", r.data.decode())
        self.assertEqual(self.q("SELECT total_cents FROM invoices WHERE id = ?", (inv["id"],))["total_cents"], 150000)

    def test_change_branch(self):
        from app.util import now_str
        admin = self.login("admin")
        self._post(admin, signature="", recall_date="", line_service_id=[""], line_desc=["Pasta (demo branch test)"], line_tooth=["16"],
                   line_qty=[""], line_price=["1000"], line_disc=[""], bill_disc="")
        v = self.q("SELECT * FROM visit_notes WHERE patient_id = ? AND status = 'saved' ORDER BY id DESC", (self.pid,))
        pr = self.q("SELECT * FROM procedures WHERE visit_note_id = ?", (v["id"],))
        self.assertIn("Change branch", admin.get(f"/staff/patients/{self.pid}?tab=notes").data.decode())
        mal = self.branch("malolos")
        admin.post(f"/staff/patients/{self.pid}/procedures/branch", data={"ids": [pr["id"]], "vids": [v["id"]], "branch_id": mal})
        self.assertEqual(self.q("SELECT branch_id FROM procedures WHERE id = ?", (pr["id"],))["branch_id"], mal)
        self.assertEqual(self.q("SELECT branch_id FROM visit_notes WHERE id = ?", (v["id"],))["branch_id"], mal)
        self.assertEqual(self.q("SELECT branch_id FROM invoices WHERE id = ?", (v["invoice_id"],))["branch_id"], mal)
        # with a payment, the bill stays where the money was received
        self.conn.insert("payments", {"invoice_id": v["invoice_id"], "branch_id": mal, "kind": "payment", "amount_cents": 1000, "method": "cash",
                                      "received_at": now_str(), "status": "valid", "created_at": now_str()})
        admin.post(f"/staff/patients/{self.pid}/procedures/branch", data={"ids": [pr["id"]], "branch_id": self.sjdm})
        self.assertEqual(self.q("SELECT branch_id FROM procedures WHERE id = ?", (pr["id"],))["branch_id"], self.sjdm)
        self.assertEqual(self.q("SELECT branch_id FROM visit_notes WHERE id = ?", (v["id"],))["branch_id"], self.sjdm)
        self.assertEqual(self.q("SELECT branch_id FROM invoices WHERE id = ?", (v["invoice_id"],))["branch_id"], mal)
        # someone not at the target branch can't move it there
        r = self.login("dentist.sjdm").post(f"/staff/patients/{self.pid}/procedures/branch", data={"ids": [pr["id"]], "branch_id": mal})
        self.assertIn(r.status_code, (302, 403))
        self.assertEqual(self.q("SELECT branch_id FROM procedures WHERE id = ?", (pr["id"],))["branch_id"], self.sjdm)

    def test_moving_procedure_date_moves_the_visit(self):
        from datetime import date, timedelta
        admin = self.login("admin")
        t = date.today()
        self._post(admin, signature="", recall_date="", visit_date=t.isoformat(), line_service_id=[""], line_desc=["Consultation (date test)"],
                   line_tooth=[""], line_qty=[""], line_price=["650"], line_disc=[""], bill_disc="")
        v = self.q("SELECT * FROM visit_notes WHERE patient_id = ? AND status = 'saved' ORDER BY id DESC", (self.pid,))
        pr = self.q("SELECT * FROM procedures WHERE visit_note_id = ?", (v["id"],))
        earlier = (t - timedelta(days=2)).isoformat()
        admin.post(f"/staff/patients/{self.pid}/procedures/{pr['id']}", data={"action": "edit", "description": pr["description"], "tooth": "",
                                                                             "performed_at": earlier})
        self.assertEqual(self.q("SELECT visit_date FROM visit_notes WHERE id = ?", (v["id"],))["visit_date"], earlier)
        self.assertEqual(self.q("SELECT performed_at FROM procedures WHERE id = ?", (pr["id"],))["performed_at"][:10], earlier)

    def test_deleted_procedures_leave_no_visit_in_my_cases(self):
        from datetime import date, timedelta
        admin = self.login("admin")
        t = date.today()
        self._post(admin, signature="", recall_date="", body="", visit_date=t.isoformat(), line_service_id=[""], line_desc=["Consultation (orphan test)"],
                   line_tooth=[""], line_qty=[""], line_price=["650"], line_disc=[""], bill_disc="")
        v = self.q("SELECT * FROM visit_notes WHERE patient_id = ? AND status = 'saved' ORDER BY id DESC", (self.pid,))
        pr = self.q("SELECT * FROM procedures WHERE visit_note_id = ?", (v["id"],))
        admin.post(f"/staff/patients/{self.pid}/procedures/{pr['id']}", data={"action": "delete"})
        from app.views.cases import build_cases
        with self.app.test_request_context():
            cases = [c for c in build_cases(self.conn, self.doc) if c["patient_id"] == self.pid]
        self.assertFalse(any(t.isoformat() in (c.get("last") or "") and c["category"] == "General / other" and c["n"] == 1 and not c.get("billed")
                             for c in cases))


class TestUnpricedNoteWaitsForBill(Base):
    setUp = TestVisitNote.setUp
    _post = TestVisitNote._post

    def test_billing_staff_note_without_price_waits_for_bill(self):
        from app.util import today
        from app.views.patients import notes_to_bill
        admin = self.login("admin")
        self._post(admin, visit_date=today().isoformat(), recall_date="", line_service_id=[""], line_desc=["Braces removal upper and lower (demo)"],
                   line_tooth=[""], line_qty=[""], line_price=[""], line_disc=[""], bill_disc="")
        v = self.q("SELECT * FROM visit_notes WHERE patient_id = ? AND status = 'saved' ORDER BY id DESC", (self.pid,))
        self.assertIsNone(v["invoice_id"])
        self.assertEqual(v["create_bill"], 1)
        with self.app.app_context():
            waiting = notes_to_bill(self.conn, [self.sjdm], self.pid)
        self.assertTrue(any(w.get("id") == v["id"] and w["kind"] == "note" for w in waiting))


class TestVisitNotePesoDiscount(Base):
    setUp = TestVisitNote.setUp
    _post = TestVisitNote._post

    def test_bill_discount_as_peso_amount(self):
        admin = self.login("admin")
        self.assertEqual(self._post(admin, bill_disc="500", bill_disc_kind="peso").status_code, 302)
        v = self.q("SELECT * FROM visit_notes WHERE patient_id = ? AND status = 'saved' ORDER BY id DESC", (self.pid,))
        self.assertEqual((v["bill_discount_bp"], v["bill_discount_cents"]), (0, 50000))
        inv = self.q("SELECT * FROM invoices WHERE id = ?", (v["invoice_id"],))
        # 810 + 1,000 = 1,810 less ₱500 = 1,310
        self.assertEqual((inv["subtotal_cents"], inv["discount_cents"], inv["total_cents"]), (181000, 50000, 131000))

    def test_peso_discount_never_above_the_total(self):
        admin = self.login("admin")
        self._post(admin, bill_disc="99999", bill_disc_kind="peso")
        v = self.q("SELECT * FROM visit_notes WHERE patient_id = ? AND status = 'saved' ORDER BY id DESC", (self.pid,))
        self.assertEqual(self.q("SELECT total_cents FROM invoices WHERE id = ?", (v["invoice_id"],))["total_cents"], 0)


class TestCashierNote(Base):
    setUp = TestVisitNote.setUp
    _post = TestVisitNote._post

    def test_note_from_progress_note_reaches_the_bill_and_payment(self):
        admin = self.login("admin")
        self._post(admin, cashier_note="Patient pays the rest on Nov 20 (demo)")
        v = self.q("SELECT * FROM visit_notes WHERE patient_id = ? AND status = 'saved' ORDER BY id DESC", (self.pid,))
        inv = v["invoice_id"]
        self.assertEqual(self.q("SELECT cashier_note FROM invoices WHERE id = ?", (inv,))["cashier_note"], "Patient pays the rest on Nov 20 (demo)")
        page = admin.get(f"/staff/patients/{self.pid}?tab=billing").data.decode()
        self.assertIn("📌 Patient pays the rest on Nov 20 (demo)", page)
        self.assertIn("data-staff-note", page)                       # in the payment dialog, staff-only fold
        admin.post(f"/staff/invoices/{inv}/cashier-note", data={"cashier_note": "Check senior ID (demo)"})
        self.assertIn("Check senior ID (demo)", admin.get(f"/staff/invoices/{inv}").data.decode())
        self.assertEqual(self.login("dentist.malolos").post(f"/staff/invoices/{inv}/cashier-note", data={"cashier_note": "x"}).status_code, 403)


class TestPriceSetToZero(Base):
    setUp = TestVisitNote.setUp
    _post = TestVisitNote._post

    def test_price_changed_to_zero_stays_zero_when_billing(self):
        self.conn.execute("INSERT INTO fee_schedule (name, unit, price_cents, category, active) VALUES ('BRACES REMOVAL (DEMO)', '', 432100, 'Other', 1)")
        admin = self.login("admin")
        self._post(admin, signature="", recall_date="", line_service_id=[""], line_desc=["BRACES REMOVAL (DEMO)"], line_tooth=[""],
                   line_qty=[""], line_price=["4321"], line_disc=[""], bill_disc="", create_bill="")
        v = self.q("SELECT * FROM visit_notes WHERE patient_id = ? AND status = 'saved' ORDER BY id DESC", (self.pid,))
        self.assertIsNone(v["invoice_id"])
        pr = self.q("SELECT * FROM procedures WHERE visit_note_id = ?", (v["id"],))
        admin.post(f"/staff/patients/{self.pid}/procedures/{pr['id']}", data={"action": "edit", "description": pr["description"], "tooth": "",
                                                                             "performed_at": pr["performed_at"], "price": "0", "price_was": "4321.00"})
        page = admin.get(f"/staff/patients/{self.pid}?tab=billing").data.decode()
        self.assertNotIn("₱4,321.00", page)
        admin.post(f"/staff/patients/{self.pid}/visit-note/{v['id']}/bill")
        inv = self.q("SELECT * FROM invoices WHERE id = (SELECT invoice_id FROM visit_notes WHERE id = ?)", (v["id"],))
        self.assertEqual((inv["total_cents"], inv["status"]), (0, "issued"))       # free, not a draft "price to set"

    def test_unpriced_line_still_takes_the_fee_schedule_price(self):
        self.conn.execute("INSERT INTO fee_schedule (name, unit, price_cents, category, active) VALUES ('CONSULT (DEMO)', '', 65000, 'Other', 1)")
        admin = self.login("admin")
        self._post(admin, signature="", recall_date="", line_service_id=[""], line_desc=["CONSULT (DEMO)"], line_tooth=[""],
                   line_qty=[""], line_price=[""], line_disc=[""], bill_disc="", create_bill="")
        v = self.q("SELECT * FROM visit_notes WHERE patient_id = ? AND status = 'saved' ORDER BY id DESC", (self.pid,))
        admin.post(f"/staff/patients/{self.pid}/visit-note/{v['id']}/bill")
        inv = self.q("SELECT * FROM invoices WHERE id = (SELECT invoice_id FROM visit_notes WHERE id = ?)", (v["id"],))
        self.assertEqual(inv["total_cents"], 65000)


class TestZeroTypedOnNote(Base):
    setUp = TestVisitNote.setUp
    _post = TestVisitNote._post

    def test_zero_typed_when_writing_the_note(self):
        self.conn.execute("INSERT INTO fee_schedule (name, unit, price_cents, category, active) VALUES ('BRACES REMOVAL TYPED (DEMO)', '', 432100, 'Other', 1)")
        self.conn.execute("INSERT INTO fee_schedule (name, unit, price_cents, category, active) VALUES ('NO PRICE YET (DEMO)', '', 0, 'Other', 1)")
        admin = self.login("admin")
        self._post(admin, signature="", recall_date="", line_service_id=[""], line_desc=["BRACES REMOVAL TYPED (DEMO)"], line_tooth=[""],
                   line_qty=[""], line_price=["0.00"], line_disc=[""], bill_disc="", create_bill="")
        v = self.q("SELECT * FROM visit_notes WHERE patient_id = ? AND status = 'saved' ORDER BY id DESC", (self.pid,))
        self.assertNotIn("₱4,321.00", admin.get(f"/staff/patients/{self.pid}?tab=billing").data.decode())
        admin.post(f"/staff/patients/{self.pid}/visit-note/{v['id']}/bill")
        inv = self.q("SELECT * FROM invoices WHERE id = (SELECT invoice_id FROM visit_notes WHERE id = ?)", (v["id"],))
        self.assertEqual((inv["total_cents"], inv["status"]), (0, "issued"))
        # a service with no list price and 0.00 still waits for the cashier to price it
        self._post(admin, signature="", recall_date="", line_service_id=[""], line_desc=["NO PRICE YET (DEMO)"], line_tooth=[""],
                   line_qty=[""], line_price=["0.00"], line_disc=[""], bill_disc="")
        v2 = self.q("SELECT * FROM visit_notes WHERE patient_id = ? AND status = 'saved' ORDER BY id DESC", (self.pid,))
        inv2 = self.q("SELECT status FROM invoices WHERE id = ?", (v2["invoice_id"],)) if v2["invoice_id"] else None
        self.assertTrue(inv2 is None or inv2["status"] == "draft")      # waits for a price, isn't issued at ₱0


class TestRenameAndRepriceProcedure(Base):
    """Renaming a procedure (Replacement → Rebracket) and changing its price in one save updates its own bill line (same tooth)."""
    _post = TestVisitNote._post
    setUp = TestProgressNotePrice.setUp

    def test_rename_and_price_same_tooth(self):
        admin = self.login("admin")
        self._post(admin, signature="", recall_date="", line_service_id=["", ""], line_desc=["Replacement (demo)", "Replacement (demo)"],
                   line_tooth=["44", "45"], line_qty=["", ""], line_price=["300", "300"], line_disc=["", ""], bill_disc="")
        v = self.q("SELECT * FROM visit_notes WHERE patient_id = ? AND status = 'saved' ORDER BY id DESC", (self.pid,))
        pr = self.q("SELECT * FROM procedures WHERE visit_note_id = ? AND tooth = '45'", (v["id"],))
        r = admin.post(f"/staff/patients/{self.pid}/procedures/{pr['id']}", data={
            "action": "edit", "description": "Rebracket (demo)", "tooth": "45", "performed_at": pr["performed_at"], "price": "200",
            "price_was": "300.00"}, follow_redirects=True)
        self.assertNotIn("wasn't found", r.data.decode())
        lines = {ln["tooth"]: ln for ln in self.conn.all("SELECT * FROM invoice_items WHERE invoice_id = ?", (v["invoice_id"],))}
        self.assertEqual((lines["45"]["description"], lines["45"]["amount_cents"]), ("Rebracket (demo)", 20000))
        self.assertEqual((lines["44"]["description"], lines["44"]["amount_cents"]), ("Replacement (demo)", 30000))
        self.assertEqual(self.q("SELECT total_cents FROM invoices WHERE id = ?", (v["invoice_id"],))["total_cents"], 50000)
        page = admin.get(f"/staff/patients/{self.pid}?tab=notes").data.decode()
        self.assertIn(f'id="epr{pr["id"]}" name="price" value="200.00"', page)


class TestAddNoteToProgressRow(Base):
    """The dentist adds notes later to an existing progress-note row (same date and dentist)."""
    setUp = TestProgressNotePrice.setUp

    def test_note_joins_the_row(self):
        d = self.login("dentist.malolos")
        me = self.q("SELECT name FROM users WHERE email LIKE 'dentist.malolos%'")["name"]
        self.conn.insert("procedures", {"patient_id": self.pid, "description": "Braces removal (demo)", "performed_by":
                                        self.q("SELECT id FROM users WHERE email LIKE 'dentist.malolos%'")["id"],
                                        "performed_at": "2023-06-15", "created_at": "2023-06-15 10:00:00"})
        page = d.get(f"/staff/patients/{self.pid}?tab=notes").data.decode()
        self.assertIn("+ Add note", page)
        d.post(f"/staff/patients/{self.pid}/notes", data={"body": "Retainer advised (demo note 7731)", "visit_date": "2023-06-15",
                                                           "visit_dentist": me})
        n = self.q("SELECT * FROM clinical_notes WHERE body LIKE '%7731%'")
        self.assertEqual((n["visit_date"], n["visit_dentist"]), ("2023-06-15", me))
        page = d.get(f"/staff/patients/{self.pid}?tab=notes").data.decode()
        row = page.split("Braces removal (demo)")[0].rsplit("<tr>", 1)[1] + page.split("Braces removal (demo)")[1].split("</tr>")[0]
        self.assertIn("demo note 7731", row)
        self.assertIn("Note added", row)


class TestVisitNoteLabCase(Base):
    setUp = TestVisitNote.setUp
    _post = TestVisitNote._post

    def test_lab_case_from_progress_note_is_sent_and_linked(self):
        from app.billing import lab_hold
        lab = self.q("SELECT id FROM laboratories WHERE active = 1 LIMIT 1")["id"]
        ctype = self.q("SELECT name FROM lab_case_types ORDER BY sort_order, id LIMIT 1")
        if not ctype:
            from app.views.labs import case_types
            ctype = {"name": case_types(self.conn)[0]}
        admin = self.login("admin")
        page = admin.get(f"/staff/patients/{self.pid}?tab=notes").data.decode()
        self.assertIn("+ Add lab case", page)
        # missing case type: back to a draft that keeps the lab case
        self._post(admin, visit_date="2025-06-05", lab_add="1", lab_lab_id=str(lab), lab_case_type="", lab_teeth="35")
        d = self.q("SELECT * FROM visit_notes WHERE patient_id = ? AND status = 'draft' ORDER BY id DESC", (self.pid,))
        self.assertIn('"teeth": "35"', d["lab_json"])
        self._post(admin, visit_date="2025-06-05", draft_id=str(d["id"]), lab_add="1", lab_lab_id=str(lab), lab_case_type=ctype["name"],
                   lab_units="2", lab_teeth="35, 46", lab_shade="A2", lab_install_on="2025-06-20", lab_instructions="Demo instructions",
                   lab_for="Rebracket - Ordinary|35, 46")
        v = self.q("SELECT * FROM visit_notes WHERE id = ?", (d["id"],))
        self.assertEqual(v["status"], "saved")
        case = self.q("SELECT * FROM lab_cases WHERE id = ?", (v["lab_case_id"],))
        self.assertEqual((case["status"], case["units"], case["teeth"], case["install_on"], case["patient_id"]),
                         ("sent", 2, "35, 46", "2025-06-20", self.pid))
        self.assertTrue(v["invoice_id"])
        item = self.q("SELECT * FROM invoice_items WHERE invoice_id = ? AND lab_case_id = ?", (v["invoice_id"], case["id"]))
        self.assertEqual(item["description"], "Rebracket - Ordinary")
        self.assertIn(item["id"], lab_hold(self.conn, v["invoice_id"]))      # commission waits for installation

    def test_no_lab_case_without_lab_permission(self):
        lab = self.q("SELECT id FROM laboratories WHERE active = 1 LIMIT 1")["id"]
        front = self.login("reception.sjdm")
        n = self.conn.scalar("SELECT COUNT(*) FROM lab_cases")
        self._post(front, visit_date="2025-06-06", lab_add="1", lab_lab_id=str(lab), lab_case_type="Crown")
        self.assertEqual(self.conn.scalar("SELECT COUNT(*) FROM lab_cases"), n)


class TestVisitNoteRecalls(TestVisitNote):
    def test_several_recalls_each_make_a_followup(self):
        admin = self.login("admin")
        self.conn.execute("UPDATE appointments SET status = 'cancelled' WHERE patient_id = ?", (self.pid,))
        self.assertIn("+ Add another recall", admin.get(f"/staff/patients/{self.pid}?tab=notes").data.decode())
        r = self._post(admin, visit_date="2025-06-11", create_bill="", recall_date=["2025-12-11", "2025-07-11", ""],
                       recall_reason=["Cleaning", "Crown check", ""])
        self.assertEqual(r.status_code, 302)
        v = self.q("SELECT * FROM visit_notes WHERE patient_id = ? AND status = 'saved' AND visit_date = '2025-06-11'", (self.pid,))
        self.assertEqual((v["recall_date"], v["recall_reason"]), ("2025-07-11", "Crown check"))      # the earliest first
        fus = self.conn.all(f"SELECT title, substr(due_at, 1, 10) AS d, status FROM follow_ups WHERE id IN ({v['recall_followup_ids']}) ORDER BY due_at")
        self.assertEqual([(f["title"], f["d"]) for f in fus], [("Recall: Crown check", "2025-07-11"), ("Recall: Cleaning", "2025-12-11")])
        page = admin.get(f"/staff/patients/{self.pid}?tab=notes").data.decode()
        self.assertIn("Recall Jul 11, 2025 · Crown check", page)
        self.assertIn("Recall Dec 11, 2025 · Cleaning", page)
        # a recall before the visit is refused
        self._post(admin, visit_date="2025-06-12", create_bill="", recall_date=["2025-09-12", "2025-05-01"], recall_reason=["Cleaning", "Crown check"])
        self.assertIsNone(self.q("SELECT id FROM visit_notes WHERE patient_id = ? AND status = 'saved' AND visit_date = '2025-06-12'", (self.pid,)))
        # cancelling the visit cancels both recalls
        admin.post(f"/staff/patients/{self.pid}/visit-notes/{v['id']}/cancel", data={"reason": "Wrong patient"})
        self.assertEqual({f["status"] for f in self.conn.all(f"SELECT status FROM follow_ups WHERE id IN ({v['recall_followup_ids']})")}, {"cancelled"})
