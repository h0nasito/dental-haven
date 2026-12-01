from test_app import Base

SIG = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="


class TestConsentForms(Base):
    def setUp(self):
        super().setUp()
        self.mal = self.branch("malolos")
        self.pid = self.q("SELECT id FROM patients WHERE preferred_branch_id = ? AND birth_date < '2000-01-01' LIMIT 1", (self.mal,))["id"]
        self.form = self.q("SELECT * FROM consent_templates WHERE code = 'extraction'")
        self.dentist = self.q("SELECT id FROM users WHERE email LIKE 'dentist.malolos%'")["id"]

    def _sign(self, client, **kw):
        data = {"form": self.form["id"], "dentist_id": self.dentist, "procedure": "Removal of tooth (demo 5521)", "teeth": "38",
                "site": "Lower right (demo 5521)", "anesthesia": "Local anesthesia (injection)",
                "signed_by_name": "Demo Signer", "understood": "1", "signature": SIG}
        data.update(kw)
        return client.post(f"/staff/patients/{self.pid}/consents/new", data=data, follow_redirects=True)

    def test_drafts_need_a_dentists_approval(self):
        self.assertEqual(self.conn.scalar("SELECT COUNT(*) FROM consent_templates WHERE active = 1"), 13)
        self.assertIsNone(self.form["approved_at"])
        r = self.login("reception.malolos")
        before = self.conn.scalar("SELECT COUNT(*) FROM patient_consents")
        self._sign(r)
        self.assertEqual(self.conn.scalar("SELECT COUNT(*) FROM patient_consents"), before)
        self.assertIn("not approved yet", r.get(f"/staff/patients/{self.pid}?tab=consents").data.decode())
        # a receptionist can't approve
        self.assertEqual(r.post(f"/staff/admin/consent-forms/{self.form['id']}", data={"action": "approve"}).status_code, 403)
        d = self.login("dentist.malolos")
        d.post(f"/staff/admin/consent-forms/{self.form['id']}", data={"action": "approve"})
        self.assertIsNotNone(self.q("SELECT approved_at FROM consent_templates WHERE id = ?", (self.form["id"],))["approved_at"])

    def test_sign_view_and_void(self):
        self.conn.execute("UPDATE consent_templates SET approved_at = '2026-11-26 10:00:00', approved_by = ?", (self.dentist,))
        r = self.login("reception.malolos")
        page = self._sign(r, understood="").data.decode()
        self.assertIn("tick that they read", page)
        page = self._sign(r).data.decode()
        c = self.q("SELECT * FROM patient_consents WHERE patient_id = ? AND template_id = ? ORDER BY id DESC", (self.pid, self.form["id"]))
        self.assertIn("demo 5521", c["body"])
        self.assertNotIn("{patient}", c["body"])
        self.assertIn("Demo Signer", page)
        self.assertEqual(r.get(f"/staff/consents/{c['id']}/signature").status_code, 200)
        self.assertIn("surgical site: Lower right (demo 5521)", c["body"])
        self.assertIn("Anesthesia chosen: Local anesthesia (injection)", c["body"])
        # editing the wording keeps the signed copy as it was and clears the approval
        a = self.login("admin")
        a.post(f"/staff/admin/consent-forms/{self.form['id']}", data={"title": self.form["title"], "body": "Changed wording {patient}", "active": "1"})
        self.assertIsNone(self.q("SELECT approved_at FROM consent_templates WHERE id = ?", (self.form["id"],))["approved_at"])
        self.assertIn("demo 5521", self.q("SELECT body FROM patient_consents WHERE id = ?", (c["id"],))["body"])
        self.assertEqual(r.post(f"/staff/consents/{c['id']}/void", data={"reason": "x"}).status_code, 403)
        a.post(f"/staff/consents/{c['id']}/void", data={"reason": "Wrong procedure"})
        self.assertEqual(self.q("SELECT status FROM patient_consents WHERE id = ?", (c["id"],))["status"], "void")

    def test_ortho_uses_clinic_wording_with_address(self):
        from app.consent_ortho import BODY
        t = self.q("SELECT * FROM consent_templates WHERE code = 'ortho'")
        self.assertEqual(t["body"], BODY)
        self.conn.execute("UPDATE consent_templates SET approved_at = '2026-11-26 10:00:00' WHERE id = ?", (t["id"],))
        self.conn.execute("UPDATE patients SET address = '12 Demo St., Sample City' WHERE id = ?", (self.pid,))
        self._sign(self.login("reception.malolos"), form=t["id"], procedure="")
        c = self.q("SELECT body FROM patient_consents WHERE patient_id = ? AND template_id = ? ORDER BY id DESC", (self.pid, t["id"]))
        self.assertIn("residing at 12 Demo St., Sample City, have read all the terms", c["body"])
        self.assertIn("Rebonded Ordinary Bracket: ₱200.00", c["body"])
        self.assertNotIn("{", c["body"])

    def test_old_approved_braces_draft_is_replaced(self):
        from app.consent import OLD_ORTHO_START, seed_drafts
        from app.consent_ortho import BODY
        t = self.q("SELECT * FROM consent_templates WHERE code = 'ortho'")
        self.conn.execute("DELETE FROM patient_consents WHERE template_id = ?", (t["id"],))
        self.conn.execute("UPDATE consent_templates SET title = 'Consent for orthodontic treatment (braces)', body = ?, "
                          "approved_at = '2026-11-26 10:00:00', updated_at = '2026-11-26 09:00:00' WHERE id = ?",
                          (OLD_ORTHO_START + " by {dentist}.", t["id"]))
        seed_drafts(self.conn, "2026-11-26 14:00:00")
        t = self.q("SELECT * FROM consent_templates WHERE id = ?", (t["id"],))
        self.assertEqual(t["body"], BODY)
        self.assertIsNone(t["approved_at"])

    def test_clinic_forms_replace_first_drafts(self):
        from app.consent import seed_drafts
        from app.consent_clinic import ENDO, EXTRACTION, FORMS
        ext = self.q("SELECT * FROM consent_templates WHERE code = 'extraction'")
        self.assertEqual(ext["body"], EXTRACTION)
        # an older install still holding my first root canal draft, approved and already signed once
        rct = self.q("SELECT * FROM consent_templates WHERE code = 'rct_prosth'")
        self.conn.execute("UPDATE consent_templates SET body = ?, approved_at = '2026-11-26 09:00:00' WHERE id = ?",
                          ("I, {patient}, {age}, consent to the following treatment by {dentist} at Dental Haven {branch}: x", rct["id"]))
        self.conn.insert("patient_consents", {"patient_id": self.pid, "template_id": rct["id"], "title": "old", "body": "old", "signed_by_name": "x",
                                              "signature_stored": "x.png", "signed_at": "2026-11-26 10:00:00", "status": "valid",
                                              "created_at": "2026-11-26 10:00:00"})
        self.conn.execute("DELETE FROM consent_templates WHERE code = 'denture_tryin'")
        seed_drafts(self.conn, "2026-11-27 17:00:00")
        old = self.q("SELECT * FROM consent_templates WHERE id = ?", (rct["id"],))
        self.assertEqual(old["active"], 0)
        new = self.q("SELECT * FROM consent_templates WHERE code = 'rct_prosth'")
        self.assertEqual((new["body"], new["approved_at"]), (ENDO, None))
        self.assertIsNotNone(self.q("SELECT id FROM consent_templates WHERE code = 'denture_tryin' AND active = 1"))
        self.assertEqual(len(FORMS), 11)

    def test_braces_draft_with_a_voided_copy_is_replaced(self):
        from app.consent import seed_drafts
        from app.consent_ortho import BODY, TITLE
        t = self.q("SELECT * FROM consent_templates WHERE code = 'ortho' AND active = 1")
        self.conn.execute("UPDATE consent_templates SET title = 'Consent for orthodontic treatment (braces)', body = 'Edited draft', "
                          "approved_at = '2026-11-26 09:00:00' WHERE id = ?", (t["id"],))
        self.conn.insert("patient_consents", {"patient_id": self.pid, "template_id": t["id"], "title": "old", "body": "old", "signed_by_name": "x",
                                              "signature_stored": "x.png", "signed_at": "2026-11-26 10:00:00", "status": "void",
                                              "created_at": "2026-11-26 10:00:00"})
        seed_drafts(self.conn, "2026-11-27 17:30:00")
        self.assertEqual(self.q("SELECT active FROM consent_templates WHERE id = ?", (t["id"],))["active"], 0)
        new = self.q("SELECT * FROM consent_templates WHERE code = 'ortho' AND active = 1")
        self.assertEqual((new["title"], new["body"], new["approved_at"]), (TITLE, BODY, None))
        seed_drafts(self.conn, "2026-11-27 17:31:00")       # runs again on the next start: nothing changes
        self.assertEqual(self.conn.scalar("SELECT COUNT(*) FROM consent_templates WHERE code = 'ortho'"), 1)

    def test_earlier_clinic_version_is_updated(self):
        from app.consent import seed_drafts
        from app.consent_clinic import ENDO, ENDO_V1
        from app.consent_ortho import BODY, BODY_V1
        self.assertIn("Oral Prophylaxis (Dental Cleaning)", BODY)
        self.assertIn("Consequences of Delay", ENDO)
        for code, v1 in (("ortho", BODY_V1), ("rct_prosth", ENDO_V1)):
            self.conn.execute("UPDATE consent_templates SET body = ?, approved_at = '2026-11-28 09:00:00' WHERE code = ? AND active = 1", (v1, code))
        self.conn.execute("UPDATE consent_templates SET body = 'Our own edit' WHERE code = 'prophylaxis'")
        seed_drafts(self.conn, "2026-11-29 17:00:00")
        o = self.q("SELECT * FROM consent_templates WHERE code = 'ortho' AND active = 1")
        e = self.q("SELECT * FROM consent_templates WHERE code = 'rct_prosth' AND active = 1")
        self.assertEqual((o["body"], o["approved_at"]), (BODY, None))
        self.assertEqual((e["body"], e["approved_at"]), (ENDO, None))
        self.assertEqual(self.q("SELECT body FROM consent_templates WHERE code = 'prophylaxis'")["body"], "Our own edit")  # edits are kept

    def test_refusal_form_with_ticks(self):
        t = self.q("SELECT * FROM consent_templates WHERE code = 'refusal'")
        self.assertIsNotNone(self.q("SELECT id FROM consent_templates WHERE code = 'tmj' AND active = 1"))
        self.conn.execute("UPDATE consent_templates SET approved_at = '2026-11-30 10:00:00' WHERE id = ?", (t["id"],))
        r = self.login("reception.malolos")
        page = r.get(f"/staff/patients/{self.pid}/consents/new?form={t['id']}").data.decode()
        self.assertIn("Refused: Oral surgery / extraction", page)
        self._sign(r, form=t["id"], x_surgery="1", d_surgery="#48 odontectomy (demo 8812)", x_r_money="1")
        c = self.q("SELECT body FROM patient_consents WHERE patient_id = ? AND template_id = ? ORDER BY id DESC", (self.pid, t["id"]))
        self.assertIn("• ☑ Oral Surgery / Extraction", c["body"])
        self.assertIn("• ☐ Diagnostic Radiographs", c["body"])
        self.assertIn("#48 odontectomy (demo 8812)", c["body"])
        self.assertIn("• ☑ Financial / Budgetary constraints", c["body"])
        self.assertNotIn("{", c["body"])
