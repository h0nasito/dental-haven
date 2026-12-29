"""Incoming shipments (Inventory → Incoming Shipments).

When a supply order is marked ordered, each supplier's items become one shipment. Staff fill in the courier, tracking
no. and expected date, and when the parcel comes they tick the items, write the quantities received and add a photo
of the parcel or receipt. Received quantities go into the branch's stock (items from the item list), and once every
shipment of an order has arrived the order is marked received.

  on_the_way --some items--> partial --rest--> arrived        (cancelled: not coming)
"""
from __future__ import annotations

from datetime import timedelta

from flask import Blueprint, abort, flash, g, redirect, render_template, request, send_file, url_for

from .. import audit
from ..auth import login_required
from ..db import get_db
from ..util import clean, now_str, parse_date, to_int, today
from .inventory import _apply, fmt_qty, parse_qty, user_locations
from .inventory_orders import can_approve, can_make, month_label

bp = Blueprint("shipments", __name__, url_prefix="/staff/inventory/shipments")

STATUS = {"on_the_way": ("On the way", "badge-blue"), "partial": ("Partly arrived", "badge-amber"), "arrived": ("Arrived", "badge-green"),
          "cancelled": ("Cancelled", "badge")}
COURIERS = ["SPX Express (Shopee)", "LEX (Lazada)", "J&T Express", "Flash Express", "LBC", "Ninja Van", "2GO", "Lalamove", "Grab Express",
            "Supplier delivery", "Pick-up"]


def can_receive() -> bool:
    return g.user.is_super_admin or can_make() or can_approve() or g.user.can("inventory.manage")


def _guard():
    if not can_receive():
        abort(403)


def create_for_order(conn, order_id: int, user_id: int) -> int:
    """One shipment per supplier for the order's lines that aren't in a shipment yet. Returns how many were made."""
    o = conn.one("SELECT * FROM inventory_orders WHERE id = ?", (order_id,))
    taken = {r["order_line_id"] for r in conn.all("SELECT sl.order_line_id FROM shipment_lines sl JOIN shipments s ON s.id = sl.shipment_id "
                                                   "WHERE s.order_id = ? AND s.status != 'cancelled'", (order_id,))}
    groups: dict[str, list] = {}
    for ln in conn.all("SELECT * FROM inventory_order_lines WHERE order_id = ? ORDER BY sort_order, id", (order_id,)):
        q = ln["approved_qty"] if ln["approved_qty"] is not None else ln["qty"]
        if ln["id"] in taken or not q or q <= 0:
            continue
        groups.setdefault((ln["supplier"] or "").strip(), []).append((ln, q))
    for sup, lines in groups.items():
        sid = conn.insert("shipments", {"order_id": order_id, "location_id": o["location_id"], "supplier": sup, "status": "on_the_way",
                                        "created_by": user_id, "created_at": now_str(), "updated_at": now_str()})
        for ln, q in lines:
            conn.insert("shipment_lines", {"shipment_id": sid, "order_line_id": ln["id"], "item_id": ln["item_id"], "name": ln["name"],
                                           "unit": ln["unit"], "qty": q, "note": ln["note"] or ""})
    return len(groups)


def _shipment(conn, sid):
    s = conn.one("SELECT s.*, l.name AS location, l.branch_id, o.for_month, u.name AS received_by_name FROM shipments s "
                 "JOIN inventory_locations l ON l.id = s.location_id JOIN inventory_orders o ON o.id = s.order_id "
                 "LEFT JOIN users u ON u.id = s.received_by WHERE s.id = ?", (sid,))
    if not s or s["location_id"] not in {x["id"] for x in user_locations(conn)}:
        abort(404)
    return s


def _finish_order(conn, order_id: int) -> bool:
    """Every shipment of the order has arrived (or was cancelled): the order is received."""
    left = conn.scalar("SELECT COUNT(*) FROM shipments WHERE order_id = ? AND status IN ('on_the_way', 'partial')", (order_id,))
    any_in = conn.scalar("SELECT COUNT(*) FROM shipments WHERE order_id = ? AND status = 'arrived'", (order_id,))
    if left or not any_in:
        return False
    conn.execute("UPDATE inventory_orders SET status = 'received', received_by = ?, received_at = ?, updated_at = ? WHERE id = ? "
                 "AND status IN ('approved', 'ordered')", (g.user.id, now_str(), now_str(), order_id))
    return True


@bp.route("/")
@login_required
def index():
    _guard()
    conn = get_db()
    locs = user_locations(conn)
    ids = [l["id"] for l in locs]
    show = request.args.get("show") or "open"
    loc = to_int(request.args.get("location"))
    where = [f"s.location_id IN ({','.join('?' * len(ids)) or 'NULL'})"]
    args: list = list(ids)
    if show == "open":
        where.append("s.status IN ('on_the_way', 'partial')")
    elif show in STATUS:
        where.append("s.status = ?")
        args.append(show)
    if loc:
        where.append("s.location_id = ?")
        args.append(loc)
    rows = conn.all("SELECT s.*, l.name AS location, o.for_month, (SELECT COUNT(*) FROM shipment_lines x WHERE x.shipment_id = s.id) AS n_items, "
                    "(SELECT COUNT(*) FROM shipment_lines x WHERE x.shipment_id = s.id AND x.received_qty >= x.qty) AS done "
                    "FROM shipments s JOIN inventory_locations l ON l.id = s.location_id JOIN inventory_orders o ON o.id = s.order_id "
                    f"WHERE {' AND '.join(where)} ORDER BY CASE WHEN s.status IN ('on_the_way', 'partial') THEN 0 ELSE 1 END, "
                    "COALESCE(s.expected_on, '9999'), s.id DESC LIMIT 300", args)
    counts = conn.one(f"SELECT SUM(status IN ('on_the_way', 'partial')) AS open, SUM(status IN ('on_the_way', 'partial') AND expected_on < ?) AS late, "
                      f"SUM(status IN ('on_the_way', 'partial') AND expected_on = ?) AS today FROM shipments "
                      f"WHERE location_id IN ({','.join('?' * len(ids)) or 'NULL'})", [today().isoformat(), today().isoformat(), *ids])
    return render_template("staff/inventory/shipments.html", rows=rows, show=show, locs=locs, loc=loc, STATUS=STATUS, counts=counts,
                           today=today().isoformat(), month_label=month_label)


@bp.route("/<int:sid>", methods=["GET", "POST"])
@login_required
def shipment(sid):
    _guard()
    conn = get_db()
    s = _shipment(conn, sid)
    lines = conn.all("SELECT * FROM shipment_lines WHERE shipment_id = ? ORDER BY id", (sid,))
    if request.method == "POST":
        f = request.form
        action = f.get("action") or "details"
        back = redirect(url_for("shipments.shipment", sid=sid))
        if s["status"] in ("arrived", "cancelled") and action != "photo":
            flash("This shipment is already closed.", "error")
            return back
        if action == "details":
            exp = parse_date(f.get("expected_on"))
            conn.update("shipments", sid, {"courier": clean(f.get("courier"), 60), "tracking_no": clean(f.get("tracking_no"), 80),
                                           "expected_on": exp.isoformat() if exp else None, "notes": clean(f.get("notes"), 300),
                                           "updated_at": now_str()})
            audit.record("shipment_updated", "shipment", sid, "Incoming shipment details saved", branch_id=s["branch_id"])
            flash("Shipment details saved.", "success")
        elif action == "photo":
            if not _save_photo(conn, s, request.files.get("photo")):
                return back
            flash("Photo saved.", "success")
        elif action == "cancel":
            reason = clean(f.get("reason"), 200)
            if not reason:
                flash("Give a reason (e.g. the seller cancelled).", "error")
                return back
            if any(ln["received_qty"] for ln in lines):
                flash("Some items already arrived. Receive the rest as 0 instead.", "error")
                return back
            conn.update("shipments", sid, {"status": "cancelled", "notes": (s["notes"] + "\n" if s["notes"] else "") + f"Cancelled: {reason}",
                                           "updated_at": now_str()})
            audit.record("shipment_cancelled", "shipment", sid, "Incoming shipment cancelled", {"reason": reason}, branch_id=s["branch_id"])
            _finish_order(conn, s["order_id"])
            flash("Shipment cancelled.", "success")
        elif action == "receive":
            photo = request.files.get("photo")
            if not s["photo_stored"] and not (photo and photo.filename):
                flash("Add a photo of the parcel or the receipt.", "error")
                return back
            got = {}
            for ln in lines:
                if f.get(f"arrived_{ln['id']}") != "1":
                    continue
                q = parse_qty(f.get(f"qty_{ln['id']}"))
                if q is None or q < 0:
                    flash(f"Enter the quantity received for {ln['name']}.", "error")
                    return back
                if q > ln["qty"] * 3:
                    flash(f"{ln['name']}: {fmt_qty(q)} received looks wrong (ordered {fmt_qty(ln['qty'])}).", "error")
                    return back
                got[ln["id"]] = q
            if not got:
                flash("Tick the items that arrived.", "error")
                return back
            if photo and photo.filename and not _save_photo(conn, s, photo):
                return back
            loc = conn.one("SELECT * FROM inventory_locations WHERE id = ?", (s["location_id"],))
            with conn.transaction():
                for ln in lines:
                    if ln["id"] not in got:
                        continue
                    add = got[ln["id"]] - (ln["received_qty"] or 0)     # ticking again later only adds the difference
                    conn.execute("UPDATE shipment_lines SET received_qty = ? WHERE id = ?", (got[ln["id"]], ln["id"]))
                    if ln["order_line_id"]:
                        conn.execute("UPDATE inventory_order_lines SET received_qty = COALESCE(received_qty, 0) + ? WHERE id = ?",
                                     (add, ln["order_line_id"]))
                    if add and ln["item_id"]:
                        item = conn.one("SELECT * FROM inventory_items WHERE id = ?", (ln["item_id"],))
                        if add < 0:          # corrected down: take back out, never below zero
                            cur = conn.scalar("SELECT qty FROM inventory_stock WHERE location_id = ? AND item_id = ?", (loc["id"], item["id"])) or 0
                            add = -min(-add, max(cur, 0))
                        if add:
                            _apply(conn, loc, item, change=add, kind="received" if add > 0 else "adjust",
                                   note=f"Shipment #{sid} from {s['supplier'] or 'supplier'} (order {month_label(s['for_month'])})")
                lines2 = conn.all("SELECT * FROM shipment_lines WHERE shipment_id = ?", (sid,))
                complete = all((x["received_qty"] or 0) >= x["qty"] for x in lines2) or f.get("close") == "1"
                conn.update("shipments", sid, {"status": "arrived" if complete else "partial", "received_by": g.user.id, "received_at": now_str(),
                                               "updated_at": now_str()})
                done = complete and _finish_order(conn, s["order_id"])
            audit.record("shipment_received", "shipment", sid, f"Incoming shipment {'arrived' if complete else 'partly arrived'}",
                         {"items": {str(k): v for k, v in got.items()}}, branch_id=s["branch_id"])
            flash(("Shipment arrived. " if complete else "Saved: some items are still to come. ")
                  + "Received quantities were added to stock." + (" Every shipment of this order has arrived: the order is now received." if done else ""),
                  "success")
        else:
            abort(400)
        return back
    return render_template("staff/inventory/shipment.html", s=s, lines=lines, STATUS=STATUS, couriers=COURIERS, fmt_qty=fmt_qty,
                           month_label=month_label, today=today().isoformat(), soon=(today() + timedelta(days=3)).isoformat())


def _save_photo(conn, s, f) -> bool:
    if not f or not f.filename:
        flash("Choose a photo.", "error")
        return False
    from ..uploads import IMAGE_TYPES, save_document, save_private_photo, sniff
    head = f.stream.read(16)
    f.stream.seek(0)
    if sniff(head) in IMAGE_TYPES:
        stored, err = save_private_photo(f, "shipments")
    else:
        stored, _m, _s, _o, err = save_document(f)
    if err:
        flash(f"Photo: {err}", "error")
        return False
    conn.update("shipments", s["id"], {"photo_stored": stored, "updated_at": now_str()})
    audit.record("shipment_photo", "shipment", s["id"], "Photo of the parcel / receipt added", branch_id=s["branch_id"])
    return True


@bp.route("/<int:sid>/photo")
@login_required
def photo(sid):
    _guard()
    from ..uploads import document_path
    s = _shipment(get_db(), sid)
    if not s["photo_stored"]:
        abort(404)
    resp = send_file(document_path(s["photo_stored"]), max_age=0)
    resp.headers["Cache-Control"] = "private, no-store"
    return resp


@bp.route("/<int:sid>/print")
@login_required
def print_view(sid):
    _guard()
    conn = get_db()
    s = _shipment(conn, sid)
    lines = conn.all("SELECT sl.*, ol.unit_price_cents FROM shipment_lines sl LEFT JOIN inventory_order_lines ol ON ol.id = sl.order_line_id "
                     "WHERE sl.shipment_id = ? ORDER BY sl.id", (sid,))
    return render_template("staff/inventory/shipment_print.html", s=s, lines=lines, STATUS=STATUS, fmt_qty=fmt_qty, month_label=month_label)
