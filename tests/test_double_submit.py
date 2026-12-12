from test_app import Base


class TestDoubleSubmit(Base):
    def test_same_form_code_saves_once(self):
        a = self.login("admin")
        data = {"title": "Double click demo 4417", "kind": "event", "starts_on": "2026-12-20", "_once": "a" * 32}
        a.post("/staff/clinic-calendar/events", data=data)
        r = a.post("/staff/clinic-calendar/events", data=data, follow_redirects=True, headers={"Referer": "http://localhost/staff/clinic-calendar/"})
        self.assertIn("Already saved", r.data.decode())
        self.assertEqual(self.conn.scalar("SELECT COUNT(*) FROM clinic_events WHERE title = 'Double click demo 4417'"), 1)
        a.post("/staff/clinic-calendar/events", data={**data, "_once": "b" * 32})      # a new click later is a new record
        self.assertEqual(self.conn.scalar("SELECT COUNT(*) FROM clinic_events WHERE title = 'Double click demo 4417'"), 2)
