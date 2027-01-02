from test_app import Base


class TestRecallDue(Base):
    def _patient(self, last, mal):
        from app.util import now_str
        return self.conn.insert("patients", {"chart_no": "RD-" + last, "first_name": "Recall", "last_name": last, "preferred_branch_id": mal, "created_at": now_str()})

    def _visit(self, pid, mal, day, svc):
        from app.util import now_str
        self.conn.insert("procedures", {"patient_id": pid, "branch_id": mal, "service_id": svc, "status": "completed", "description": "Oral prophylaxis",
                                        "performed_at": day + " 10:00", "created_at": now_str()})

    def test_lists_lapsed_patients_and_makes_recall_followups(self):
        from app.util import now_str, today
        from datetime import timedelta
        mal = self.branch("malolos")
        svc = self.q("SELECT id FROM services LIMIT 1")["id"]
        old = (today() - timedelta(days=400)).isoformat()
        recent = (today() - timedelta(days=100)).isoformat()
        lapsed, seen, booked, has_fu, optout = (self._patient(n, mal) for n in ("Lapsedone", "Recentone", "Bookedone", "Followone", "Optoutone"))
        for pid in (lapsed, booked, has_fu, optout):
            self._visit(pid, mal, old, svc)
        self._visit(seen, mal, recent, svc)
        self.conn.insert("appointments", {"branch_id": mal, "patient_id": booked, "service_id": svc, "start_at": (today() + timedelta(days=5)).isoformat() + " 10:00",
                                          "end_at": (today() + timedelta(days=5)).isoformat() + " 10:30", "status": "confirmed", "source": "phone", "created_at": now_str()})
        self.conn.insert("follow_ups", {"branch_id": mal, "patient_id": has_fu, "kind": "other", "title": "x", "due_at": now_str(), "status": "open", "created_at": now_str()})
        self.conn.execute("UPDATE patients SET opt_out_all = 1 WHERE id = ?", (optout,))
        r = self.login("reception.malolos")
        page = r.get("/staff/followups/recall-due?months=6").data.decode()
        self.assertIn("Lapsedone", page)
        for name in ("Recentone", "Bookedone", "Followone", "Optoutone"):
            self.assertNotIn(name, page)
        self.assertIn("Due for recall", r.get("/staff/followups").data.decode())
        self.assertIn("Recentone", r.get("/staff/followups/recall-due?months=3").data.decode())   # seen 100 days ago: over 3 months
        r.post("/staff/followups/recall-due", data={"months": 6, "ids": [lapsed, seen]})       # seen is not on the 6-month list: ignored
        fus = self.conn.all("SELECT patient_id, kind, branch_id FROM follow_ups WHERE patient_id IN (?, ?) AND status = 'open'", (lapsed, seen))
        self.assertEqual([(f["patient_id"], f["kind"], f["branch_id"]) for f in fus], [(lapsed, "recall", mal)])
        self.assertNotIn("Lapsedone", r.get("/staff/followups/recall-due?months=6").data.decode())   # has a follow-up now
        # dentists see only their own patients; roles without follow-ups can't open it
        self.assertNotIn("Lapsedone", self.login("dentist.malolos").get("/staff/followups/recall-due").data.decode())
        hr = self.q("SELECT email FROM users WHERE role = 'hr' LIMIT 1")
        if hr:
            self.assertEqual(self.login(hr["email"].split("@")[0]).get("/staff/followups/recall-due").status_code, 403)
