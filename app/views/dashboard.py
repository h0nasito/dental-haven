"""Role-appropriate dashboards, the receptionist work queue and the branch switcher."""
from __future__ import annotations

from datetime import timedelta

from flask import Blueprint, abort, g, redirect, render_template, request, url_for

from ..auth import login_required, require
from ..db import get_db
from ..permissions import branch_filter
from ..util import now, now_str, to_int, today
from .common import followup_scope

bp = Blueprint("dash", __name__, url_prefix="/staff")


@bp.route("/")
@require("dashboard.view")
def home():
    conn = get_db()
    user = g.user
    t = today()
    d0, d1 = t.isoformat(), (t + timedelta(days=1)).isoformat()
    d7 = (t + timedelta(days=8)).isoformat()
    bf, bp_ = branch_filter(user, "a.branch_id")
    appt_scope, appt_params = bf, bp_
    if user.own_schedule_only:
        appt_scope, appt_params = "a.dentist_id = ?", [user.id]
    data = {}
    if user.can("appointments.view"):
        data["today_appts"] = conn.all(
            "SELECT a.*, p.first_name, p.last_name, p.alert_flag, s.name AS service, u.name AS dentist, b.name AS branch "
            "FROM appointments a JOIN patients p ON p.id = a.patient_id JOIN services s ON s.id = a.service_id "
            "LEFT JOIN users u ON u.id = a.dentist_id JOIN branches b ON b.id = a.branch_id "
            f"WHERE a.start_at >= ? AND a.start_at < ? AND {appt_scope} ORDER BY a.start_at", [d0, d1, *appt_params])
        data["upcoming_count"] = conn.scalar(
            f"SELECT COUNT(*) FROM appointments a WHERE a.start_at >= ? AND a.start_at < ? "
            f"AND a.status IN ('requested','confirmed') AND {appt_scope}", [d1, d7, *appt_params])
    if user.can("bookings.manage") or user.can("bookings.view"):
        rf, rp = branch_filter(user, "branch_id")
        data["pending_requests"] = conn.scalar(f"SELECT COUNT(*) FROM booking_requests WHERE status='pending' AND {rf}", rp)
    if user.can("leads.view"):
        lf, lp = branch_filter(user, "branch_id")
        since = (t - timedelta(days=30)).isoformat()
        data["new_leads"] = conn.scalar(f"SELECT COUNT(*) FROM leads WHERE status='new' AND spam = 0 AND ({lf} OR branch_id IS NULL)", lp)
        total30 = conn.scalar(f"SELECT COUNT(*) FROM leads WHERE spam = 0 AND created_at >= ? AND ({lf} OR branch_id IS NULL)", [since, *lp])
        conv30 = conn.scalar(f"SELECT COUNT(*) FROM leads WHERE spam = 0 AND created_at >= ? AND status IN ('booked','converted') "
                             f"AND ({lf} OR branch_id IS NULL)", [since, *lp])
        data["leads30"] = total30
        data["conversion"] = round(100 * conv30 / total30) if total30 else None
    if user.can("followups.view"):
        fq, fp = followup_scope(user)
        from .leads import auto_close_booked
        auto_close_booked(conn)
        data["overdue"] = conn.scalar(f"SELECT COUNT(*) FROM follow_ups f WHERE f.status='open' AND f.due_at < ? AND {fq}",
                                      [now_str(), *fp])
        data["due_today"] = conn.scalar(
            f"SELECT COUNT(*) FROM follow_ups f WHERE f.status='open' AND f.due_at >= ? AND f.due_at < ? AND {fq}",
            [now_str(), d1, *fp])
    if user.can("reports.sales"):
        month_start = t.replace(day=1).isoformat()
        rows = []
        for b in conn.all("SELECT id, name FROM branches WHERE active=1 ORDER BY sort_order"):
            if b["id"] not in user.scope_branch_ids:
                continue
            sales = conn.scalar("SELECT COALESCE(SUM(total_cents),0) FROM invoices WHERE status='issued' AND branch_id=? "
                                "AND issued_at >= ? AND issued_at <= ?", (b["id"], month_start, d0))
            from ..billing import collections
            coll = collections(conn, [b["id"]], month_start, d0)["net"]
            rows.append({"branch": b["name"], "sales": sales, "collections": coll})
        data["sales_rows"] = rows
        data["sales_max"] = max([max(r["sales"], r["collections"]) for r in rows] + [1])
    if user.can("reports.operations"):
        vf, vp = branch_filter(user, "a.branch_id")
        since = (t - timedelta(days=30)).isoformat()
        data["visits30"] = conn.scalar(f"SELECT COUNT(*) FROM appointments a WHERE a.status='completed' AND a.start_at >= ? AND {vf}", [since, *vp])
        data["noshow30"] = conn.scalar(f"SELECT COUNT(*) FROM appointments a WHERE a.status='no_show' AND a.start_at >= ? AND {vf}", [since, *vp])
        data["top_services"] = conn.all(
            f"SELECT s.name, COUNT(*) AS n FROM appointments a JOIN services s ON s.id = a.service_id "
            f"WHERE a.status='completed' AND a.start_at >= ? AND {vf} GROUP BY s.name ORDER BY n DESC LIMIT 5", [since, *vp])
    if user.can("attendance.manage") or user.can("payroll.prepare"):
        af, ap = branch_filter(user, "branch_id")
        data["att_exceptions"] = conn.scalar(f"SELECT COUNT(*) FROM time_records WHERE status='exception' AND {af}", ap)
        data["payroll_open"] = conn.all("SELECT * FROM payroll_periods WHERE status IN ('draft','submitted') ORDER BY start_date DESC LIMIT 3")
    if user.can("reportcards.review"):
        if user.role == "dentist":
            data["reviews"] = conn.scalar("SELECT COUNT(*) FROM report_cards WHERE status='pending_review' AND reviewer_id=?", (user.id,))
        else:
            rf, rp = branch_filter(user, "branch_id")
            data["reviews"] = conn.scalar(f"SELECT COUNT(*) FROM report_cards WHERE status='pending_review' AND {rf}", rp)
    if user.can("calendar.birthdays") and user.can("patients.view"):
        data["birthdays"] = birthdays_this_week(conn, user)
    if user.can("dashboard.balances"):
        bf2, bp2 = branch_filter(user, "i.branch_id")
        data["balances"] = conn.all(
            "SELECT p.id, p.first_name, p.last_name, p.chart_no, SUM(i.total_cents - COALESCE((SELECT SUM(CASE WHEN kind='payment' THEN amount_cents "
            "ELSE -amount_cents END) FROM payments WHERE invoice_id = i.id AND status='valid'), 0)) AS balance "
            f"FROM invoices i JOIN patients p ON p.id = i.patient_id WHERE i.status = 'issued' AND p.active = 1 AND {bf2} "
            "GROUP BY p.id, p.first_name, p.last_name, p.chart_no HAVING SUM(i.total_cents - COALESCE((SELECT SUM(CASE WHEN kind='payment' "
            "THEN amount_cents ELSE -amount_cents END) FROM payments WHERE invoice_id = i.id AND status='valid'), 0)) > 0 "
            "ORDER BY balance DESC LIMIT 10", bp2)
    from .. import lab_queue
    labs = lab_queue.lab_ids(conn, user.id)
    if labs:
        data["lab"] = lab_queue.dashboard(conn, user, labs)
        data["lab_only"] = lab_queue.is_lab_only(conn, user)
        data["lab_names"] = [r["name"] for r in conn.all(f"SELECT name FROM laboratories WHERE id IN ({','.join('?' * len(labs))}) ORDER BY name", labs)]
    from datetime import timedelta as _td
    from .clinic_calendar import _scope as cc_scope, items_between
    _t = today()
    _cc = items_between(conn, _t, _t + _td(days=6), cc_scope())
    data["clinic_today"] = _t
    data["clinic_week"] = [(_t + _td(days=i), _cc[(_t + _td(days=i)).isoformat()]) for i in range(7) if (_t + _td(days=i)).isoformat() in _cc]
    from .labs import _can_access as lab_access, build_reminders
    if lab_access():
        rem = build_reminders(conn)
        if rem["overdue"] or rem["due_today"] or rem["due_soon"] or rem["visits"]:
            data["lab_reminders"] = rem
    from .announcements import active_announcements, duty_on
    mine = None if (g.user.is_super_admin or g.user.can("announcements.manage")) else list(g.user.branch_ids)
    data["duty_today"] = duty_on(conn, today(), mine)
    data["announcements"] = active_announcements(conn, g.user, limit=3)
    data["me_emp"] = conn.one("SELECT id FROM employees WHERE user_id = ?", (g.user.id,))
    data["whos_in"] = whos_in(conn, g.user)                  # everyone: so staff can coordinate across branches
    data["whos_in_hr"] = g.user.is_super_admin or g.user.can("attendance.manage") or g.user.can("leave.approve")
    return render_template("staff/dashboard.html", d=data, now=now())


def whos_in(conn, user, day=None) -> list[dict]:
    """Today, per branch: who timed in (and out), and who is on approved leave. The kind of leave and its reason aren't
    shown here (they can be health matters); HR sees them on the leave form. Every employee sees all branches (to
    coordinate); a branch picked at the top narrows it to that branch."""
    day = (day or today()).isoformat()
    picked = getattr(user, "active_branch_id", None)
    bf, bp = ("b.id = ?", [picked]) if picked else ("1 = 1", [])
    branches = conn.all(f"SELECT b.id, b.name FROM branches b WHERE b.active = 1 AND {bf} ORDER BY b.sort_order, b.id", bp)
    if not branches:
        return []
    ids = [b["id"] for b in branches]
    marks = ",".join("?" * len(ids))
    present = conn.all(
        "SELECT r.branch_id, r.time_in, r.time_out, r.late_minutes, r.late_forgiven, r.field_status, e.id AS emp_id, e.full_name, e.position, "
        "u.role FROM time_records r JOIN employees e ON e.id = r.employee_id LEFT JOIN users u ON u.id = e.user_id "
        f"WHERE r.work_date = ? AND r.time_in IS NOT NULL AND r.time_in != '' AND r.branch_id IN ({marks}) ORDER BY r.time_in, e.full_name",
        [day, *ids])
    leave = conn.all(
        "SELECT COALESCE(l.branch_id, e.primary_branch_id) AS branch_id, l.half_day, l.start_date, l.end_date, e.id AS emp_id, e.full_name, "
        "e.position FROM leave_requests l JOIN employees e ON e.id = l.employee_id "
        f"WHERE l.status = 'approved' AND l.start_date <= ? AND l.end_date >= ? AND COALESCE(l.branch_id, e.primary_branch_id) IN ({marks}) "
        "ORDER BY e.full_name", [day, day, *ids])
    out = []
    for b in branches:
        here = [dict(r) for r in present if r["branch_id"] == b["id"]]
        off = [dict(r) for r in leave if r["branch_id"] == b["id"]]
        out.append({"id": b["id"], "name": b["name"], "present": here, "leave": off,
                    "in_now": sum(1 for r in here if not r["time_out"])})
    return out


def birthdays_this_week(conn, user):
    """Patients (in the user's scope) whose birthday falls in the next 7 days."""
    from ..permissions import patient_scope
    frag, params = patient_scope(user, "p")
    t = today()
    days = [(t + timedelta(days=i)).strftime("%m-%d") for i in range(7)]
    marks = ",".join("?" for _ in days)
    rows = conn.all(f"SELECT p.id, p.first_name, p.last_name, p.birth_date FROM patients p WHERE {frag} AND p.active = 1 "
                    f"AND p.birth_date IS NOT NULL AND substr(p.birth_date, 6, 5) IN ({marks}) LIMIT 200", [*params, *days])
    for r in rows:
        md = r["birth_date"][5:10]
        r["days_away"] = days.index(md)
        r["turning"] = t.year - int(r["birth_date"][:4]) + (1 if md < t.strftime("%m-%d") else 0)
    return sorted(rows, key=lambda r: r["days_away"])


@bp.route("/queue")
@require("dashboard.view")
def queue():
    user = g.user
    conn = get_db()
    from .. import lab_queue
    labs = lab_queue.lab_ids(conn, user.id)
    clinic_ok = user.can("bookings.manage") or user.can("bookings.view") or user.can("leads.view") or user.can("followups.view")
    lab_only = lab_queue.is_lab_only(conn, user)
    if lab_only:
        clinic_ok = False
    if not clinic_ok and not labs:
        abort(403)
    view = request.args.get("view")
    if view not in ("clinic", "lab"):
        view = "clinic" if clinic_ok else "lab"
    if view == "clinic" and not clinic_ok:
        view = "lab"
    if view == "lab" and not labs:
        view = "clinic"
    if view == "lab":
        lq = lab_queue.build(conn, labs, can_works=user.is_super_admin or user.can("lab.works"),
                             can_billing=user.is_super_admin or user.can("lab.billing"))
        lab_names = conn.all(f"SELECT name FROM laboratories WHERE id IN ({','.join('?' * len(labs))}) ORDER BY name", labs)
        return render_template("staff/queue.html", view=view, lq=lq, q={}, clinic_ok=clinic_ok, has_lab=True,
                               lab_names=[r["name"] for r in lab_names], now_s=now_str())
    t = today()
    tomorrow = (t + timedelta(days=1)).isoformat()
    q = {}
    if user.can("bookings.manage") or user.can("bookings.view"):
        rf, rp = branch_filter(user, "r.branch_id")
        q["requests"] = conn.all(
            "SELECT r.*, b.name AS branch, s.name AS service FROM booking_requests r JOIN branches b ON b.id = r.branch_id "
            f"JOIN services s ON s.id = r.service_id WHERE r.status='pending' AND {rf} ORDER BY r.preferred_start", rp)
    if user.can("leads.view"):
        lf, lp = branch_filter(user, "l.branch_id")
        q["new_leads"] = conn.all(
            "SELECT l.*, b.name AS branch, s.name AS service FROM leads l LEFT JOIN branches b ON b.id = l.branch_id "
            f"LEFT JOIN services s ON s.id = l.service_id WHERE l.status='new' AND l.spam = 0 AND ({lf} OR l.branch_id IS NULL) "
            "ORDER BY l.created_at", lp)
        q["lead_followups"] = conn.all(
            "SELECT l.*, b.name AS branch FROM leads l LEFT JOIN branches b ON b.id = l.branch_id "
            f"WHERE l.status IN ('contacted','qualified') AND l.spam = 0 AND l.next_follow_up_at IS NOT NULL AND l.next_follow_up_at < ? "
            f"AND ({lf} OR l.branch_id IS NULL) ORDER BY l.next_follow_up_at", [tomorrow, *lp])
    if user.can("followups.view"):
        from .leads import auto_close_booked
        auto_close_booked(conn)
        fq, fp = followup_scope(user)
        q["followups"] = conn.all(
            "SELECT f.*, p.first_name, p.last_name, l.full_name AS lead_name, u.name AS assignee FROM follow_ups f "
            "LEFT JOIN patients p ON p.id = f.patient_id LEFT JOIN leads l ON l.id = f.lead_id "
            f"LEFT JOIN users u ON u.id = f.assignee_id WHERE f.status='open' AND f.due_at < ? AND {fq} ORDER BY f.due_at",
            [tomorrow, *fp])
    if user.can("reminders.view"):
        rf, rp = branch_filter(user, "r.branch_id")
        q["reminders_due"] = conn.scalar(
            f"SELECT COUNT(*) FROM reminders r WHERE r.status='pending' AND r.scheduled_for < ? AND {rf}", [tomorrow, *rp])
    return render_template("staff/queue.html", view=view, q=q, clinic_ok=clinic_ok, has_lab=bool(labs), now_s=now_str())


@bp.route("/branch", methods=["POST"])
@login_required
def switch_branch():
    branch_id = to_int(request.form.get("branch_id"))
    if branch_id is not None and branch_id not in g.user.branch_ids:
        abort(403)
    get_db().execute("UPDATE sessions SET active_branch_id = ? WHERE id_hash = ?", (branch_id, g.session_hash))
    target = request.form.get("next") or url_for("dash.home")
    if not target.startswith("/staff") or "//" in target:
        target = url_for("dash.home")
    return redirect(target)


@bp.route("/overview")
@login_required
def overview():
    """Clinic & lab overview (owners / admins): today at a glance, money owed, lab workload, collections chart."""
    if not (g.user.is_super_admin or g.user.can("reports.sales")):
        abort(403)
    from .. import overview as ov
    conn = get_db()
    period = request.args.get("period") if request.args.get("period") in ov.PERIODS else "day"
    ids = list(g.user.scope_branch_ids)
    t = today()
    d = ov.build(conn, ids, t, period)
    coll = ov.line_chart(d["chart_coll"], d["chart_prev"], d["chart_labels"])
    pts = ov.bar_chart(d["chart_new"], d["chart_ret"], d["chart_labels"])
    branch = conn.one("SELECT name FROM branches WHERE id = ?", (g.user.active_branch_id,)) if g.user.active_branch_id else None
    return render_template("staff/overview.html", d=d, coll=coll, pts=pts, period=period, branch=branch, periods=ov.PERIODS,
                           period_total=sum(v for v in d["chart_coll"] if v), prev_total=sum(d["chart_prev"]))
