from datetime import timedelta

from test_app import Base


class TestFollowupAutoClose(Base):
    def _patient_appt(self, start, status="confirmed", created="2026-01-01 08:00"):
        mal = self.branch("malolos")
        pid = getattr(self, "_pid", None)
        if not pid:
            from app.util import now_str
            pid = self._pid = self.conn.insert("patients", {"first_name": "Autoclose", "last_name": f"Demo{self._testMethodName[-6:]}",
                                                            "preferred_branch_id": mal, "chart_no": f"AC-{self._testMethodName[-6:]}", "created_at": now_str()})
        sid = self.q("SELECT id FROM services LIMIT 1")["id"]
        self.conn.insert("appointments", {"patient_id": pid, "branch_id": mal, "service_id": sid, "start_at": start, "end_at": start[:11] + "23:00",
                                          "status": status, "source": "staff", "created_at": created})
        return mal, pid

    def _fu(self, mal, pid, kind, due, created):
        return self.conn.insert("follow_ups", {"branch_id": mal, "patient_id": pid, "kind": kind, "title": "Recall: Braces adjustment (demo)",
                                               "due_at": due, "status": "open", "created_at": created})

    def test_visit_booked_before_the_recall_closes_it(self):
        from app.util import today
        t = today()
        visit = (t + timedelta(days=3)).isoformat() + " 10:30"
        mal, pid = self._patient_appt(visit, created=(t - timedelta(days=40)).isoformat() + " 10:00")   # booked first
        fid = self._fu(mal, pid, "recall", (t - timedelta(days=2)).isoformat() + " 09:00",
                       (t - timedelta(days=40)).isoformat() + " 11:00")                                    # recall written later
        a = self.login("admin")
        page = a.get("/staff/queue?view=clinic").data.decode()
        self.assertNotIn(f"/followups/{fid}", page)
        f = self.q("SELECT * FROM follow_ups WHERE id = ?", (fid,))
        self.assertEqual((f["status"], f["result"]), ("done", "booked"))
        self.assertIn(visit[:10], f["outcome"])

    def test_far_earlier_or_cancelled_visit_does_not_close(self):
        from app.util import today
        t = today()
        mal, pid = self._patient_appt((t + timedelta(days=1)).isoformat() + " 09:00", created=(t - timedelta(days=1)).isoformat() + " 08:00")
        self._patient_appt((t + timedelta(days=170)).isoformat() + " 09:00", status="cancelled")
        far = self._fu(mal, pid, "recall", (t + timedelta(days=180)).isoformat() + " 09:00", (t - timedelta(days=1)).isoformat() + " 09:00")
        post = self._fu(mal, pid, "post_treatment", (t - timedelta(days=1)).isoformat() + " 09:00", (t - timedelta(days=2)).isoformat() + " 09:00")
        from app.views.leads import auto_close_booked
        with self.app.app_context():
            auto_close_booked(self.conn, pid)
        self.assertEqual(self.q("SELECT status FROM follow_ups WHERE id = ?", (far,))["status"], "open")    # 6-month recall stays
        self.assertEqual(self.q("SELECT status FROM follow_ups WHERE id = ?", (post,))["status"], "open")   # a check-up call stays
