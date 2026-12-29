"""Monthly order lists per branch (inventory location).

Before month end, staff with "Make the monthly order list" (inventory.order) make next month's list for their branch.
The list starts with the items that are low or out of stock there; they adjust quantities and add items (from the
item list, or typed in when it isn't listed). Then:

  draft --submit--> submitted --approve--> approved --ordered--> ordered --received--> received
                    (returned to draft with a note)                     (adds the received quantities to stock)

Approving, marking ordered and receiving need "Approve order lists" (inventory.order_approve) or super admin.
A reminder goes to the branch's order makers a few days before month end while next month's list isn't submitted.
"""
from __future__ import annotations

import calendar
import math
import re
from datetime import date, timedelta

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .. import audit, settings
from ..auth import login_required
from ..db import get_db
from ..notices import notify
from ..util import clean, now_str, parse_money, peso, to_int, today
from .inventory import _apply, fmt_qty, parse_qty, stock_rows, user_locations

bp = Blueprint("inv_orders", __name__, url_prefix="/staff/inventory/orders")

STATUSES = {"draft": ("Draft", ""), "submitted": ("Submitted, waiting for approval", "badge-amber"), "approved": ("Approved", "badge-blue"),
            "ordered": ("Ordered from supplier", "badge-blue"), "received": ("Received", "badge-green"), "cancelled": ("Cancelled", "badge-red")}
OPEN = ("draft", "submitted", "approved", "ordered")


def can_make():
    return g.user.is_super_admin or g.user.can("inventory.order")


def can_approve():
    return g.user.is_super_admin or g.user.can("inventory.order_approve")


def can_void():
    return g.user.is_super_admin or g.user.can("inventory.order_void")


def _guard():
    if not (can_make() or can_approve()):
        abort(403)


def month_label(m: str) -> str:
    y, mo = (int(x) for x in m.split("-"))
    return f"{calendar.month_name[mo]} {y}"


def next_month(d: date | None = None) -> str:
    d = d or today()
    return f"{d.year + (d.month == 12)}-{(d.month % 12) + 1:02d}"


def month_end(d: date | None = None) -> date:
    d = d or today()
    return date(d.year, d.month, calendar.monthrange(d.year, d.month)[1])


def suggested_lines(conn, location_id: int) -> list[dict]:
    """Low or out-of-stock items at this location, with a suggested quantity (back up to twice the reorder level)."""
    out = []
    for r in stock_rows(conn, location_id):
        if r["status"] not in ("out", "reorder"):
            continue
        level = r["reorder_level"]
        qty = math.ceil(max(1, (level * 2 if level else 1) - max(r["qty"] or 0, 0)))
        out.append({"item_id": r["id"], "name": r["name"], "unit": r["unit"], "qty": qty, "unit_price_cents": r["unit_price_cents"],
                    "note": f"In stock: {fmt_qty(r['qty'] or 0)}" + (f", reorder at {fmt_qty(level)}" if level is not None else "")})
    return out


def _scope(conn, o) -> str:
    """Which item list the order uses: the laboratory's, or the clinic's."""
    loc = conn.one("SELECT laboratory_id FROM inventory_locations WHERE id = ?", (o["location_id"],))
    return "lab" if loc and loc["laboratory_id"] else "clinic"


def _order(conn, order_id):
    o = conn.one("SELECT o.*, l.name AS location, l.branch_id, u.name AS created_by_name, a.name AS approved_by_name FROM inventory_orders o "
                 "JOIN inventory_locations l ON l.id = o.location_id LEFT JOIN users u ON u.id = o.created_by "
                 "LEFT JOIN users a ON a.id = o.approved_by WHERE o.id = ?", (order_id,))
    if not o or o["location_id"] not in {x["id"] for x in user_locations(conn)}:
        abort(404)
    return o


def _lines(conn, order_id):
    return conn.all("SELECT * FROM inventory_order_lines WHERE order_id = ? ORDER BY sort_order, id", (order_id,))


def _approvers(conn, branch_id) -> list[int]:
    from ..permissions import load_user_permissions
    out = []
    for u in conn.all("SELECT id, role, access_role FROM users WHERE active = 1"):
        if u["role"] == "super_admin":
            out.append(u["id"])
        elif "inventory.order_approve" in load_user_permissions(conn, u["id"], u["access_role"] or u["role"]) and (
                branch_id is None or conn.one("SELECT 1 AS x FROM user_branches WHERE user_id = ? AND branch_id = ?", (u["id"], branch_id))):
            out.append(u["id"])
    return out


def _makers(conn, branch_id) -> list[int]:
    from ..permissions import load_user_permissions
    out = []
    for u in conn.all("SELECT u.id, u.role, u.access_role FROM users u JOIN user_branches ub ON ub.user_id = u.id "
                      "WHERE u.active = 1 AND ub.branch_id = ? AND u.role != 'super_admin'", (branch_id,)):
        if "inventory.order" in load_user_permissions(conn, u["id"], u["access_role"] or u["role"]):
            out.append(u["id"])
    return out


@bp.route("", methods=["GET", "POST"])
@login_required
def index():
    _guard()
    conn = get_db()
    locs = user_locations(conn)
    if request.method == "POST":
        if not can_make():
            abort(403)
        loc = next((x for x in locs if x["id"] == to_int(request.form.get("location_id"))), None)
        month = request.form.get("for_month") or next_month()
        try:
            y, m = (int(x) for x in month.split("-"))
            month = f"{y}-{m:02d}"
            assert 1 <= m <= 12 and 2020 <= y <= 2100
        except (ValueError, AssertionError):
            month = None
        if not loc or not month:
            flash("Choose the branch and the month.", "error")
            return redirect(url_for("inv_orders.index"))
        existing = conn.one("SELECT id FROM inventory_orders WHERE location_id = ? AND for_month = ? AND status != 'cancelled'", (loc["id"], month))
        if existing:
            flash(f"{loc['name']} already has an order list for {month_label(month)}.", "info")
            return redirect(url_for("inv_orders.order", order_id=existing["id"]))
        with conn.transaction():
            oid = conn.insert("inventory_orders", {"location_id": loc["id"], "for_month": month, "status": "draft", "created_by": g.user.id,
                                                   "created_at": now_str(), "updated_at": now_str()})
            sug = suggested_lines(conn, loc["id"])
            for i, ln in enumerate(sug):
                sup = conn.scalar("SELECT supplier FROM inventory_items WHERE id = ?", (ln["item_id"],)) if ln.get("item_id") else ""
                conn.insert("inventory_order_lines", {**ln, "order_id": oid, "sort_order": i, "supplier": ln.get("supplier") or sup or ""})
            audit.record("inventory_order_created", "inventory_order", oid, f"Order list {loc['name']} {month}", branch_id=loc["branch_id"])
        flash(f"Order list started with {len(sug)} low or out-of-stock item{'s' if len(sug) != 1 else ''}. Check the quantities and add what else is needed."
              if sug else "Order list started. Add the items you need.", "success")
        return redirect(url_for("inv_orders.order", order_id=oid))
    ids = [x["id"] for x in locs] or [0]
    status = request.args.get("status", "open")
    where, args = [f"o.location_id IN ({','.join('?' for _ in ids)})"], list(ids)
    if status == "open":
        where.append("o.status IN ('draft','submitted','approved','ordered')")
    elif status in STATUSES:
        where.append("o.status = ?")
        args.append(status)
    rows = conn.all("SELECT o.*, l.name AS location, u.name AS created_by_name, (SELECT COUNT(*) FROM inventory_order_lines x WHERE x.order_id = o.id) AS n_lines, "
                    "(SELECT COALESCE(SUM(ROUND(COALESCE(x.approved_qty, x.qty) * x.unit_price_cents)), 0) FROM inventory_order_lines x WHERE x.order_id = o.id) AS est "
                    "FROM inventory_orders o JOIN inventory_locations l ON l.id = o.location_id LEFT JOIN users u ON u.id = o.created_by "
                    f"WHERE {' AND '.join(where)} ORDER BY o.for_month DESC, l.sort_order, o.id DESC LIMIT 300", args)
    nm = next_month()
    missing = [x for x in locs if x["branch_id"] and not conn.one(
        "SELECT 1 AS x FROM inventory_orders WHERE location_id = ? AND for_month = ? AND status != 'cancelled'", (x["id"], nm))]
    return render_template("staff/inventory/orders.html", rows=rows, locs=locs, status=status, statuses=STATUSES, next_month=nm,
                           month_label=month_label, missing=missing, due=month_end(), can_make=can_make(), can_approve=can_approve())


@bp.route("/cost")
@login_required
def cost():
    """Monthly supplies total for finance: the amount of the month's supply orders (approved, ordered, received), per
    branch and per supplier, ordered vs. arrived, so it can be recorded under Expenses (supplies)."""
    if not (can_make() or can_approve() or g.user.can("expenses.view") or g.user.can("expenses.add") or g.user.can("reports.sales")):
        abort(403)
    conn = get_db()
    month = request.args.get("month") or next_month()
    if not re.match(r"^\d{4}-\d{2}$", month):
        month = next_month()
    locs = conn.all("SELECT l.id, l.name, l.branch_id FROM inventory_locations l WHERE l.active = 1 ORDER BY l.sort_order, l.id")
    if not g.user.is_super_admin:
        mine = {x["id"] for x in user_locations(conn)} | {l["id"] for l in locs if l["branch_id"] in g.user.branch_ids}
        locs = [l for l in locs if l["id"] in mine]
    ids = [l["id"] for l in locs] or [0]
    rows = conn.all("SELECT o.id AS order_id, o.status, o.location_id, l.name AS location, ln.name, ln.unit, ln.supplier, ln.qty, ln.approved_qty, "
                    "ln.received_qty, ln.unit_price_cents FROM inventory_order_lines ln JOIN inventory_orders o ON o.id = ln.order_id "
                    "JOIN inventory_locations l ON l.id = o.location_id "
                    f"WHERE o.for_month = ? AND o.status IN ('approved', 'ordered', 'received') AND o.location_id IN ({','.join('?' * len(ids))}) "
                    "ORDER BY l.sort_order, l.name, ln.supplier, ln.name", [month, *ids])
    by_branch: dict[int, dict] = {}
    by_supplier: dict[str, dict] = {}
    no_price = []
    for r in rows:
        q = r["approved_qty"] if r["approved_qty"] is not None else r["qty"]
        price = r["unit_price_cents"]
        if price is None:
            no_price.append(r)
            price = 0
        ordered = round(q * price)
        arrived = round((r["received_qty"] or 0) * price)
        b = by_branch.setdefault(r["location_id"], {"name": r["location"], "ordered": 0, "arrived": 0, "lines": 0, "orders": set()})
        b["ordered"] += ordered
        b["arrived"] += arrived
        b["lines"] += 1
        b["orders"].add(r["order_id"])
        sp = by_supplier.setdefault((r["supplier"] or "").strip() or "No supplier set", {"ordered": 0, "arrived": 0, "lines": 0})
        sp["ordered"] += ordered
        sp["arrived"] += arrived
        sp["lines"] += 1
    total = {"ordered": sum(b["ordered"] for b in by_branch.values()), "arrived": sum(b["arrived"] for b in by_branch.values())}
    if request.args.get("format") == "csv":
        if not g.user.can("reports.export") and not g.user.is_super_admin:
            abort(403)
        import csv
        import io
        from flask import Response
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["Month", "Branch", "Supplier", "Item", "Unit", "Qty ordered", "Qty arrived", "Unit price", "Amount ordered", "Amount arrived"])
        for r in rows:
            q = r["approved_qty"] if r["approved_qty"] is not None else r["qty"]
            p_ = r["unit_price_cents"]
            w.writerow([month, r["location"], r["supplier"], r["name"], r["unit"], q, r["received_qty"] or 0, (p_ or 0) / 100,
                        round(q * (p_ or 0)) / 100, round((r["received_qty"] or 0) * (p_ or 0)) / 100])
        audit.record("report_exported", "report", None, f"Monthly supplies total {month}")
        return Response("\ufeff" + buf.getvalue(), mimetype="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="supplies-total-{month}.csv"', "Cache-Control": "no-store"})
    y, m = int(month[:4]), int(month[5:])
    prev_m = f"{y - (m == 1)}-{(m - 2) % 12 + 1:02d}"
    next_m = f"{y + (m == 12)}-{m % 12 + 1:02d}"
    return render_template("staff/inventory/order_cost.html", month=month, label=month_label(month), prev_m=prev_m, next_m=next_m,
                           by_branch=list(by_branch.values()), by_supplier=sorted(by_supplier.items(), key=lambda kv: -kv[1]["ordered"]),
                           total=total, no_price=no_price, lines=len(rows))


@bp.route("/total", methods=["GET", "POST"])
@login_required
def total():
    """All branches' order lists for one month added up per item: the person in charge orders the totals once, then
    distributes to each branch (the columns), and each branch receives its own list into stock."""
    if not can_approve():
        abort(403)
    conn = get_db()
    locs = user_locations(conn)
    ids = [x["id"] for x in locs] or [0]
    month = request.values.get("month") or next_month()
    if not re.match(r"^\d{4}-\d{2}$", month or ""):
        month = next_month()
    which = request.values.get("which", "approved")
    statuses = {"approved": ("approved", "ordered"), "submitted": ("submitted", "approved", "ordered"),
                "all": ("draft", "submitted", "approved", "ordered")}.get(which, ("approved", "ordered"))
    marks = ",".join("?" * len(ids))
    smarks = ",".join("?" * len(statuses))
    orders = conn.all(f"SELECT o.*, l.name AS location, l.branch_id FROM inventory_orders o JOIN inventory_locations l ON l.id = o.location_id "
                      f"WHERE o.for_month = ? AND o.location_id IN ({marks}) AND o.status IN ({smarks}) ORDER BY l.sort_order, l.name",
                      [month, *ids, *statuses])
    if request.method == "POST" and request.form.get("action") == "ordered":
        n = 0
        with conn.transaction():
            for o in orders:
                if o["status"] == "approved":
                    conn.execute("UPDATE inventory_orders SET status = 'ordered', ordered_at = ? WHERE id = ?", (now_str(), o["id"]))
                    from .shipments import create_for_order
                    create_for_order(conn, o["id"], g.user.id)
                    audit.record("inventory_order_ordered", "inventory_order", o["id"], f"Order list {o['location']} {month}: ordered (total order)",
                                 branch_id=o["branch_id"])
                    n += 1
        flash(f"{n} approved order list{'s' if n != 1 else ''} marked as ordered from the supplier. Each branch confirms "
              "the items under Inventory → Incoming Shipments when they arrive." if n else "No approved lists to mark.", "success" if n else "info")
        return redirect(url_for("inv_orders.total", month=month, which=which))
    cols = [{"id": o["id"], "location": o["location"], "status": o["status"]} for o in orders]
    items: dict[str, dict] = {}
    if orders:
        omarks = ",".join("?" * len(orders))
        for ln in conn.all(f"SELECT x.*, i.category FROM inventory_order_lines x LEFT JOIN inventory_items i ON i.id = x.item_id "
                           f"WHERE x.order_id IN ({omarks}) ORDER BY x.name", [o["id"] for o in orders]):
            key = f"i{ln['item_id']}" if ln["item_id"] else "n" + (ln["name"] or "").strip().lower()
            q = ln["approved_qty"] if ln["approved_qty"] is not None else ln["qty"]
            it = items.setdefault(key, {"name": ln["name"], "unit": ln["unit"], "category": ln["category"] or "Other", "price": ln["unit_price_cents"],
                                        "total": 0, "per": {}, "notes": []})
            it["total"] = round(it["total"] + (q or 0), 2)
            it["per"][ln["order_id"]] = round(it["per"].get(ln["order_id"], 0) + (q or 0), 2)
            if it["price"] is None and ln["unit_price_cents"] is not None:
                it["price"] = ln["unit_price_cents"]
            if ln["note"]:
                it["notes"].append(ln["note"])
    rows = sorted(items.values(), key=lambda r: (r["category"], r["name"].lower()))
    for r in rows:
        r["est"] = round(r["total"] * r["price"]) if r["price"] else None
    est = sum(r["est"] or 0 for r in rows)
    missing = [x["name"] for x in locs if x["branch_id"] and not any(o["location_id"] == x["id"] for o in orders)]
    tpl = "staff/inventory/order_total_print.html" if request.args.get("print") else "staff/inventory/order_total.html"
    return render_template(tpl, month=month, month_label=month_label, which=which, cols=cols, rows=rows, est=est, fmt_qty=fmt_qty,
                           peso=peso, missing=missing, approved_n=sum(1 for o in orders if o["status"] == "approved"))


@bp.route("/<int:order_id>", methods=["GET", "POST"])
@login_required
def order(order_id):
    _guard()
    conn = get_db()
    o = _order(conn, order_id)
    lines = _lines(conn, order_id)
    editable = o["status"] == "draft" and can_make() or o["status"] in ("draft", "submitted") and can_approve()
    if request.method == "POST":
        f = request.form
        action = f.get("action", "save")
        back = redirect(url_for("inv_orders.order", order_id=order_id))
        if action in ("save", "add", "remove", "submit") and not editable:
            abort(403)
        if action in ("approve", "return", "ordered", "receive", "shipments") and not can_approve():
            abort(403)
        if action in ("unapprove", "void"):
            if not can_void():
                abort(403)
            reason = clean(f.get("void_reason"), 500)
            if len(reason) < 3:
                flash("Write the reason.", "error")
                return back
            if action == "unapprove" and o["status"] not in ("approved", "ordered"):
                flash("Only an approved or ordered list can go back for approval.", "error")
                return back
            if action == "void" and o["status"] == "cancelled":
                flash("This order list is already cancelled.", "error")
                return back
            with conn.transaction():
                if action == "unapprove":
                    conn.execute("UPDATE inventory_order_lines SET approved_qty = NULL WHERE order_id = ?", (order_id,))
                    conn.execute("UPDATE inventory_orders SET status = 'submitted', approved_by = NULL, approved_at = NULL, ordered_at = NULL, "
                                 "review_note = ?, updated_at = ? WHERE id = ?", (f"Approval undone: {reason}", now_str(), order_id))
                    notify(conn, [o["created_by"], o["submitted_by"]], "inventory_order", f"Order list approval undone: {o['location']}",
                           reason[:200], f"/staff/inventory/orders/{order_id}", exclude=g.user.id)
                    flash("Approval undone. The list is waiting for approval again.", "success")
                else:
                    taken = 0
                    if o["status"] == "received":
                        loc = conn.one("SELECT * FROM inventory_locations WHERE id = ?", (o["location_id"],))
                        for ln in lines:
                            q = ln["received_qty"] or 0
                            if q > 0 and ln["item_id"]:
                                item = conn.one("SELECT * FROM inventory_items WHERE id = ?", (ln["item_id"],))
                                cur = conn.scalar("SELECT qty FROM inventory_stock WHERE location_id = ? AND item_id = ?", (loc["id"], item["id"])) or 0
                                _apply(conn, loc, item, change=-min(q, cur), kind="adjust",
                                       note=f"Order list #{order_id} voided: {reason}"[:200])
                                taken += 1
                    conn.execute("UPDATE inventory_orders SET status = 'cancelled', review_note = ?, updated_at = ? WHERE id = ?",
                                 (f"Voided: {reason}", now_str(), order_id))
                    conn.execute("UPDATE shipments SET status = 'cancelled', updated_at = ? WHERE order_id = ? AND status IN ('on_the_way', 'partial')",
                                 (now_str(), order_id))
                    flash("Order list voided." + (f" Received quantities of {taken} item{'s' if taken != 1 else ''} were taken back out of stock."
                                                   if taken else ""), "success")
                audit.record(f"inventory_order_{action}", "inventory_order", order_id,
                             f"Order list {o['location']} {o['for_month']}: {'approval undone' if action == 'unapprove' else 'voided'}",
                             {"reason": reason, "status_before": o["status"]}, branch_id=o["branch_id"])
            return back
        allowed_from = {"submit": ("draft",), "approve": ("submitted",), "return": ("submitted",), "ordered": ("approved",), "shipments": ("approved", "ordered"),
                        "receive": ("approved", "ordered"), "cancel": ("draft", "submitted", "approved")}
        if action in allowed_from and o["status"] not in allowed_from[action]:
            flash("This order list has already moved on. Refresh the page.", "error")
            return back
        with conn.transaction():
            if action in ("save", "submit", "approve"):
                for ln in lines:
                    if action == "approve":
                        q = parse_qty(f.get(f"approved_{ln['id']}"))
                        conn.execute("UPDATE inventory_order_lines SET approved_qty = ? WHERE id = ?", (q if q is not None else ln["qty"], ln["id"]))
                    else:
                        q = parse_qty(f.get(f"qty_{ln['id']}"))
                        if q is not None and q > 0:
                            price = parse_money(f.get(f"price_{ln['id']}")) if f.get(f"price_{ln['id']}") else ln["unit_price_cents"]
                            sup = clean(f.get(f"supplier_{ln['id']}"), 80) if f"supplier_{ln['id']}" in f else ln["supplier"]
                            conn.execute("UPDATE inventory_order_lines SET qty = ?, note = ?, unit_price_cents = ?, supplier = ? WHERE id = ?",
                                         (q, clean(f.get(f"note_{ln['id']}"), 200), price, sup, ln["id"]))
                if action != "approve":
                    conn.execute("UPDATE inventory_orders SET notes = ?, updated_at = ? WHERE id = ?", (clean(f.get("notes"), 1000), now_str(), order_id))
            if action == "add":
                name = clean(f.get("item"), 160)
                q = parse_qty(f.get("qty"))
                if not name or not q or q <= 0:
                    flash("Type the item and a quantity.", "error")
                    return back
                it = conn.one("SELECT * FROM inventory_items WHERE active = 1 AND scope = ? AND lower(name) = lower(?)", (_scope(conn, o), name))
                dup = it and conn.one("SELECT id FROM inventory_order_lines WHERE order_id = ? AND item_id = ?", (order_id, it["id"]))
                if dup:
                    conn.execute("UPDATE inventory_order_lines SET qty = qty + ? WHERE id = ?", (q, dup["id"]))
                else:
                    conn.insert("inventory_order_lines", {"order_id": order_id, "item_id": it["id"] if it else None, "name": it["name"] if it else name,
                                                          "unit": it["unit"] if it else clean(f.get("unit"), 30), "qty": q,
                                                          "unit_price_cents": (parse_money(f.get("price")) if (f.get("price") or "").strip() else None)
                                                          if not it or (f.get("price") or "").strip() else it["unit_price_cents"],
                                                          "supplier": clean(f.get("supplier"), 80) or (it["supplier"] if it else ""),
                                                          "note": clean(f.get("note"), 200), "sort_order": len(lines)})
                flash("Item added." if it or dup else "Item added (not in the item list: typed as written).", "success")
            elif action == "remove":
                conn.execute("DELETE FROM inventory_order_lines WHERE id = ? AND order_id = ?", (to_int(f.get("line_id")), order_id))
            elif action == "submit":
                if not _lines(conn, order_id):
                    flash("Add at least one item before submitting.", "error")
                    return back
                conn.execute("UPDATE inventory_orders SET status = 'submitted', submitted_by = ?, submitted_at = ?, review_note = '' WHERE id = ?",
                             (g.user.id, now_str(), order_id))
                notify(conn, _approvers(conn, o["branch_id"]), "inventory_order", f"Order list to approve: {o['location']}",
                       f"{month_label(o['for_month'])} · {len(_lines(conn, order_id))} items", f"/staff/inventory/orders/{order_id}", exclude=g.user.id)
                flash("Submitted for approval.", "success")
            elif action == "return":
                conn.execute("UPDATE inventory_orders SET status = 'draft', review_note = ?, updated_at = ? WHERE id = ?",
                             (clean(f.get("review_note"), 500), now_str(), order_id))
                notify(conn, [o["created_by"], o["submitted_by"]], "inventory_order", f"Order list returned: {o['location']}",
                       clean(f.get("review_note"), 200) or "Please check and submit again.", f"/staff/inventory/orders/{order_id}", exclude=g.user.id)
                flash("Returned to the branch for changes.", "success")
            elif action == "approve":
                conn.execute("UPDATE inventory_orders SET status = 'approved', approved_by = ?, approved_at = ?, review_note = ? WHERE id = ?",
                             (g.user.id, now_str(), clean(f.get("review_note"), 500), order_id))
                notify(conn, [o["created_by"], o["submitted_by"]], "inventory_order", f"Order list approved: {o['location']}",
                       month_label(o["for_month"]), f"/staff/inventory/orders/{order_id}", exclude=g.user.id)
                flash("Approved.", "success")
            elif action == "ordered":
                conn.execute("UPDATE inventory_orders SET status = 'ordered', ordered_at = ? WHERE id = ?", (now_str(), order_id))
                from .shipments import create_for_order
                n = create_for_order(conn, order_id, g.user.id)
                flash("Marked as ordered from the supplier." + (f" {n} incoming shipment{'s' if n != 1 else ''} made (one per supplier): "
                                                                 "add the courier and tracking no. under Incoming Shipments." if n else ""), "success")
            elif action == "shipments":
                if o["status"] not in ("approved", "ordered") or not can_approve():
                    abort(403)
                from .shipments import create_for_order
                n = create_for_order(conn, order_id, g.user.id)
                flash(f"{n} incoming shipment{'s' if n != 1 else ''} made." if n else "Every item is already in a shipment.", "success")
            elif action == "receive":
                if conn.scalar("SELECT 1 FROM shipments WHERE order_id = ? AND status != 'cancelled'", (order_id,)):
                    flash("This order has incoming shipments: receive the items there (Inventory → Incoming Shipments).", "error")
                    return back
                loc = conn.one("SELECT * FROM inventory_locations WHERE id = ?", (o["location_id"],))
                added = 0
                for ln in lines:
                    q = parse_qty(f.get(f"received_{ln['id']}"))
                    q = q if q is not None else 0
                    conn.execute("UPDATE inventory_order_lines SET received_qty = ? WHERE id = ?", (q, ln["id"]))
                    if q > 0 and ln["item_id"]:
                        item = conn.one("SELECT * FROM inventory_items WHERE id = ?", (ln["item_id"],))
                        _apply(conn, loc, item, change=q, kind="received", note=f"Order list #{order_id} ({month_label(o['for_month'])})")
                        added += 1
                conn.execute("UPDATE inventory_orders SET status = 'received', received_by = ?, received_at = ? WHERE id = ?",
                             (g.user.id, now_str(), order_id))
                flash(f"Received. {added} item{'s' if added != 1 else ''} added to {loc['name']} stock."
                      + (" Items typed in (not in the item list) aren't added to stock." if any(not ln["item_id"] for ln in lines) else ""), "success")
            elif action == "cancel":
                if not (can_approve() or (o["status"] in ("draft", "submitted") and o["created_by"] == g.user.id)):
                    abort(403)
                conn.execute("UPDATE inventory_orders SET status = 'cancelled', updated_at = ? WHERE id = ?", (now_str(), order_id))
                conn.execute("UPDATE shipments SET status = 'cancelled', updated_at = ? WHERE order_id = ? AND status IN ('on_the_way', 'partial')",
                             (now_str(), order_id))
                flash("Order list cancelled.", "success")
            elif action == "save":
                flash("Saved.", "success")
            if action not in ("save", "add", "remove"):
                audit.record(f"inventory_order_{action}", "inventory_order", order_id, f"Order list {o['location']} {o['for_month']}: {action}",
                             branch_id=o["branch_id"])
        return back
    from ..inventory_content import CATEGORIES  # noqa: F401  (item picker groups by category in the template)
    items = conn.all("SELECT name, unit FROM inventory_items WHERE active = 1 AND scope = ? ORDER BY name", (_scope(conn, o),))
    total = sum(round((ln["approved_qty"] if ln["approved_qty"] is not None else ln["qty"]) * ln["unit_price_cents"])
                for ln in lines if ln["unit_price_cents"] is not None)
    ships = conn.all("SELECT s.*, (SELECT COUNT(*) FROM shipment_lines x WHERE x.shipment_id = s.id) AS n_items FROM shipments s "
                     "WHERE s.order_id = ? ORDER BY s.id", (order_id,))
    in_ship = {r["order_line_id"] for r in conn.all("SELECT sl.order_line_id FROM shipment_lines sl JOIN shipments s ON s.id = sl.shipment_id "
                                                    "WHERE s.order_id = ? AND s.status != 'cancelled'", (order_id,))}
    return render_template("staff/inventory/order.html", o=o, can_void=can_void(), lines=lines, suppliers=supplier_names(conn),
                           shipments=ships, ship_status=__import__("app.views.shipments", fromlist=["STATUS"]).STATUS,
                           unshipped=[ln for ln in lines if ln["id"] not in in_ship],
                           by_supplier=group_by_supplier(lines), items=items, statuses=STATUSES, month_label=month_label,
                           editable=editable, can_approve=can_approve(), can_make=can_make(), total=total, fmt_qty=fmt_qty, peso=peso)


@bp.route("/<int:order_id>/print")
@login_required
def order_print(order_id):
    _guard()
    conn = get_db()
    o = _order(conn, order_id)
    lines = _lines(conn, order_id)
    return render_template("staff/inventory/order_print.html", o=o, lines=lines, statuses=STATUSES, month_label=month_label,
                           fmt_qty=fmt_qty, groups=group_by_supplier(lines), checklist=request.args.get("list") != "plain")


def supplier_names(conn) -> list[str]:
    return [r["name"] for r in conn.all("SELECT name FROM suppliers WHERE active = 1 ORDER BY sort_order, name")]


def group_by_supplier(lines) -> list[dict]:
    """Order lines grouped by supplier (no supplier last), each with its estimated subtotal."""
    groups: dict[str, dict] = {}
    for ln in lines:
        key = (ln["supplier"] or "").strip() or "No supplier set"
        gr = groups.setdefault(key, {"name": key, "lines": [], "total": 0})
        gr["lines"].append(ln)
        q = ln["approved_qty"] if ln["approved_qty"] is not None else ln["qty"]
        if ln["unit_price_cents"] is not None:
            gr["total"] += round(q * ln["unit_price_cents"])
    return sorted(groups.values(), key=lambda gr: (gr["name"] == "No supplier set", gr["name"].lower()))


@bp.route("/suppliers", methods=["GET", "POST"])
@login_required
def suppliers():
    """Suppliers list: online shops and distributors the clinic orders from."""
    _guard()
    conn = get_db()
    can_edit = can_approve() or g.user.can("inventory.manage")
    if request.method == "POST":
        if not can_edit:
            abort(403)
        f = request.form
        sid = to_int(f.get("id"))
        action = f.get("action") or "save"
        if action in ("hide", "show") and sid:
            conn.execute("UPDATE suppliers SET active = ? WHERE id = ?", (1 if action == "show" else 0, sid))
            flash("Supplier " + ("shown again." if action == "show" else "hidden from the lists."), "success")
            return redirect(url_for("inv_orders.suppliers"))
        name = clean(f.get("name"), 80)
        link = clean(f.get("link"), 300)
        if link and not re.match(r"^https?://", link):
            link = "https://" + link
        vals = {"name": name, "kind": f.get("kind") if f.get("kind") in SUPPLIER_KINDS else "online", "contact": clean(f.get("contact"), 150),
                "link": link, "notes": clean(f.get("notes"), 300)}
        if not name:
            flash("Enter the supplier name.", "error")
        elif conn.scalar("SELECT 1 FROM suppliers WHERE lower(name) = lower(?) AND id != ?", (name, sid or 0)):
            flash(f"{name} is already in the list.", "error")
        elif sid:
            old = conn.one("SELECT name FROM suppliers WHERE id = ?", (sid,))
            if not old:
                abort(404)
            conn.update("suppliers", sid, vals)
            if old["name"] != name:     # keep open order lists and items pointing to it
                conn.execute("UPDATE inventory_order_lines SET supplier = ? WHERE supplier = ? AND order_id IN "
                             "(SELECT id FROM inventory_orders WHERE status NOT IN ('received', 'cancelled'))", (name, old["name"]))
                conn.execute("UPDATE inventory_items SET supplier = ? WHERE supplier = ?", (name, old["name"]))
            audit.record("supplier_saved", "supplier", sid, f"Supplier saved: {name}")
            flash("Supplier saved.", "success")
        else:
            sid = conn.insert("suppliers", {**vals, "sort_order": (conn.scalar("SELECT MAX(sort_order) FROM suppliers") or 0) + 1,
                                            "created_at": now_str()})
            audit.record("supplier_added", "supplier", sid, f"Supplier added: {name}")
            flash(f"Supplier added: {name}.", "success")
        return redirect(url_for("inv_orders.suppliers"))
    rows = conn.all("SELECT s.*, (SELECT COUNT(*) FROM inventory_order_lines l WHERE l.supplier = s.name) AS used, "
                    "(SELECT COUNT(*) FROM inventory_items i WHERE i.supplier = s.name AND i.active = 1) AS n_items "
                    "FROM suppliers s ORDER BY s.active DESC, s.sort_order, s.name")
    return render_template("staff/inventory/suppliers.html", rows=rows, can_edit=can_edit, kinds=SUPPLIER_KINDS)


SUPPLIER_KINDS = {"online": "Online shop", "distributor": "Dental distributor", "store": "Local store", "other": "Other"}


def run_reminders(conn) -> int:
    """Daily: a few days before month end, remind each branch's order makers if next month's list isn't submitted yet."""
    days = int(settings.get("inventory.order_reminder_days", conn) or 0)
    if days <= 0:
        return 0
    t = today()
    if t < month_end(t) - timedelta(days=days - 1):
        return 0
    nm = next_month(t)
    sent = 0
    for loc in conn.all("SELECT * FROM inventory_locations WHERE active = 1 AND branch_id IS NOT NULL"):
        key = f"inventory.order_reminded.{loc['id']}.{nm}"
        if settings.get(key, conn):
            continue
        done = conn.one("SELECT 1 AS x FROM inventory_orders WHERE location_id = ? AND for_month = ? AND status NOT IN ('draft','cancelled')",
                        (loc["id"], nm))
        if done:
            continue
        users = _makers(conn, loc["branch_id"])
        if users:
            notify(conn, users, "inventory_order_due", f"Order list for {month_label(nm)} due by {month_end(t).strftime('%b')} {month_end(t).day}",
                   f"{loc['name']}: make and submit next month's order list.", "/staff/inventory/orders")
            sent += 1
        settings.put(key, True, None, conn)
    return sent
