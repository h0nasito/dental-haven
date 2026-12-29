"""Org chart: positions (boxes) in a tree and the people in each one.

Anyone whose access role has "View the org chart" can see it; HR (orgchart.manage) adds positions, sets who reports to
whom, and puts names in each box (an employee from the list, or a typed name such as the owner's)."""
from __future__ import annotations

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .. import audit
from ..auth import login_required, require
from ..db import get_db
from ..util import clean, now_str, to_int

bp = Blueprint("org", __name__, url_prefix="/staff/org-chart")

# a starting point HR can change: (title, parent title)
STARTER = [("CEO", None), ("COO", "CEO"), ("Auditor", "CEO"),
           ("Operations Manager", "COO"), ("Finance Officer", "COO"), ("HR", "COO"), ("Marketing", "COO"),
           ("Digital Content Associate", "Marketing"),
           ("Head Dentist", "Operations Manager"), ("Senior Dentists", "Head Dentist"), ("Resident Dentists", "Head Dentist"),
           ("Supervisor", "Operations Manager"), ("Head Receptionist", "Supervisor"), ("Receptionists", "Head Receptionist"),
           ("Head Staff", "Supervisor"), ("Dental Staff Consultants", "Head Staff"), ("Dental Assistants", "Head Staff"),
           ("Laboratory", "Operations Manager"), ("Laboratory Receptionist", "Laboratory"),
           ("Digital Department", "Laboratory"), ("Conventional Department", "Laboratory"),
           ("Logistics", "Operations Manager"), ("Inventory", "Logistics"), ("Supplies", "Logistics"),
           ("Engineering / Maintenance", "Operations Manager")]


def _can_manage() -> bool:
    return g.user.is_super_admin or g.user.can("orgchart.manage")


def _tree(conn, branch_id=None):
    pos = [dict(p) for p in conn.all("SELECT p.*, b.name AS branch FROM org_positions p LEFT JOIN branches b ON b.id = p.branch_id "
                                     "ORDER BY p.sort_order, p.id")]
    members = conn.all("SELECT m.*, e.full_name, e.position AS emp_position, e.active AS emp_active, b.name AS emp_branch FROM org_members m "
                       "LEFT JOIN employees e ON e.id = m.employee_id LEFT JOIN branches b ON b.id = e.primary_branch_id "
                       "ORDER BY m.sort_order, m.id")
    by_id = {p["id"]: p for p in pos}
    for p in pos:
        p["children"], p["members"] = [], []
    for m in members:
        if m["position_id"] in by_id and (m["employee_id"] is None or m["emp_active"]):
            by_id[m["position_id"]]["members"].append({"id": m["id"], "name": m["full_name"] or m["name"], "branch": m["emp_branch"],
                                                       "employee_id": m["employee_id"]})
    roots = []
    for p in pos:
        if p["parent_id"] in by_id:
            by_id[p["parent_id"]]["children"].append(p)
        else:
            roots.append(p)
    if branch_id:
        # keep positions for all branches or this branch, and the boxes above them
        def keep(p):
            p["children"] = [c for c in p["children"] if keep(c)]
            return p["branch_id"] in (None, branch_id) or bool(p["children"])
        roots = [r for r in roots if keep(r)]
    return roots, pos


def _descendants(pos, pid) -> set[int]:
    kids = {p["id"] for p in pos if p["parent_id"] == pid}
    out = set(kids)
    for k in kids:
        out |= _descendants(pos, k)
    return out


@bp.route("/")
@login_required
@require("orgchart.view")
def index():
    conn = get_db()
    branch_id = to_int(request.args.get("branch"))
    roots, pos = _tree(conn, branch_id)
    editing = _can_manage() and request.args.get("edit") == "1"
    employees = conn.all("SELECT e.id, e.full_name, e.position, b.name AS branch FROM employees e LEFT JOIN branches b ON b.id = e.primary_branch_id "
                         "WHERE e.active = 1 ORDER BY e.full_name") if editing else []
    placed = {r["employee_id"] for r in conn.all("SELECT employee_id FROM org_members WHERE employee_id IS NOT NULL")} if editing else set()
    branches = conn.all("SELECT id, name FROM branches WHERE active = 1 ORDER BY sort_order, id")
    return render_template("staff/org/index.html", roots=roots, positions=pos, editing=editing, can_manage=_can_manage(),
                           employees=employees, placed=placed, branches=branches, branch_id=branch_id,
                           people=sum(len(p["members"]) for p in pos))


@bp.route("/edit", methods=["POST"])
@login_required
@require("orgchart.manage")
def edit():
    conn = get_db()
    f = request.form
    action = f.get("action") or ""
    _roots, pos = _tree(conn)
    by_id = {p["id"]: p for p in pos}
    pid = to_int(f.get("position_id"))
    p = by_id.get(pid) if pid else None
    back = redirect(url_for("org.index", edit=1) + (f"#pos-{pid}" if pid else ""))
    if action == "starter":
        # empty chart: the whole suggested structure; otherwise only the suggested boxes it doesn't have yet (by title)
        ids = {p["title"].lower(): p["id"] for p in pos}
        added = []
        for i, (title, parent) in enumerate(STARTER):
            if title.lower() in ids:
                continue
            ids[title.lower()] = conn.insert("org_positions", {"title": title, "parent_id": ids.get((parent or "").lower()),
                                                               "sort_order": 100 + i if pos else i, "created_at": now_str()})
            added.append(title)
        if not added:
            flash("The chart already has every suggested position.", "success")
            return back
        audit.record("org_chart_started", "org_chart", None, "Org chart: suggested positions added", {"added": added})
        flash(("Suggested structure added. " if not pos else f"Added: {', '.join(added)}. ")
              + "Rename, move or remove the boxes, then add the names.", "success")
        return back
    if action == "add":
        title = clean(f.get("title"), 80)
        parent = to_int(f.get("parent_id"))
        if not title:
            flash("Enter the position title.", "error")
            return back
        if parent and parent not in by_id:
            abort(404)
        order = (conn.scalar("SELECT MAX(sort_order) FROM org_positions WHERE parent_id IS ?", (parent,)) or 0) + 1
        new = conn.insert("org_positions", {"title": title, "parent_id": parent, "branch_id": to_int(f.get("branch_id")) or None,
                                            "note": clean(f.get("note"), 120), "sort_order": order, "created_at": now_str()})
        audit.record("org_position_added", "org_chart", new, f"Org chart: position added ({title})")
        flash(f"Position added: {title}.", "success")
        return redirect(url_for("org.index", edit=1) + f"#pos-{new}")
    if not p:
        abort(404)
    if action == "save":
        title = clean(f.get("title"), 80)
        parent = to_int(f.get("parent_id"))
        if not title:
            flash("Enter the position title.", "error")
            return back
        if parent and (parent == pid or parent in _descendants(pos, pid) or parent not in by_id):
            flash("A position can't report to itself or to a position under it.", "error")
            return back
        conn.update("org_positions", pid, {"title": title, "parent_id": parent, "branch_id": to_int(f.get("branch_id")) or None,
                                           "note": clean(f.get("note"), 120)})
        audit.record("org_position_saved", "org_chart", pid, f"Org chart: position saved ({title})")
        flash("Position saved.", "success")
    elif action in ("left", "right"):
        sibs = [x for x in pos if x["parent_id"] == p["parent_id"]]
        i = next(k for k, x in enumerate(sibs) if x["id"] == pid)
        j = i - 1 if action == "left" else i + 1
        if 0 <= j < len(sibs):
            sibs[i], sibs[j] = sibs[j], sibs[i]
            for k, x in enumerate(sibs):
                conn.execute("UPDATE org_positions SET sort_order = ? WHERE id = ?", (k, x["id"]))
    elif action == "delete":
        if any(x["parent_id"] == pid for x in pos):
            flash("Move or remove the positions under it first.", "error")
            return back
        conn.execute("DELETE FROM org_members WHERE position_id = ?", (pid,))
        conn.execute("DELETE FROM org_positions WHERE id = ?", (pid,))
        audit.record("org_position_removed", "org_chart", pid, f"Org chart: position removed ({p['title']})")
        flash(f"Position removed: {p['title']}.", "success")
        return redirect(url_for("org.index", edit=1))
    elif action == "add_member":
        emp = to_int(f.get("employee_id"))
        name = clean(f.get("name"), 120)
        if emp:
            e = conn.one("SELECT id, full_name FROM employees WHERE id = ? AND active = 1", (emp,))
            if not e:
                abort(404)
            if conn.scalar("SELECT 1 FROM org_members WHERE position_id = ? AND employee_id = ?", (pid, emp)):
                flash(f"{e['full_name']} is already in this box.", "error")
                return back
            label = e["full_name"]
        elif name:
            label = name
        else:
            flash("Choose an employee, or type a name.", "error")
            return back
        order = (conn.scalar("SELECT MAX(sort_order) FROM org_members WHERE position_id = ?", (pid,)) or 0) + 1
        conn.insert("org_members", {"position_id": pid, "employee_id": emp or None, "name": "" if emp else name, "sort_order": order,
                                    "created_at": now_str()})
        audit.record("org_member_added", "org_chart", pid, f"Org chart: {label} → {p['title']}")
        flash(f"{label} added to {p['title']}.", "success")
    elif action == "remove_member":
        mid = to_int(f.get("member_id"))
        m = conn.one("SELECT * FROM org_members WHERE id = ? AND position_id = ?", (mid, pid))
        if not m:
            abort(404)
        conn.execute("DELETE FROM org_members WHERE id = ?", (mid,))
        audit.record("org_member_removed", "org_chart", pid, f"Org chart: someone removed from {p['title']}")
        flash("Removed from this position.", "success")
    else:
        abort(400)
    return back
