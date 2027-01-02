"""Absences and leave taken per employee, for a period (Employees list, HR and super admin only).

Absence: a Monday–Saturday workday that isn't a holiday or a "Clinic closed" day on the clinic calendar (for all
branches or the employee's branch), up to yesterday (today isn't over yet), with no worked record (time in
and out), no excused record and no approved leave, counted from the employee's first time record (there is no hire
date). Dentists work by schedule, so their absences aren't counted. Leave taken: approved leave days in the period
(Sundays not counted; a half day counts 0.5)."""
from __future__ import annotations

from datetime import date, timedelta

from .payroll import COUNTED
from .util import parse_date, today


def _days(a: date, b: date):
    d = a
    while d <= b:
        yield d
        d += timedelta(days=1)


def summary(conn, emp_ids: list[int], start: date, end: date) -> dict[int, dict]:
    if not emp_ids:
        return {}
    marks = ",".join("?" * len(emp_ids))
    last = min(end, today() - timedelta(days=1))
    holidays = {h["day"] for h in conn.all("SELECT day FROM holidays WHERE day BETWEEN ? AND ?", (start.isoformat(), end.isoformat()))}
    closed: dict = {}                    # branch_id (None = all branches) -> closed days from the clinic calendar
    for ev in conn.all("SELECT starts_on, ends_on, branch_id FROM clinic_events WHERE kind = 'closure' AND deleted_at IS NULL "
                       "AND starts_on <= ? AND ends_on >= ?", (end.isoformat(), start.isoformat())):
        a, b = parse_date(ev["starts_on"]), parse_date(ev["ends_on"])
        if a and b:
            closed.setdefault(ev["branch_id"], set()).update(d.isoformat() for d in _days(max(a, start), min(b, end)))
    home = {r["id"]: r["primary_branch_id"] for r in conn.all(f"SELECT id, primary_branch_id FROM employees WHERE id IN ({marks})", emp_ids)}
    first = {r["employee_id"]: r["d"] for r in conn.all(f"SELECT employee_id, MIN(work_date) AS d FROM time_records WHERE employee_id IN ({marks}) "
                                                          "GROUP BY employee_id", emp_ids)}
    present: dict[int, set] = {}
    worked: dict[int, set] = {}
    lates: dict[int, int] = {}
    late_min: dict[int, int] = {}
    late_dates: dict[int, list] = {}
    for r in conn.all(f"SELECT employee_id, work_date, time_in, time_out, status, late_minutes FROM time_records WHERE employee_id IN ({marks}) "
                      "AND work_date BETWEEN ? AND ?", [*emp_ids, start.isoformat(), end.isoformat()]):
        if (r["time_in"] and r["time_out"] and r["status"] in COUNTED) or r["status"] == "excused":
            present.setdefault(r["employee_id"], set()).add(r["work_date"])
        if r["time_in"] and r["status"] in COUNTED:
            worked.setdefault(r["employee_id"], set()).add(r["work_date"])
        if r["late_minutes"]:
            lates[r["employee_id"]] = lates.get(r["employee_id"], 0) + 1
            late_min[r["employee_id"]] = late_min.get(r["employee_id"], 0) + int(r["late_minutes"])
            late_dates.setdefault(r["employee_id"], []).append((r["work_date"], int(r["late_minutes"])))
    leave_days: dict[int, float] = {}
    leave_count: dict[int, int] = {}
    on_leave: dict[int, set] = {}
    by_type: dict[int, dict] = {}
    for l in conn.all(f"SELECT employee_id, leave_type, start_date, end_date, half_day FROM leave_requests WHERE status = 'approved' AND employee_id IN ({marks}) "
                      "AND start_date <= ? AND end_date >= ?", [*emp_ids, end.isoformat(), start.isoformat()]):
        a, b = max(parse_date(l["start_date"]), start), min(parse_date(l["end_date"]), end)
        n = 0.0
        for d in _days(a, b):
            if d.weekday() != 6:
                n += 0.5 if l["half_day"] else 1
                on_leave.setdefault(l["employee_id"], set()).add(d.isoformat())
        leave_days[l["employee_id"]] = leave_days.get(l["employee_id"], 0) + n
        t = by_type.setdefault(l["employee_id"], {})
        t[l["leave_type"] or "Other"] = t.get(l["leave_type"] or "Other", 0) + n
        leave_count[l["employee_id"]] = leave_count.get(l["employee_id"], 0) + 1
    dentists = {r["id"] for r in conn.all(f"SELECT e.id FROM employees e LEFT JOIN users u ON u.id = e.user_id WHERE e.id IN ({marks}) "
                                          "AND (u.role = 'dentist' OR lower(e.position) LIKE '%dentist%')", emp_ids)}
    out = {}
    for eid in emp_ids:
        absent, dates = None, []
        if eid not in dentists and eid in first and first[eid] <= last.isoformat():
            a = max(start, parse_date(first[eid]))
            shut = closed.get(None, set()) | closed.get(home.get(eid), set())
            dates = [d.isoformat() for d in _days(a, last) if d.weekday() != 6 and d.isoformat() not in holidays and d.isoformat() not in shut
                     and d.isoformat() not in present.get(eid, set()) and d.isoformat() not in on_leave.get(eid, set())]
            absent = len(dates)
        out[eid] = {"absent": absent, "absent_dates": dates, "leave_days": leave_days.get(eid, 0), "leave_count": leave_count.get(eid, 0),
                    "leave_by_type": by_type.get(eid, {}), "present": len(worked.get(eid, set())), "lates": lates.get(eid, 0),
                    "late_minutes": late_min.get(eid, 0), "late_dates": sorted(late_dates.get(eid, [])),
                    "dentist": eid in dentists}
    return out


def period(key: str | None, start_s: str | None = None, end_s: str | None = None) -> tuple[str, date, date, str]:
    t = today()
    if key == "custom":
        a, b = parse_date(start_s), parse_date(end_s)
        if a and b and a <= b:
            return "custom", a, b, f"{a.strftime('%b %d, %Y')} – {b.strftime('%b %d, %Y')}"
    if key == "this_month":
        return "this_month", t.replace(day=1), t, t.strftime("%B %Y")
    if key == "last_month":
        e = t.replace(day=1) - timedelta(days=1)
        return "last_month", e.replace(day=1), e, e.strftime("%B %Y")
    if key == "last_year":
        return "last_year", date(t.year - 1, 1, 1), date(t.year - 1, 12, 31), str(t.year - 1)
    return "this_year", date(t.year, 1, 1), t, str(t.year)
