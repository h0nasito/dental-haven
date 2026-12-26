from test_app import DOMAIN, Base


class TestFollowupResults(Base):
    def test_booked_needs_an_appointment_and_shows_in_results(self):
        from app.util import now_str
        mal = self.branch("malolos")
        pid = self.q("SELECT id FROM patients WHERE preferred_branch_id = ? LIMIT 1", (mal,))["id"]
        fu = self.conn.insert("follow_ups", {"branch_id": mal, "patient_id": pid, "kind": "no_show", "title": "Call to rebook (demo 6631)",
                                             "due_at": "2026-12-07 10:00", "status": "open", "created_at": "2026-12-07 09:00:00"})
        self.conn.execute("UPDATE appointments SET start_at = '2026-01-05 10:00', end_at = '2026-01-05 10:30' WHERE patient_id = ?", (pid,))   # earlier visits don't count
        r = self.login("reception.malolos")
        page = r.get(f"/staff/followups/{fu}").data.decode()
        self.assertIn("No visit booked yet", page)
        r.post(f"/staff/followups/{fu}", data={"action": "complete", "result": "booked", "outcome": "Called"})
        self.assertEqual(self.q("SELECT status FROM follow_ups WHERE id = ?", (fu,))["status"], "open")
        r.post(f"/staff/followups/{fu}", data={"action": "complete", "result": "callback", "outcome": "Will call back"})
        self.assertEqual(self.q("SELECT status FROM follow_ups WHERE id = ?", (fu,))["status"], "open")   # needs "try again in"
        # book a visit, then it can be marked booked
        svc = self.q("SELECT id FROM services LIMIT 1")["id"]
        appt = self.conn.insert("appointments", {"branch_id": mal, "patient_id": pid, "service_id": svc, "start_at": "2026-12-20 10:00",
                                                 "end_at": "2026-12-20 10:30", "status": "confirmed", "source": "phone", "created_at": now_str()})
        self.assertIn("Booked:", r.get(f"/staff/followups/{fu}").data.decode())
        r.post(f"/staff/followups/{fu}", data={"action": "complete", "result": "booked", "outcome": "Booked Dec 20"})
        self.assertEqual(self.q("SELECT status, result FROM follow_ups WHERE id = ?", (fu,))["status"], "done")
        page = r.get("/staff/followups/results?from=2000-01-01&to=2100-01-01").data.decode()
        booked = page.split("Followed up and booked")[1]
        self.assertIn("demo 6631", booked)
        self.assertIn(f"/staff/appointments/{appt}", booked)
