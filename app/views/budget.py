"""Budget allocation page (super admin only): monthly budget lines vs. actual spending."""
from __future__ import annotations

import csv
import io
from datetime import date

from flask import Blueprint, Response, abort, flash, g, redirect, render_template, request, url_for

from .. import audit
from ..auth import login_required
from ..budget import DEPARTMENTS, categories, place_names, report
from ..db import get_db
from ..util import clean, now_str, parse_money, to_int, today

bp = Blueprint("budget", __name__, url_prefix="/staff/budget")


def _only_super():
    if not g.user.is_super_admin:
        abort(403)


def _month(value) -> str:
    try:
        y, m = (value or "").split("-")
        return date(int(y), int(m), 1).strftime("%Y-%m")
    except (ValueError, TypeError):
        return today().strftime("%Y-%m")


def _shift(month: str, n: int) -> str:
    y, m = int(month[:4]), int(month[5:7]) + n
    while m < 1:
        y, m = y - 1, m + 12
    while m > 12:
        y, m = y + 1, m - 12
    return f"{y:04d}-{m:02d}"


@bp.route("/")
@login_required
def index():
    _only_super()
    conn = get_db()
    month = _month(request.args.get("month"))
    r = report(conn, month)
    if request.args.get("format") == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["Month", "Place", "Department", "Category", "Budget", "Spent", "Left", "% used", "Note"])
        for l in r["lines"]:
            w.writerow([month, l["place_name"], l["department"] or "Any", l["category"] or "Any", l["amount_cents"] / 100, l["actual"] / 100,
                        l["left"] / 100, l["pct"], l["note"]])
        w.writerow([month, "Not in any budget line", "", "", "", r["unbudgeted_total"] / 100, "", "", ""])
        audit.record("report_exported", "report", None, f"Budget {month}")
        return Response("\ufeff" + buf.getvalue(), mimetype="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="budget-{month}.csv"', "Cache-Control": "no-store"})
    label = date(int(month[:4]), int(month[5:7]), 1).strftime("%B %Y")
    prev_has = conn.scalar("SELECT COUNT(*) FROM budget_lines WHERE month = ?", (_shift(month, -1),))
    return render_template("staff/budget/index.html", r=r, month=month, label=label, prev=_shift(month, -1), next=_shift(month, 1),
                           places=place_names(conn), departments=DEPARTMENTS, categories=categories(), prev_has=prev_has,
                           view=request.args.get("view") or "lines")


@bp.route("/lines", methods=["POST"])
@login_required
def lines():
    _only_super()
    conn = get_db()
    f = request.form
    month = _month(f.get("month"))
    back = redirect(url_for("budget.index", month=month))
    action = f.get("action")
    places, cats = place_names(conn), categories()
    if action == "copy":
        if conn.scalar("SELECT 1 FROM budget_lines WHERE month = ?", (month,)):
            flash("This month already has budget lines.", "error")
            return back
        src = conn.all("SELECT * FROM budget_lines WHERE month = ?", (_shift(month, -1),))
        for l in src:
            conn.insert("budget_lines", {"month": month, "place": l["place"], "department": l["department"], "category": l["category"],
                                         "amount_cents": l["amount_cents"], "note": l["note"], "created_by": g.user.id, "created_at": now_str()})
        audit.record("budget_copied", "budget", None, f"Budget {month}: {len(src)} lines copied from the month before")
        flash(f"{len(src)} budget lines copied from last month. Adjust the amounts as needed.", "success")
        return back
    if action == "delete":
        lid = to_int(f.get("id"))
        l = conn.one("SELECT * FROM budget_lines WHERE id = ?", (lid,))
        if not l:
            abort(404)
        conn.execute("DELETE FROM budget_lines WHERE id = ?", (lid,))
        audit.record("budget_line_removed", "budget", lid, f"Budget {l['month']}: line removed", {"amount_cents": l["amount_cents"]})
        flash("Budget line removed.", "success")
        return back
    place = f.get("place") or "all"
    dept = f.get("department") or ""
    cat = f.get("category") or ""
    amount = parse_money(f.get("amount"))
    if place not in places or (dept and dept not in DEPARTMENTS) or (cat and cat not in cats):
        abort(400)
    if amount is None or amount < 0:
        flash("Enter the budget amount, e.g. 25000.", "error")
        return back
    vals = {"place": place, "department": dept, "category": cat, "amount_cents": amount, "note": clean(f.get("note"), 150)}
    lid = to_int(f.get("id"))
    if lid:
        if not conn.one("SELECT id FROM budget_lines WHERE id = ? AND month = ?", (lid, month)):
            abort(404)
        conn.update("budget_lines", lid, {**vals, "updated_at": now_str()})
        audit.record("budget_line_saved", "budget", lid, f"Budget {month}: line saved", vals)
        flash("Budget line saved.", "success")
    else:
        if conn.scalar("SELECT 1 FROM budget_lines WHERE month = ? AND place = ? AND department = ? AND category = ?", (month, place, dept, cat)):
            flash("There is already a line for that place, department and category this month. Change its amount instead.", "error")
            return back
        lid = conn.insert("budget_lines", {"month": month, **vals, "created_by": g.user.id, "created_at": now_str()})
        audit.record("budget_line_added", "budget", lid, f"Budget {month}: line added", vals)
        flash("Budget line added.", "success")
    return back
