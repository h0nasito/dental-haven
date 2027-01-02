"""Clinic pay rules: cutoffs, ₱1/min late, supervisor-approved overtime, holiday pay, 3-lates warning, staff access roles."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_app import PW, Base  # noqa: E402


class TestPayrollRules(Base):
    def _employee(self, name="Rules Test Assistant"):
        from app.util import now_str
        bid = self.branch("malolos")
        eid = self.conn.insert("employees", {"full_name": name, "position": "Dental assistant", "employment_type": "regular",
                                             "primary_branch_id": bid, "active": 1, "created_at": now_str()})
        self.conn.insert("compensation", {"employee_id": eid, "basis": "daily", "rate_cents": 70000, "effective_from": "2020-01-01",
                                          "created_at": now_str()})
        return eid, bid

    def _record(self, c, eid, bid, day, tin, tout):
        from app.util import now_str
        r = c.post("/staff/attendance/record", data={"employee_id": eid, "branch_id": bid, "work_date": day, "time_in": tin, "time_out": tout})
        self.assertEqual(r.status_code, 302)
        return self.q("SELECT * FROM time_records WHERE employee_id = ? AND work_date = ?", (eid, day))

    def test_staff_pay_holidays_overtime_and_lates(self):
        from app import settings
        settings.put("payroll.grace_minutes", 0, None, self.conn)
        admin = self.login("admin")
        eid, bid = self._employee()
        hours = self.q("SELECT open_time, close_time FROM branch_hours WHERE branch_id = ? AND weekday = 1", (bid,))
        self.assertEqual((hours["open_time"], hours["close_time"]), ("09:00", "18:00"))
        # holidays: 2025-04-02 special (worked), 2025-04-09 regular (worked), 2025-04-10 regular (not worked)
        admin.post("/staff/holidays", data={"action": "add", "day": "2025-04-02", "name": "Test special", "kind": "special"})
        admin.post("/staff/holidays", data={"action": "add", "day": "2025-04-09", "name": "Araw ng Kagitingan", "kind": "regular"})
        admin.post("/staff/holidays", data={"action": "add", "day": "2025-04-10", "name": "Test regular", "kind": "regular"})
        r1 = self._record(admin, eid, bid, "2025-04-01", "08:05", "18:00")   # staff hours 8-5: 5 min late, 60 min overtime
        self.assertEqual((r1["late_minutes"], r1["ot_minutes"], r1["ot_approved_minutes"]), (5, 60, 0))
        self._record(admin, eid, bid, "2025-04-02", "08:00", "17:00")
        self._record(admin, eid, bid, "2025-04-09", "08:00", "17:00")
        # overtime counts only once approved
        r = admin.post(f"/staff/attendance/{r1['id']}/overtime", data={"minutes": "90", "note": "x"})
        self.assertEqual(self.q("SELECT ot_approved_minutes FROM time_records WHERE id = ?", (r1["id"],))["ot_approved_minutes"], 0)  # > detected
        admin.post(f"/staff/attendance/{r1['id']}/overtime", data={"minutes": "60", "note": "Late patient"})
        self.assertEqual(self.q("SELECT ot_approved_minutes FROM time_records WHERE id = ?", (r1["id"],))["ot_approved_minutes"], 60)
        self.assertEqual(self.login("reception.malolos").post(f"/staff/attendance/{r1['id']}/overtime", data={"minutes": "0"}).status_code, 403)
        # cutoff defaults on the payroll page
        page = admin.get("/staff/payroll").data.decode()
        self.assertIn("Cutoffs are the 1st–15th and the 16th–end", page)
        r = admin.post("/staff/payroll", data={"start_date": "2025-04-01", "end_date": "2025-04-15", "branch_id": bid, "name": "Apr 1-15"})
        pid = int(r.headers["Location"].rsplit("/", 1)[1])
        line = self.q("SELECT * FROM payroll_lines WHERE period_id = ? AND employee_id = ?", (pid, eid))
        # basic 3 x 700; holiday: special +210, regular worked +700, regular unworked +700; OT 1h x 700/8 x 1.25 = 109.38; late 5 x ₱1
        self.assertEqual((line["basic_pay_cents"], line["holiday_pay_cents"], line["ot_minutes"], line["ot_pay_cents"], line["late_deduction_cents"]),
                         (210000, 161000, 60, 10938, 500))
        self.assertEqual(line["estimate_cents"], 210000 + 161000 + 10938 - 500)
        html = admin.get(f"/staff/payroll/{pid}").data.decode()
        for part in ("₱1,610.00", "₱109.38", "-₱5.00", "Night differential and statutory deductions"):
            self.assertIn(part, html)

    def test_no_holiday_pay_when_unticked(self):
        admin = self.login("admin")
        eid, bid = self._employee("No Holiday Pay (demo)")
        admin.post("/staff/holidays", data={"action": "add", "day": "2025-07-08", "name": "Test regular 2", "kind": "regular"})
        admin.post("/staff/holidays", data={"action": "add", "day": "2025-07-09", "name": "Test special 2", "kind": "special"})
        admin.post("/staff/holidays", data={"action": "add", "day": "2025-07-10", "name": "Test regular 3", "kind": "regular"})
        self._record(admin, eid, bid, "2025-07-08", "08:00", "17:00")
        self._record(admin, eid, bid, "2025-07-09", "08:00", "17:00")
        # untick on the employee page (the form posts the employee's details)
        e = self.q("SELECT * FROM employees WHERE id = ?", (eid,))
        r = admin.post(f"/staff/employees/{eid}", data={"action": "details", "position": e["position"], "employment_type": "regular",
                                                         "primary_branch_id": str(bid), "active": "1"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.q("SELECT holiday_pay FROM employees WHERE id = ?", (eid,))["holiday_pay"], 0)
        r = admin.post("/staff/payroll", data={"start_date": "2025-07-01", "end_date": "2025-07-15", "branch_id": bid, "name": "Jul 1-15 HP"})
        pid = int(r.headers["Location"].rsplit("/", 1)[1])
        line = self.q("SELECT * FROM payroll_lines WHERE period_id = ? AND employee_id = ?", (pid, eid))
        self.assertEqual((line["basic_pay_cents"], line["holiday_pay_cents"]), (140000, 0))   # 2 days, no holiday extra or unworked day
        # ticked again: double pay on the regular holiday, +30% on the special one, 1 day for the unworked regular holiday
        self.conn.execute("UPDATE employees SET holiday_pay = 1 WHERE id = ?", (eid,))
        from app.payroll import staff_daily_pay
        recs = self.conn.all("SELECT * FROM time_records WHERE employee_id = ?", (eid,))
        self.assertEqual(staff_daily_pay(self.conn, recs, 70000, "2025-07-01", "2025-07-15")["holiday_pay_cents"], 70000 + 21000 + 70000)
        self.assertIn("Holiday pay", admin.get(f"/staff/employees/{eid}").data.decode())

    def test_third_late_in_a_month_warns(self):
        admin = self.login("admin")
        eid, bid = self._employee("Often Late (demo)")
        for day in ("2025-06-02", "2025-06-03"):
            self._record(admin, eid, bid, day, "09:10", "18:00")
        self.assertIsNone(self.q("SELECT id FROM late_warnings WHERE employee_id = ?", (eid,)))
        self._record(admin, eid, bid, "2025-06-04", "09:02", "18:00")
        w = self.q("SELECT * FROM late_warnings WHERE employee_id = ?", (eid,))
        self.assertEqual((w["month"], w["late_count"]), ("2025-06", 3))
        admin_id = self.q("SELECT id FROM users WHERE email = 'admin@demo.dentalhaven.test'")["id"]
        self.assertTrue(self.q("SELECT id FROM notifications WHERE user_id = ? AND title LIKE 'Late warning: Often Late%'", (admin_id,)))
        self._record(admin, eid, bid, "2025-06-05", "09:30", "18:00")   # 4th late: no second warning
        self.assertEqual(self.conn.scalar("SELECT COUNT(*) FROM late_warnings WHERE employee_id = ?", (eid,)), 1)
        self.assertIn("Late warnings", admin.get("/staff/attendance").data.decode())

    def test_staff_access_roles(self):
        admin = self.login("admin")
        bid = self.branch("bocaue")
        for role, email in (("hr", "hr.test@demo.dentalhaven.test"), ("cashier", "cashier.test@demo.dentalhaven.test"),
                            ("supervisor", "sup.test@demo.dentalhaven.test")):
            r = admin.post("/staff/admin/users/new", data={"name": f"{role} tester", "email": email, "role": role, "branches": str(bid),
                                                         "is_employee": "1", "position": {"hr": "HR", "cashier": "Cashier", "supervisor": "Supervisor"}[role]})
            self.assertEqual(r.status_code, 200)
            u = self.q("SELECT * FROM users WHERE email = ?", (email,))
            self.assertEqual((u["role"], u["access_role"]), ("staff", role))
            self.conn.execute("UPDATE users SET must_change_password = 0, password_hash = (SELECT password_hash FROM users WHERE email = "
                              "'admin@demo.dentalhaven.test') WHERE id = ?", (u["id"],))
        def client(email):
            c = self.app.test_client()
            c.post("/staff/login", data={"email": email, "password": PW})
            return c
        hr, cashier, sup = (client(e) for e in ("hr.test@demo.dentalhaven.test", "cashier.test@demo.dentalhaven.test", "sup.test@demo.dentalhaven.test"))
        self.assertEqual(hr.get("/staff/payroll").status_code, 200)
        self.assertEqual(cashier.get("/staff/payroll").status_code, 403)
        self.assertEqual(cashier.get("/staff/invoices").status_code, 200)
        self.assertIn("Staff – Cashier", cashier.get("/staff/invoices").data.decode())
        self.assertIn("Overtime to approve", sup.get("/staff/attendance").data.decode())
        roles_page = admin.get("/staff/admin/roles").data.decode()
        for label in ("Staff – HR", "Staff – Supervisor", "Staff – Cashier", "Staff – Receptionist"):
            self.assertIn(label, roles_page)

    def test_positions_and_only_super_admin_assigns_roles(self):
        admin = self.login("admin")
        r = admin.post("/staff/admin/users/new", data={"name": "Tech Tester", "email": "tech.tester@demo.dentalhaven.test", "role": "technician",
                                                     "branches": str(self.branch("malolos")), "is_employee": "1", "position": "Technician"})
        self.assertEqual(r.status_code, 200)
        u = self.q("SELECT * FROM users WHERE email = 'tech.tester@demo.dentalhaven.test'")
        self.assertEqual((u["role"], u["access_role"]), ("staff", "technician"))
        emp = self.q("SELECT * FROM employees WHERE user_id = ?", (u["id"],))
        self.assertEqual(emp["position"], "Technician")
        form = admin.get("/staff/admin/users/new").data.decode()
        for pos in ("Receptionist", "Cashier", "Technician", "Staff", "Dentist", "HR", "Supervisor"):
            self.assertIn(f"<option >{pos}</option>", form.replace("<option>", "<option >"))
        # HR (attendance.manage) can change the position but can't open users or role access
        self.conn.execute("UPDATE users SET access_role = 'hr', must_change_password = 0, password_hash = (SELECT password_hash FROM users "
                          "WHERE email = 'admin@demo.dentalhaven.test') WHERE id = ?", (u["id"],))
        hr = self.app.test_client()
        hr.post("/staff/login", data={"email": "tech.tester@demo.dentalhaven.test", "password": PW})
        self.assertEqual(hr.get("/staff/admin/users/new").status_code, 403)
        self.assertEqual(hr.get("/staff/admin/roles").status_code, 403)
        self.assertEqual(hr.post(f"/staff/admin/users/{u['id']}", data={"role": "super_admin"}).status_code, 403)
        hr.post(f"/staff/employees/{emp['id']}", data={"action": "details", "position": "Supervisor", "employment_type": "regular",
                                                       "primary_branch_id": self.branch("malolos"), "active": "1"})
        self.assertEqual(self.q("SELECT position FROM employees WHERE id = ?", (emp["id"],))["position"], "Supervisor")
        self.assertEqual(self.q("SELECT access_role FROM users WHERE id = ?", (u["id"],))["access_role"], "hr")  # position doesn't change access
        hr.post(f"/staff/employees/{emp['id']}", data={"action": "details", "position": "Chief", "employment_type": "regular",
                                                       "primary_branch_id": self.branch("malolos"), "active": "1"})
        self.assertEqual(self.q("SELECT position FROM employees WHERE id = ?", (emp["id"],))["position"], "Supervisor")  # not in the list


class TestStaffHours(TestPayrollRules):
    """Staff hours 8:00-17:00: late from 8:01, overtime after 17:00 (+30 min for a short lunch), only if eligible."""

    def test_late_from_801_and_overtime_after_5(self):
        admin = self.login("admin")
        eid, bid = self._employee("Staff Hours (demo)")
        r = self._record(admin, eid, bid, "2025-07-01", "08:01", "17:45")
        self.assertEqual((r["late_minutes"], r["ot_minutes"]), (1, 30))   # 45 min -> one 30-min block
        r = self._record(admin, eid, bid, "2025-07-04", "08:00", "17:25")
        self.assertEqual(r["ot_minutes"], 0)                               # under 30 min is not counted
        r = self._record(admin, eid, bid, "2025-07-07", "08:00", "18:10")
        self.assertEqual(r["ot_minutes"], 60)                              # 70 min -> 60
        r = self._record(admin, eid, bid, "2025-07-02", "08:00", "17:00")
        self.assertEqual((r["late_minutes"], r["ot_minutes"], r["status"]), (0, 0, "ok"))
        r = self._record(admin, eid, bid, "2025-07-03", "08:30", "18:00")   # late and overtime are counted separately
        self.assertEqual((r["late_minutes"], r["ot_minutes"]), (30, 60))

    def test_short_lunch_adds_30_minutes(self):
        admin = self.login("admin")
        eid, bid = self._employee("Short Lunch (demo)")
        r = self._record(admin, eid, bid, "2025-07-08", "08:00", "17:20")
        admin.post(f"/staff/attendance/{r['id']}/overtime", data={"action": "short_lunch", "short_lunch": "1"})
        r = self.q("SELECT * FROM time_records WHERE id = ?", (r["id"],))
        self.assertEqual((r["short_lunch"], r["ot_minutes"]), (1, 30))
        admin.post(f"/staff/attendance/{r['id']}/overtime", data={"minutes": "30", "note": "Worked through lunch"})
        self.assertEqual(self.q("SELECT ot_approved_minutes FROM time_records WHERE id = ?", (r["id"],))["ot_approved_minutes"], 30)

    def test_not_eligible_gets_no_overtime(self):
        admin = self.login("admin")
        eid, bid = self._employee("Commission Staff (demo)")
        self.conn.execute("UPDATE employees SET ot_eligible = 0 WHERE id = ?", (eid,))
        r = self._record(admin, eid, bid, "2025-07-15", "08:00", "19:00")
        self.assertEqual((r["late_minutes"], r["ot_minutes"]), (0, 0))
        admin.post(f"/staff/attendance/{r['id']}/overtime", data={"action": "short_lunch", "short_lunch": "1"})
        self.assertEqual(self.q("SELECT short_lunch FROM time_records WHERE id = ?", (r["id"],))["short_lunch"], 0)

    def test_dentists_late_from_branch_opening_no_overtime(self):
        from app.attendance_rules import day_metrics
        d = self.q("SELECT e.id, e.primary_branch_id FROM employees e JOIN users u ON u.id = e.user_id WHERE u.role = 'dentist' LIMIT 1")
        if not d:
            self.skipTest("no dentist employee in the demo data")
        late, ot = day_metrics(self.conn, {"employee_id": d["id"], "branch_id": d["primary_branch_id"], "work_date": "2025-07-01",
                                           "time_in": "09:10", "time_out": "19:00"})
        self.assertEqual((late, ot), (10, 0))


class TestEmployeeSearch(Base):
    def test_search_box(self):
        from app.util import now_str
        self.conn.insert("employees", {"full_name": "Searchable Zyxwv (demo)", "position": "Dental assistant", "primary_branch_id": self.branch("malolos"),
                                       "active": 1, "created_at": now_str()})
        c = self.login("admin")
        page = c.get("/staff/employees").data.decode()
        self.assertIn("Search employees", page)
        self.assertIn("Searchable Zyxwv", page)
        hit = c.get("/staff/employees?q=zyxwv").data.decode()
        self.assertIn("Searchable Zyxwv", hit)
        self.assertIn("1 employee found", hit)
        miss = c.get("/staff/employees?q=nobody-qqq").data.decode()
        self.assertNotIn("Searchable Zyxwv", miss)
        self.assertIn("No employees match", miss)
        self.assertIn("Searchable Zyxwv", c.get("/staff/employees?q=assistant malolos").data.decode())


class TestExcusedDayCounts(Base):
    def test_excused_day_is_paid_and_late_still_counts(self):
        from app.payroll import staff_daily_pay
        recs = [{"work_date": "2025-07-07", "time_in": "08:20", "time_out": "17:00", "status": "excused", "late_minutes": 20,
                 "ot_approved_minutes": 0},
                {"work_date": "2025-07-08", "time_in": "08:00", "time_out": "17:00", "status": "ok", "late_minutes": 0, "ot_approved_minutes": 0},
                {"work_date": "2025-07-09", "time_in": None, "time_out": None, "status": "excused", "late_minutes": 0,    # e.g. on leave
                 "ot_approved_minutes": 0}]
        r = staff_daily_pay(self.conn, recs, 70000, "2025-07-07", "2025-07-09", holiday_pay=False)
        self.assertEqual(r["basic_pay_cents"], 140000)          # two worked days, the excused one included
        self.assertEqual(r["late_minutes"], 20)                 # late is late, even on an excused day


class TestMonthlySalary(Base):
    def test_half_per_cutoff_less_absences(self):
        from app.payroll import staff_monthly_pay
        # Nov 2–7 2026 is Mon–Sat: worked Mon–Thu, absent Fri, on leave Sat (excused without times)
        recs = [{"work_date": f"2026-11-0{d}", "time_in": "08:00", "time_out": "17:00", "status": "ok", "late_minutes": 0,
                 "ot_approved_minutes": 0} for d in (2, 3, 4, 5)]
        recs.append({"work_date": "2026-11-07", "time_in": None, "time_out": None, "status": "excused", "late_minutes": 0, "ot_approved_minutes": 0})
        r = staff_monthly_pay(self.conn, recs, 2000000, "2026-11-02", "2026-11-07", holiday_pay=False)
        daily = 2000000 * 12 / 313
        self.assertEqual(r["absent_days"], 1)                                      # Friday only; Sunday isn't a workday
        self.assertEqual(r["basic_pay_cents"], round(1000000 - daily))             # ₱10,000 less one day (₱766.77)
        # Friday marked "Clinic closed" on the clinic calendar (own branch): no absence, no deduction
        from app.util import now_str
        mal, gui = self.branch("malolos"), self.branch("guiguinto")
        ev = self.conn.insert("clinic_events", {"title": "Closed (test)", "kind": "closure", "starts_on": "2026-11-06", "ends_on": "2026-11-06",
                                                "branch_id": mal, "created_at": now_str()})
        r = staff_monthly_pay(self.conn, recs, 2000000, "2026-11-02", "2026-11-07", holiday_pay=False, branch_id=mal)
        self.assertEqual((r["absent_days"], r["basic_pay_cents"]), (0, 1000000))
        r = staff_monthly_pay(self.conn, recs, 2000000, "2026-11-02", "2026-11-07", holiday_pay=False, branch_id=gui)   # another branch's closure
        self.assertEqual(r["absent_days"], 1)
        self.conn.execute("UPDATE clinic_events SET branch_id = NULL WHERE id = ?", (ev,))                              # all branches
        self.assertEqual(staff_monthly_pay(self.conn, recs, 2000000, "2026-11-02", "2026-11-07", holiday_pay=False, branch_id=gui)["absent_days"], 0)

    def test_compensation_without_amount_refused(self):
        from app.util import now_str
        eid = self.conn.insert("employees", {"full_name": "Demo Monthly", "position": "HR", "employment_type": "regular",
                                             "primary_branch_id": self.branch("malolos"), "active": 1, "created_at": now_str()})
        a = self.login("admin")
        a.post(f"/staff/employees/{eid}", data={"action": "compensation", "basis": "daily", "rate": "", "effective_from": "2026-11-11"})
        self.assertEqual(self.conn.scalar("SELECT COUNT(*) FROM compensation WHERE employee_id = ?", (eid,)), 0)
        a.post(f"/staff/employees/{eid}", data={"action": "compensation", "basis": "daily", "rate": "690", "effective_from": "2027-05-06"})
        self.assertEqual(self.conn.scalar("SELECT COUNT(*) FROM compensation WHERE employee_id = ?", (eid,)), 0)   # far-future date
        a.post(f"/staff/employees/{eid}", data={"action": "compensation", "basis": "daily", "rate": "690", "effective_from": "2026-11-07"})
        cid = self.conn.scalar("SELECT id FROM compensation WHERE employee_id = ?", (eid,))
        a.post(f"/staff/employees/{eid}", data={"action": "compensation_remove", "comp_id": str(cid)})
        self.assertEqual(self.conn.scalar("SELECT COUNT(*) FROM compensation WHERE employee_id = ?", (eid,)), 0)


class TestFixedSalary(Base):
    def test_fixed_monthly_salary_ignores_time_clock(self):
        from app.util import now_str
        bid = self.branch("malolos")
        eid = self.conn.insert("employees", {"full_name": "Demo Home Based", "position": "HR", "employment_type": "regular",
                                             "primary_branch_id": bid, "active": 1, "created_at": now_str()})
        a = self.login("admin")
        a.post(f"/staff/employees/{eid}", data={"action": "compensation", "basis": "monthly", "rate": "20000", "effective_from": "2025-06-01"})
        e = self.q("SELECT * FROM employees WHERE id = ?", (eid,))
        a.post(f"/staff/employees/{eid}", data={"action": "details", "position": "HR", "employment_type": "regular", "primary_branch_id": bid,
                                                "active": "1", "fixed_pay": "1"})
        self.assertEqual(self.q("SELECT fixed_pay FROM employees WHERE id = ?", (eid,))["fixed_pay"], 1)
        r = a.post("/staff/payroll", data={"start_date": "2025-07-01", "end_date": "2025-07-15", "branch_id": bid, "name": "Jul 1-15 fixed"})
        pid = int(r.headers["Location"].rsplit("/", 1)[1])
        line = self.q("SELECT * FROM payroll_lines WHERE period_id = ? AND employee_id = ?", (pid, eid))
        self.assertEqual((line["basic_pay_cents"], line["estimate_cents"]), (1000000, 1000000))   # ₱10,000 with no time records


class TestEmptyPaySettingSkipped(Base):
    def test_entry_without_amount_is_ignored(self):
        from app.payroll import current_compensation
        from app.util import now_str
        eid = self.conn.insert("employees", {"full_name": "Demo Rate Fix", "position": "Staff", "employment_type": "regular",
                                             "primary_branch_id": self.branch("malolos"), "active": 1, "created_at": now_str()})
        from datetime import timedelta
        from app.util import today
        t = today()
        days = [(t - timedelta(days=30)).isoformat(), (t - timedelta(days=26)).isoformat(), (t + timedelta(days=20)).isoformat()]
        for rate, day in zip((69000, None, 60000), days):     # dates around today, so "from a future date" stays true
            self.conn.insert("compensation", {"employee_id": eid, "basis": "daily", "rate_cents": rate, "effective_from": day, "created_at": now_str()})
        self.assertEqual(current_compensation(self.conn, eid, (t - timedelta(days=20)).isoformat())["rate_cents"], 69000)
        page = self.login("admin").get(f"/staff/employees/{eid}").data.decode()
        self.assertIn("no amount · ignored", page)
        self.assertIn("from a future date", page)


class TestPayrollNetTotal(Base):
    def test_total_net_shown(self):
        from app.util import now_str
        bid = self.branch("malolos")
        eid = self.conn.insert("employees", {"full_name": "Demo Net Total", "position": "HR", "employment_type": "regular",
                                             "primary_branch_id": bid, "active": 1, "fixed_pay": 1, "created_at": now_str()})
        self.conn.insert("compensation", {"employee_id": eid, "basis": "monthly", "rate_cents": 2000000, "effective_from": "2025-01-01",
                                          "created_at": now_str()})
        a = self.login("admin")
        r = a.post("/staff/payroll", data={"start_date": "2025-08-01", "end_date": "2025-08-15", "branch_id": bid, "name": "Aug 1-15 total"})
        pid = int(r.headers["Location"].rsplit("/", 1)[1])
        page = a.get(f"/staff/payroll/{pid}").data.decode()
        self.assertIn("Total net pay to prepare", page)
        self.assertIn("₱10,000.00", page)


class TestNetSalaryCsv(Base):
    def test_name_and_salary_csv(self):
        from app.util import now_str
        bid = self.branch("malolos")
        eid = self.conn.insert("employees", {"full_name": "Demo Csv Person", "position": "HR", "employment_type": "regular",
                                             "primary_branch_id": bid, "active": 1, "fixed_pay": 1, "created_at": now_str()})
        self.conn.insert("compensation", {"employee_id": eid, "basis": "monthly", "rate_cents": 2000000, "effective_from": "2025-01-01",
                                          "created_at": now_str()})
        a = self.login("admin")
        r = a.post("/staff/payroll", data={"start_date": "2025-09-01", "end_date": "2025-09-15", "branch_id": bid, "name": "Sep 1-15 csv"})
        pid = int(r.headers["Location"].rsplit("/", 1)[1])
        resp = a.get(f"/staff/payroll/{pid}/net-salaries.csv")
        body = resp.data.decode("utf-8-sig")
        self.assertEqual(resp.mimetype, "text/csv")
        self.assertTrue(body.startswith("Name,Salary"))
        self.assertIn("Demo Csv Person,10000.00", body)
        self.assertIn("TOTAL,", body)


class TestExcusedLateStillDeducted(Base):
    def test_excusing_keeps_late_minutes(self):
        from app.util import now_str
        bid = self.branch("malolos")
        eid = self.conn.insert("employees", {"full_name": "Demo Late Excused", "position": "Staff", "employment_type": "regular",
                                             "primary_branch_id": bid, "active": 1, "created_at": now_str()})
        rid = self.conn.insert("time_records", {"employee_id": eid, "branch_id": bid, "work_date": "2026-11-05", "time_in": "08:18",
                                                "time_out": "18:00", "status": "exception", "exception_note": "late 18 min vs 08:00",
                                                "created_at": now_str()})
        from app.attendance_rules import refresh_record
        refresh_record(self.conn, rid)
        before = self.q("SELECT late_minutes FROM time_records WHERE id = ?", (rid,))["late_minutes"]
        self.assertGreater(before, 0)
        self.login("admin").post(f"/staff/attendance/{rid}/correct", data={"action": "excuse", "reason": "Late (demo)"})
        r = self.q("SELECT status, late_minutes FROM time_records WHERE id = ?", (rid,))
        self.assertEqual((r["status"], r["late_minutes"]), ("excused", before))
