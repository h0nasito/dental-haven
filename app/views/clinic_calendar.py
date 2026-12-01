"""Clinic calendar (for staff, not patients): clinic events and meetings, holidays, and staff and dentist birthdays."""
from __future__ import annotations

import calendar as cal
from datetime import date, timedelta

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .. import audit
from ..auth import login_required, require
from ..db import get_db
from ..util import clean, now_str, parse_date, to_int, today

bp = Blueprint("clinic_cal", __name__, url_prefix="/staff/clinic-calendar")

KINDS = [("event", "Event"), ("meeting", "Meeting"), ("training", "Training / seminar"), ("closure", "Clinic closed"),
         ("outing", "Outing / celebration"), ("other", "Other")]
KIND_ICON = {"event": "📌", "meeting": "🗣", "training": "🎓", "closure": "⛔", "outing": "🎉", "other": "•"}


def items_between(conn, start: date, end: date, branch_ids: list[int] | None) -> dict[str, list[dict]]:
    """Everything on the clinic calendar from start to end (inclusive), by ISO day."""
    out: dict[str, list[dict]] = {}

    def add(day: date, item: dict):
        if start <= day <= end:
            out.setdefault(day.isoformat(), []).append(item)

    for h in conn.all("SELECT * FROM holidays WHERE day BETWEEN ? AND ?", (start.isoformat(), end.isoformat())):
        add(date.fromisoformat(h["day"]), {"type": "holiday", "title": h["name"], "icon": "🇵🇭",
                                            "sub": "Regular holiday" if h["kind"] == "regular" else "Special non-working day"})
    where, args = "", []
    if branch_ids is not None:
        where = f" AND (e.branch_id IS NULL OR e.branch_id IN ({','.join('?' for _ in branch_ids) or 'NULL'}))"
        args = list(branch_ids)
    for e in conn.all("SELECT e.*, b.name AS branch FROM clinic_events e LEFT JOIN branches b ON b.id = e.branch_id "
                      f"WHERE e.deleted_at IS NULL AND e.starts_on <= ? AND e.ends_on >= ?{where} ORDER BY e.starts_on, e.start_time",
                      [end.isoformat(), start.isoformat(), *args]):
        d, last = date.fromisoformat(e["starts_on"]), date.fromisoformat(e["ends_on"])
        while d <= last:
            add(d, {"type": "event", "id": e["id"], "kind": e["kind"], "title": e["title"], "icon": KIND_ICON.get(e["kind"], "•"),
                    "time": (e["start_time"] or "") + (f"–{e['end_time']}" if e["end_time"] else ""), "branch": e["branch"] or "All branches",
                    "sub": e["notes"]})
            d += timedelta(days=1)
    bwhere, bargs = "", []
    if branch_ids is not None:
        bwhere = f" AND (primary_branch_id IS NULL OR primary_branch_id IN ({','.join('?' for _ in branch_ids) or 'NULL'}) OR lab_id IS NOT NULL)"
        bargs = list(branch_ids)
    for p in conn.all(f"SELECT full_name, position, birth_date FROM employees WHERE active = 1 AND birth_date IS NOT NULL{bwhere}", bargs):
        b = date.fromisoformat(p["birth_date"])
        for year in range(start.year, end.year + 1):
            try:
                day = b.replace(year=year)
            except ValueError:                 # Feb 29 → Feb 28 in other years
                day = date(year, 2, 28)
            add(day, {"type": "birthday", "title": p["full_name"], "icon": "🎂", "sub": p["position"] or ""})
    for k in out:
        out[k].sort(key=lambda i: ({"holiday": 0, "event": 1, "birthday": 2}[i["type"]], i.get("time") or "", i["title"]))
    return out


def _scope():
    """Branches whose events the person sees: the one picked at the top, or all their branches (super admin: all)."""
    ids = list(g.user.scope_branch_ids)
    return None if (g.user.is_super_admin and not ids) else ids


@bp.route("/")
@login_required
def index():
    conn = get_db()
    t = today()
    y, m = to_int(request.args.get("y")) or t.year, to_int(request.args.get("m")) or t.month
    if not (2000 <= y <= 2100 and 1 <= m <= 12):
        y, m = t.year, t.month
    first = date(y, m, 1)
    weeks = cal.Calendar(firstweekday=6).monthdatescalendar(y, m)       # weeks start on Sunday
    items = items_between(conn, weeks[0][0], weeks[-1][-1], _scope())
    month_items = [(d, items[d.isoformat()]) for d in (first + timedelta(days=i) for i in range(cal.monthrange(y, m)[1]))
                   if d.isoformat() in items]
    prev, nxt = (first - timedelta(days=1)).replace(day=1), (first + timedelta(days=32)).replace(day=1)
    can_manage = g.user.can("clinic_calendar.manage")
    branches = conn.all("SELECT id, name FROM branches WHERE active = 1 ORDER BY name") if can_manage else []
    return render_template("staff/clinic_calendar/index.html", weeks=weeks, items=items, month_items=month_items, first=first,
                           today=t, prev=prev, nxt=nxt, kinds=KINDS, can_manage=can_manage, branches=branches,
                           can_holidays=g.user.can("attendance.manage"), can_birthdays=g.user.can("attendance.manage"))


def _form_values(f):
    s, e = parse_date(f.get("starts_on")), parse_date(f.get("ends_on")) or parse_date(f.get("starts_on"))
    from ..payroll import parse_time
    return {"title": clean(f.get("title"), 120), "kind": f.get("kind") if f.get("kind") in dict(KINDS) else "event",
            "starts_on": s, "ends_on": e, "start_time": parse_time(f.get("start_time")), "end_time": parse_time(f.get("end_time")),
            "branch_id": to_int(f.get("branch_id")) or None, "notes": clean(f.get("notes"), 1000)}


def _check(v):
    if not v["title"] or not v["starts_on"]:
        return "Enter the title and the date."
    if v["ends_on"] < v["starts_on"] or (v["ends_on"] - v["starts_on"]).days > 60:
        return "The end date must be on or after the start (at most 60 days)."
    if v["branch_id"] and not (g.user.is_super_admin or g.user.in_branch(v["branch_id"])):
        return "Choose one of your branches."
    return ""


@bp.route("/events", methods=["POST"])
@require("clinic_calendar.manage")
def event_add():
    conn = get_db()
    v = _form_values(request.form)
    err = _check(v)
    if err:
        flash(err, "error")
    else:
        eid = conn.insert("clinic_events", {**v, "starts_on": v["starts_on"].isoformat(), "ends_on": v["ends_on"].isoformat(),
                                            "created_by": g.user.id, "created_at": now_str()})
        audit.record("clinic_event_added", "clinic_event", eid, f"Clinic calendar: {v['title']} on {v['starts_on'].isoformat()}",
                     None, v["branch_id"])
        flash("Added to the clinic calendar.", "success")
        return redirect(url_for("clinic_cal.index", y=v["starts_on"].year, m=v["starts_on"].month))
    return redirect(url_for("clinic_cal.index"))


@bp.route("/events/<int:event_id>", methods=["GET", "POST"])
@require("clinic_calendar.manage")
def event_edit(event_id):
    conn = get_db()
    e = conn.one("SELECT * FROM clinic_events WHERE id = ? AND deleted_at IS NULL", (event_id,))
    if not e:
        abort(404)
    if e["branch_id"] and not (g.user.is_super_admin or g.user.in_branch(e["branch_id"])):
        abort(403)
    if request.method == "POST":
        if request.form.get("action") == "delete":
            conn.execute("UPDATE clinic_events SET deleted_at = ? WHERE id = ?", (now_str(), event_id))
            audit.record("clinic_event_deleted", "clinic_event", event_id, f"Removed from clinic calendar: {e['title']}")
            flash("Removed from the clinic calendar.", "success")
            d = date.fromisoformat(e["starts_on"])
            return redirect(url_for("clinic_cal.index", y=d.year, m=d.month))
        v = _form_values(request.form)
        err = _check(v)
        if err:
            flash(err, "error")
        else:
            conn.update("clinic_events", event_id, {**v, "starts_on": v["starts_on"].isoformat(), "ends_on": v["ends_on"].isoformat(),
                                                    "updated_at": now_str()})
            audit.record("clinic_event_edited", "clinic_event", event_id, f"Clinic calendar edited: {v['title']}")
            flash("Saved.", "success")
            return redirect(url_for("clinic_cal.index", y=v["starts_on"].year, m=v["starts_on"].month))
    branches = conn.all("SELECT id, name FROM branches WHERE active = 1 ORDER BY name")
    return render_template("staff/clinic_calendar/event.html", e=e, kinds=KINDS, branches=branches)
