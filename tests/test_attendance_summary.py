from datetime import date, timedelta

from test_app import Base


class TestAttendanceSummary(Base):
    def test_absences_and_leave(self):
        from app.attendance_summary import summary
        from app.util import now_str, today
        mal = self.branch("malolos")
        e = self.conn.insert("employees", {"full_name": "Absence Demo", "position": "Dental Assistant", "primary_branch_id": mal, "active": 1,
                                           "created_at": now_str()})
        doc = self.conn.insert("employees", {"full_name": "Dr. Absence Demo", "position": "Resident Dentist", "primary_branch_id": mal, "active": 1,
                                             "created_at": now_str()})
        # a fixed past week: Mon 2026-03-02 .. Sat 2026-03-07
        mon = date(2026, 3, 2)
        for i, st in ((0, "ok"), (1, "ok"), (2, None)):          # Mon, Tue worked; Wed nothing (absent)
            if st:
                self.conn.insert("time_records", {"employee_id": e, "branch_id": mal, "work_date": (mon + timedelta(days=i)).isoformat(),
                                                  "time_in": "08:00", "time_out": "17:00", "status": st, "created_at": now_str(),
                                                  "late_minutes": 75 if i == 1 else 0})
        self.conn.insert("time_records", {"employee_id": doc, "branch_id": mal, "work_date": mon.isoformat(), "time_in": "09:00", "time_out": "17:00",
                                          "status": "ok", "created_at": now_str()})
        # Thu: approved leave (half day), Fri-Sat: approved 2-day leave
        self.conn.insert("leave_requests", {"employee_id": e, "branch_id": mal, "leave_type": "vacation", "start_date": "2026-03-05", "end_date": "2026-03-05",
                                            "half_day": "am", "days": 0.5, "status": "approved", "created_at": now_str()})
        self.conn.insert("leave_requests", {"employee_id": e, "branch_id": mal, "leave_type": "sick", "start_date": "2026-03-06", "end_date": "2026-03-07",
                                            "days": 2, "status": "approved", "created_at": now_str()})
        self.conn.insert("leave_requests", {"employee_id": e, "branch_id": mal, "leave_type": "sick", "start_date": "2026-03-03", "end_date": "2026-03-03",
                                            "days": 1, "status": "pending", "created_at": now_str()})
        s = summary(self.conn, [e, doc], mon, mon + timedelta(days=6))
        self.assertEqual(s[e]["absent"], 1)                        # only Wednesday; leave days and Sunday not absences
        self.assertEqual((s[e]["leave_days"], s[e]["leave_count"]), (2.5, 2))
        self.assertIsNone(s[doc]["absent"])                        # dentists: not counted
        self.assertEqual(s[e]["absent_dates"], ["2026-03-04"])
        self.assertEqual(s[e]["leave_by_type"], {"vacation": 0.5, "sick": 2})
        self.assertEqual(s[e]["present"], 2)
        self.assertEqual((s[e]["lates"], s[e]["late_minutes"], s[e]["late_dates"]), (1, 75, [("2026-03-03", 75)]))
        # the page: HR and admin only
        a = self.login("admin")
        page = a.get("/staff/absences?period=custom&from=2026-03-01&to=2026-03-08").data.decode()
        self.assertIn("Absences &amp; leave", page)
        self.assertIn("Absence Demo", page)
        self.assertIn("Mar 4, 2026", page)
        self.assertIn("sick: 2", page)
        self.assertIn("1 h 15 min", page)
        self.assertIn("Mar 3, 2026 · 75 min", page)
        self.assertIn("Absence Demo", a.get("/staff/absences?period=custom&from=2026-03-01&to=2026-03-08&format=csv").data.decode())
        self.assertNotIn("Leave taken", a.get("/staff/employees").data.decode())          # not on the Employees list any more
        hr = self.q("SELECT email FROM users WHERE role = 'hr' OR access_role = 'hr' LIMIT 1")
        if hr:
            self.assertEqual(self.login(hr["email"].split("@")[0]).get("/staff/absences").status_code, 200)
        for who in ("reception.malolos", "staff.malolos", "dentist.malolos"):
            self.assertEqual(self.login(who).get("/staff/absences").status_code, 403)

    def test_clinic_closed_days_and_today_are_not_absences(self):
        from app.attendance_summary import summary
        from app.util import now_str, today
        mal, gui = self.branch("malolos"), self.branch("guiguinto")
        e = self.conn.insert("employees", {"full_name": "Closure Demo", "position": "Receptionist", "primary_branch_id": mal, "active": 1,
                                           "created_at": now_str()})
        self.conn.insert("time_records", {"employee_id": e, "branch_id": mal, "work_date": "2026-03-09", "time_in": "08:00", "time_out": "17:00",
                                          "status": "ok", "created_at": now_str()})
        for day, br in (("2026-03-10", None), ("2026-03-11", mal), ("2026-03-12", gui)):     # all branches, own branch, another branch
            self.conn.insert("clinic_events", {"title": "Clinic closed (test)", "kind": "closure", "starts_on": day, "ends_on": day,
                                               "branch_id": br, "created_at": now_str()})
        s = summary(self.conn, [e], date(2026, 3, 9), date(2026, 3, 14))[e]
        self.assertEqual(s["absent_dates"], ["2026-03-12", "2026-03-13", "2026-03-14"])
        # today isn't over: no time record yet today is not an absence
        t = self.conn.insert("employees", {"full_name": "Today Demo", "position": "Receptionist", "primary_branch_id": mal, "active": 1,
                                           "created_at": now_str()})
        y = today() - timedelta(days=1)
        self.conn.insert("time_records", {"employee_id": t, "branch_id": mal, "work_date": y.isoformat(), "time_in": "08:00", "time_out": "17:00",
                                          "status": "ok", "created_at": now_str()})
        self.assertEqual(summary(self.conn, [t], y, today())[t]["absent"], 0)
