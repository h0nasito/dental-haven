from datetime import date, timedelta

from test_app import Base


class TestClinicCalendar(Base):
    def test_events_holidays_and_birthdays(self):
        from app.util import now_str, today
        t = today()
        emp = self.q("SELECT id FROM employees WHERE active = 1 AND primary_branch_id = ? LIMIT 1", (self.branch("malolos"),))["id"]
        self.conn.execute("UPDATE employees SET birth_date = ? WHERE id = ?", (date(1990, t.month, min(t.day, 28)).isoformat(), emp))
        self.conn.execute("INSERT OR IGNORE INTO holidays (day, name, kind, created_at) VALUES (?, 'Demo holiday 7741', 'special', ?)",
                          ((t.replace(day=1)).isoformat(), now_str()))
        a = self.login("admin")
        a.post("/staff/clinic-calendar/events", data={"title": "Staff meeting (demo 5512)", "kind": "meeting", "starts_on": t.isoformat(),
                                                      "start_time": "17:00", "branch_id": self.branch("malolos")})
        ev = self.q("SELECT * FROM clinic_events WHERE title LIKE '%5512%'")
        self.assertEqual((ev["kind"], ev["start_time"]), ("meeting", "17:00"))
        page = a.get(f"/staff/clinic-calendar/?y={t.year}&m={t.month}").data.decode()
        for word in ("Staff meeting (demo 5512)", "Demo holiday 7741", "🎂"):
            self.assertIn(word, page)
        # everyone sees it, only managers can add; a Bocaue-only person doesn't see a Malolos-only event
        r = self.login("reception.malolos")
        self.assertIn("Staff meeting (demo 5512)", r.get(f"/staff/clinic-calendar/?y={t.year}&m={t.month}").data.decode())
        self.assertEqual(r.post("/staff/clinic-calendar/events", data={"title": "x", "starts_on": t.isoformat()}).status_code, 403)
        self.assertNotIn("demo 5512", self.login("reception.bocaue").get(f"/staff/clinic-calendar/?y={t.year}&m={t.month}").data.decode())
        self.assertIn("This week", a.get("/staff/").data.decode())
        a.post(f"/staff/clinic-calendar/events/{ev['id']}", data={"action": "delete"})
        self.assertIsNotNone(self.q("SELECT deleted_at FROM clinic_events WHERE id = ?", (ev["id"],))["deleted_at"])

    def test_birthday_saved_on_employee(self):
        emp = self.q("SELECT * FROM employees WHERE active = 1 AND primary_branch_id IS NOT NULL AND lab_id IS NULL LIMIT 1")
        a = self.login("admin")
        a.post(f"/staff/employees/{emp['id']}", data={"action": "details", "position": emp["position"], "primary_branch_id": emp["primary_branch_id"],
                                                     "employment_type": emp["employment_type"], "active": "1", "birth_date": "1991-03-14"})
        self.assertEqual(self.q("SELECT birth_date FROM employees WHERE id = ?", (emp["id"],))["birth_date"], "1991-03-14")
