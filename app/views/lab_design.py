"""Outsourced design: cases sent to an outside designer for the design only, paid per unit.

A case can come from a branch (lab case) or an outside clinic (lab work), or be typed in. Each designer has a price list
(per unit, by kind of design, plus a rush fee per case); the price can still be changed on any case. Designers are paid
per cutoff (1st–15th and 16th–end of the month) for the designs delivered and accepted in that period. Delivered designs are paid with a payment voucher: the lab prints it, the
designer signs it as received, and the signed copy can be uploaded. The voucher is also saved as a lab expense
("Outsourced design"), so the Lab financial report counts it once; voiding the voucher voids that expense too."""
from __future__ import annotations

import csv
import io

from flask import Blueprint, Response, abort, flash, g, redirect, render_template, request, send_file, url_for

from .. import audit
from ..auth import login_required
from ..db import get_db
from ..util import clean, now_str, parse_date, parse_money, to_int, today
from .lab_works import _in, _lab_header, _lab_ids, lab_parse_pay, lab_pay_label, lab_pay_options, my_labs

bp = Blueprint("lab_design", __name__, url_prefix="/staff/lab/design")

CASE_TYPES = ["Crown", "Veneers", "Zirconia crown", "Bridge", "Implant crown", "Implant abutment", "Inlay", "Onlay", "Endocrown",
              "Night guard", "Surgical guide", "Denture"]
MATERIALS = ["Zirconia", "Lithium disilicate (e.max)", "PMMA", "Composite", "PFM", "Titanium", "Resin"]
STATUS = {"sent": "Sent to designer", "delivered": "Delivered & accepted", "cancelled": "Cancelled"}
DEFAULT_SERVICES = ["Crown and bridge design", "Veneers and inlays/onlays", "Implant restorations", "Full crown with smile design",
                    "Digital smile design (DSD)"]


def cutoffs(day=None, n=4) -> list[dict]:
    """Pay periods, newest first: 1st–15th and 16th–end of each month."""
    import calendar
    from datetime import date
    d = day or today()
    y, m, half = d.year, d.month, 1 if d.day <= 15 else 2
    out = []
    for _ in range(n):
        last = calendar.monthrange(y, m)[1]
        a, b = (date(y, m, 1), date(y, m, 15)) if half == 1 else (date(y, m, 16), date(y, m, last))
        out.append({"key": f"{y:04d}-{m:02d}-{half}", "start": a, "end": b,
                    "label": f"{a.strftime('%b')} {a.day}–{b.day}, {y}"})
        if half == 2:
            half = 1
        else:
            half, m = 2, m - 1
            if m == 0:
                y, m = y - 1, 12
    return out


def _services(conn, vendor_ids, active_only=True) -> dict[int, list]:
    out: dict[int, list] = {}
    if not vendor_ids:
        return out
    for r in conn.all(f"SELECT * FROM design_vendor_services WHERE vendor_id IN ({_in(vendor_ids)})" + (" AND active = 1" if active_only else "")
                      + " ORDER BY sort_order, id", list(vendor_ids)):
        out.setdefault(r["vendor_id"], []).append(dict(r))
    return out


def _need_any():
    """Sending cases: lab staff (cases or outside works); paying designers: lab billing."""
    u = g.user
    if not (u.is_super_admin or (my_labs() and (u.can("lab.works") or u.can("lab.manage") or u.can("lab.billing")))):
        abort(403)


def _need_billing():
    if not (g.user.is_super_admin or (my_labs() and g.user.can("lab.billing"))):
        abort(403)


def _can_pay() -> bool:
    return g.user.is_super_admin or g.user.can("lab.billing")


def _vendors(conn, active_only=True):
    ids = _lab_ids()
    return conn.all(f"SELECT * FROM design_vendors WHERE lab_id IN ({_in(ids)})" + (" AND active = 1" if active_only else "")
                    + " ORDER BY active DESC, name", ids)


def _job(conn, job_id):
    j = conn.one("SELECT * FROM design_jobs WHERE id = ?", (job_id,))
    if not j or j["lab_id"] not in _lab_ids():
        abort(404)
    return j


def _voucher(conn, voucher_id):
    v = conn.one("SELECT v.*, d.name AS vendor, d.contact AS vendor_contact, u.name AS by_name FROM design_vouchers v "
                 "JOIN design_vendors d ON d.id = v.vendor_id LEFT JOIN users u ON u.id = v.created_by WHERE v.id = ?", (voucher_id,))
    if not v or v["lab_id"] not in _lab_ids():
        abort(404)
    return v


def short_name(name: str) -> str:
    """'Juan Dela Cruz' -> 'Juan D.'; 'Dela Cruz, Juan' -> 'Juan D.' (for the voucher the designer keeps)."""
    name = (name or "").strip()
    if "," in name:
        last, first = [x.strip() for x in name.split(",", 1)]
    else:
        parts = name.split()
        first, last = (" ".join(parts[:-1]), parts[-1]) if len(parts) > 1 else (name, "")
    return f"{first} {last[:1]}." if last else first


def _sources(conn):
    """Recent branch cases and outside works to fill the form from."""
    ids = _lab_ids()
    out = []
    for c in conn.all(f"SELECT c.id, c.case_type, c.teeth, c.material, c.units, c.sent_on, c.due_on, p.first_name, p.last_name, u.name AS dentist, "
                      f"b.name AS branch FROM lab_cases c JOIN patients p ON p.id = c.patient_id LEFT JOIN users u ON u.id = c.dentist_id "
                      f"JOIN branches b ON b.id = c.branch_id WHERE c.lab_id IN ({_in(ids)}) AND c.status NOT IN ('cancelled') "
                      f"ORDER BY c.id DESC LIMIT 400", ids):
        out.append({"key": f"case:{c['id']}", "label": f"Branch case #{c['id']} · {c['first_name']} {c['last_name']} · {c['case_type']} ({c['branch']})",
                    "patient": f"{c['first_name']} {c['last_name']}", "dentist": c["dentist"] or "", "clinic": f"Dental Haven – {c['branch']}",
                    "case_type": c["case_type"], "teeth": c["teeth"] or "", "units": c["units"] or 1, "material": c["material"] or ""})
    for w in conn.all(f"SELECT id, number, clinic_name, doctor, patient_ref, case_type, teeth, units, material FROM lab_works "
                      f"WHERE lab_id IN ({_in(ids)}) AND status != 'cancelled' ORDER BY id DESC LIMIT 400", ids):
        out.append({"key": f"work:{w['id']}", "label": f"Outside work {w['number']} · {w['patient_ref'] or '—'} · {w['case_type']} ({w['clinic_name']})",
                    "patient": w["patient_ref"] or "", "dentist": w["doctor"] or "", "clinic": w["clinic_name"], "case_type": w["case_type"],
                    "teeth": w["teeth"] or "", "units": w["units"] or 1, "material": w["material"] or ""})
    return out


def _lists(conn):
    types = [r["name"] for r in conn.all("SELECT name FROM lab_case_types WHERE active = 1 ORDER BY sort_order, id")]
    mats = [r["name"] for r in conn.all("SELECT name FROM lab_materials WHERE active = 1 ORDER BY sort_order, id")]
    return list(dict.fromkeys(CASE_TYPES + types)), list(dict.fromkeys(MATERIALS + mats))


def _read_job_form(conn, vendors):
    f = request.form
    vendor = next((v for v in vendors if v["id"] == to_int(f.get("vendor_id"))), None)
    service = conn.one("SELECT * FROM design_vendor_services WHERE id = ? AND vendor_id = ?",
                       (to_int(f.get("service_id")), vendor["id"])) if vendor and to_int(f.get("service_id")) else None
    units = to_int(f.get("units")) or 0
    rate = parse_money(f.get("rate")) if (f.get("rate") or "").strip() else (service["rate_cents"] if service else None)
    rush = f.get("rush") == "1"
    rush_fee = (parse_money(f.get("rush_fee")) if (f.get("rush_fee") or "").strip() else (service["rush_cents"] if service else 0)) if rush else 0
    sent = parse_date(f.get("sent_on")) or today()
    target = parse_date(f.get("target_on"))
    delivered = parse_date(f.get("delivered_on"))
    data = {"vendor_id": vendor["id"] if vendor else None, "patient_name": clean(f.get("patient_name"), 120),
            "dentist_name": clean(f.get("dentist_name"), 120), "clinic_name": clean(f.get("clinic_name"), 150),
            "case_type": clean(f.get("case_type"), 80), "teeth": clean(f.get("teeth"), 80), "units": units,
            "material": clean(f.get("material"), 80), "service_id": service["id"] if service else None, "service": service["name"] if service else "",
            "rate_cents": rate or 0, "rush": 1 if rush else 0, "rush_cents": rush_fee or 0,
            "amount_cents": (rate or 0) * max(units, 0) + (rush_fee or 0),
            "sent_on": sent.isoformat(), "target_on": target.isoformat() if target else None,
            "delivered_on": delivered.isoformat() if delivered else None, "notes": clean(f.get("notes"), 300)}
    src, _, sid = (f.get("source") or "").partition(":")
    data["lab_case_id"] = to_int(sid) if src == "case" else None
    data["lab_work_id"] = to_int(sid) if src == "work" else None
    if not vendor:
        return data, "Choose the designer (add one under Designers & prices first)."
    if not data["patient_name"]:
        return data, "Enter the patient's name."
    if not data["case_type"]:
        return data, "Enter the case (e.g. Crown, Veneers, Onlay)."
    if units < 1 or units > 99:
        return data, "Enter the number of units (1–99)."
    if rate is None or rate < 0:
        return data, "Choose the design service, or enter the price per unit, e.g. 100 or 100.00."
    if rush and (rush_fee is None or rush_fee < 0):
        return data, "Enter the rush fee, e.g. 1000."
    if target and target < sent:
        return data, "The target date can't be before the date sent."
    if delivered and delivered < sent:
        return data, "The date delivered can't be before the date sent."
    return data, None


@bp.route("/", methods=["GET", "POST"])
@login_required
def index():
    _need_any()
    conn = get_db()
    labs = my_labs(conn)
    ids = [l["id"] for l in labs]
    vendors = _vendors(conn)
    if request.method == "POST":
        data, err = _read_job_form(conn, vendors)
        lab_id = to_int(request.form.get("lab_id")) or (ids[0] if len(ids) == 1 else None)
        if lab_id not in ids:
            err = err or "Choose the laboratory."
        if err:
            flash(err, "error")
            return render_template("staff/lab_design/index.html", **_index_ctx(conn, labs, vendors), form=request.form), 400
        data.update(lab_id=lab_id, status="delivered" if data["delivered_on"] else "sent", created_by=g.user.id, created_at=now_str())
        jid = conn.insert("design_jobs", data)
        audit.record("design_job_added", "design_job", jid, f"Case sent for outsourced design: {data['case_type']} × {data['units']}")
        flash("Case added to outsourced design.", "success")
        return redirect(url_for("lab_design.index"))
    if request.args.get("format") == "csv":
        ctx = _index_ctx(conn, labs, vendors)
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["No.", "Designer", "Patient", "Dentist", "Clinic", "Case", "Teeth", "Units", "Material", "Design service", "Price per unit", "Rush fee", "Amount",
                    "Date sent", "Target date", "Date delivered", "Status", "Voucher"])
        for n, j in enumerate(ctx["jobs"], 1):
            w.writerow([n, j["vendor"], j["patient_name"], j["dentist_name"], j["clinic_name"], j["case_type"], j["teeth"], j["units"], j["material"],
                        j["service"], j["rate_cents"] / 100, j["rush_cents"] / 100 if j["rush"] else "", j["amount_cents"] / 100, j["sent_on"], j["target_on"] or "", j["delivered_on"] or "",
                        "Paid" if j["voucher_id"] else STATUS[j["status"]], j["voucher_no"] or ""])
        audit.record("report_exported", "report", None, "Outsourced design list")
        return Response("﻿" + buf.getvalue(), mimetype="text/csv",
                        headers={"Content-Disposition": 'attachment; filename="outsourced-design.csv"', "Cache-Control": "no-store"})
    return render_template("staff/lab_design/index.html", **_index_ctx(conn, labs, vendors), form={})


def _index_ctx(conn, labs, vendors):
    ids = [l["id"] for l in labs]
    show = request.args.get("show") or "open"
    vendor_id = to_int(request.args.get("vendor"))
    q = (request.args.get("q") or "").strip().lower()
    start = parse_date(request.args.get("from"))
    end = parse_date(request.args.get("to"))
    where, args = [f"j.lab_id IN ({_in(ids)})"], list(ids)
    if show == "open":
        where.append("j.status = 'sent'")
    elif show == "unpaid":
        where.append("j.status = 'delivered' AND j.voucher_id IS NULL")
    elif show == "paid":
        where.append("j.voucher_id IS NOT NULL")
    elif show == "cancelled":
        where.append("j.status = 'cancelled'")
    else:
        show = "all"
    if vendor_id:
        where.append("j.vendor_id = ?")
        args.append(vendor_id)
    if q:
        where.append("(LOWER(j.patient_name) LIKE ? OR LOWER(j.clinic_name) LIKE ? OR LOWER(j.dentist_name) LIKE ?)")
        args += [f"%{q}%"] * 3
    period = next((c for c in cutoffs() if c["key"] == request.args.get("period")), None) if show == "unpaid" else None
    if period:
        where.append("j.delivered_on BETWEEN ? AND ?")
        args += [period["start"].isoformat(), period["end"].isoformat()]
    if start:
        where.append("j.sent_on >= ?")
        args.append(start.isoformat())
    if end:
        where.append("j.sent_on <= ?")
        args.append(end.isoformat())
    jobs = conn.all("SELECT j.*, d.name AS vendor, v.number AS voucher_no FROM design_jobs j JOIN design_vendors d ON d.id = j.vendor_id "
                    "LEFT JOIN design_vouchers v ON v.id = j.voucher_id WHERE " + " AND ".join(where)
                    + " ORDER BY CASE WHEN j.status = 'sent' THEN 0 ELSE 1 END, COALESCE(j.target_on, '9999'), j.sent_on DESC, j.id DESC LIMIT 500", args)
    counts = conn.one(f"SELECT SUM(status = 'sent') AS open, SUM(status = 'delivered' AND voucher_id IS NULL) AS unpaid, "
                      f"SUM(CASE WHEN status = 'delivered' AND voucher_id IS NULL THEN amount_cents ELSE 0 END) AS unpaid_amt, "
                      f"SUM(CASE WHEN status = 'delivered' AND voucher_id IS NULL THEN units ELSE 0 END) AS unpaid_units, "
                      f"SUM(status = 'sent' AND target_on < ?) AS late FROM design_jobs WHERE lab_id IN ({_in(ids)})", [today().isoformat(), *ids])
    types, mats = _lists(conn)
    vouchers = conn.all(f"SELECT v.*, d.name AS vendor FROM design_vouchers v JOIN design_vendors d ON d.id = v.vendor_id "
                        f"WHERE v.lab_id IN ({_in(ids)}) ORDER BY v.id DESC LIMIT 15", ids) if _can_pay() else []
    import json
    services = _services(conn, [v["id"] for v in vendors])
    services_json = json.dumps({str(k): [{"id": x["id"], "name": x["name"], "rate": x["rate_cents"] / 100, "rush": x["rush_cents"] / 100} for x in v]
                                for k, v in services.items()})
    return {"labs": labs, "vendors": vendors, "jobs": jobs, "services_json": services_json, "cutoffs": cutoffs(), "period": period, "show": show, "vendor_id": vendor_id, "q": request.args.get("q") or "",
            "start": start, "end": end, "counts": counts, "types": types, "materials": mats, "sources": _sources(conn), "STATUS": STATUS,
            "today": today(), "can_pay": _can_pay(), "vouchers": vouchers, "pay_options": lab_pay_options(conn),
            "total_units": sum(j["units"] for j in jobs), "total_amount": sum(j["amount_cents"] for j in jobs)}


@bp.route("/<int:job_id>", methods=["GET", "POST"])
@login_required
def job(job_id):
    _need_any()
    conn = get_db()
    j = _job(conn, job_id)
    vendors = _vendors(conn, active_only=False)
    if request.method == "POST":
        action = request.form.get("action")
        if j["voucher_id"] and action != "note":
            flash("This case is already paid (voucher). Void the voucher first to change it.", "error")
            return redirect(url_for("lab_design.job", job_id=job_id))
        if action == "delivered":
            d = parse_date(request.form.get("delivered_on")) or today()
            if d.isoformat() < j["sent_on"]:
                flash("The date delivered can't be before the date sent.", "error")
            else:
                conn.update("design_jobs", job_id, {"status": "delivered", "delivered_on": d.isoformat(), "updated_at": now_str()})
                audit.record("design_job_delivered", "design_job", job_id, f"Design delivered {d.isoformat()}")
                flash("Marked as delivered.", "success")
            return redirect(request.form.get("next") or url_for("lab_design.job", job_id=job_id))
        if action == "cancel":
            reason = clean(request.form.get("reason"), 200)
            if not reason:
                flash("Give a reason for cancelling.", "error")
            else:
                conn.update("design_jobs", job_id, {"status": "cancelled", "notes": (j["notes"] + "\n" if j["notes"] else "") + f"Cancelled: {reason}",
                                                    "updated_at": now_str()})
                audit.record("design_job_cancelled", "design_job", job_id, "Outsourced design cancelled", {"reason": reason})
                flash("Case cancelled.", "success")
            return redirect(url_for("lab_design.job", job_id=job_id))
        if action == "reopen" and j["status"] == "cancelled":
            conn.update("design_jobs", job_id, {"status": "delivered" if j["delivered_on"] else "sent", "updated_at": now_str()})
            audit.record("design_job_reopened", "design_job", job_id, "Outsourced design reopened")
            flash("Case reopened.", "success")
            return redirect(url_for("lab_design.job", job_id=job_id))
        data, err = _read_job_form(conn, vendors)
        if err:
            flash(err, "error")
            return render_template("staff/lab_design/job.html", j=j, vendors=vendors, form=request.form, **_job_ctx(conn)), 400
        for k in ("lab_case_id", "lab_work_id"):
            if not request.form.get("source"):
                data.pop(k)
        if j["status"] != "cancelled":
            data["status"] = "delivered" if data["delivered_on"] else "sent"
        data["updated_at"] = now_str()
        conn.update("design_jobs", job_id, data)
        audit.record("design_job_edited", "design_job", job_id, "Outsourced design edited")
        flash("Saved.", "success")
        return redirect(url_for("lab_design.job", job_id=job_id))
    voucher = _voucher(conn, j["voucher_id"]) if j["voucher_id"] else None
    return render_template("staff/lab_design/job.html", j=j, vendors=vendors, form=dict(j), voucher=voucher, **_job_ctx(conn))


def _job_ctx(conn):
    import json
    types, mats = _lists(conn)
    services = _services(conn, [v["id"] for v in _vendors(conn, active_only=False)])
    services_json = json.dumps({str(k): [{"id": x["id"], "name": x["name"], "rate": x["rate_cents"] / 100, "rush": x["rush_cents"] / 100} for x in v]
                                for k, v in services.items()})
    return {"services_json": services_json, "types": types, "materials": mats, "sources": _sources(conn), "STATUS": STATUS, "today": today()}


@bp.route("/designers", methods=["GET", "POST"])
@login_required
def designers():
    _need_billing()
    conn = get_db()
    labs = my_labs(conn)
    ids = [l["id"] for l in labs]
    if request.method == "POST":
        f = request.form
        action = f.get("action") or ""
        vid = to_int(f.get("id"))
        v = conn.one(f"SELECT * FROM design_vendors WHERE id = ? AND lab_id IN ({_in(ids)})", (vid, *ids)) if vid else None
        if vid and not v:
            abort(404)
        back = redirect(url_for("lab_design.designers") + (f"#designer-{vid}" if vid else ""))
        if action in ("hide", "show") and v:
            conn.update("design_vendors", vid, {"active": 1 if action == "show" else 0})
            flash("Designer " + ("shown again." if action == "show" else "hidden from the list."), "success")
            return back
        if action == "prices" and v:
            # the designer's price list: existing rows (edit or hide) and new rows; empty new rows are skipped
            names, rates, rushes, sids = f.getlist("s_name"), f.getlist("s_rate"), f.getlist("s_rush"), f.getlist("s_id")
            keep = set(f.getlist("s_keep"))
            rows = []
            for i, name in enumerate(names):
                name = clean(name, 80)
                rate_raw, rush_raw = (rates[i] if i < len(rates) else "").strip(), (rushes[i] if i < len(rushes) else "").strip()
                sid = to_int(sids[i]) if i < len(sids) else None
                if not sid and not name and not rate_raw:
                    continue
                rate = parse_money(rate_raw) if rate_raw else None
                rush = parse_money(rush_raw) if rush_raw else 0
                if not name or rate is None or rate < 0 or rush is None or rush < 0:
                    flash(f"Price list row {i + 1}: enter the service, the price per unit (e.g. 100) and the rush fee (e.g. 1000, or leave empty).", "error")
                    return back
                rows.append((sid, name, rate, rush, (str(sid) in keep) if sid else True))
            with conn.transaction():
                for order, (sid, name, rate, rush, active) in enumerate(rows):
                    vals = {"name": name, "rate_cents": rate, "rush_cents": rush, "active": 1 if active else 0, "sort_order": order}
                    if sid:
                        if not conn.scalar("SELECT 1 FROM design_vendor_services WHERE id = ? AND vendor_id = ?", (sid, vid)):
                            abort(404)
                        conn.update("design_vendor_services", sid, vals)
                    else:
                        conn.insert("design_vendor_services", {"vendor_id": vid, **vals})
            audit.record("design_prices_saved", "design_vendor", vid, f"Design price list saved for {v['name']}",
                         {"services": [(r[1], r[2], r[3]) for r in rows]})
            flash("Price list saved. New prices are used for cases added from now on.", "success")
            return back
        name = clean(f.get("name"), 120)
        if not name:
            flash("Enter the designer's name.", "error")
            return back
        if v:
            conn.update("design_vendors", vid, {"name": name, "contact": clean(f.get("contact"), 150)})
            audit.record("design_vendor_edited", "design_vendor", vid, f"Designer updated: {name}")
            flash("Designer saved.", "success")
            return back
        lab_id = to_int(f.get("lab_id")) or (ids[0] if len(ids) == 1 else None)
        if lab_id not in ids:
            flash("Choose the laboratory.", "error")
            return back
        vid = conn.insert("design_vendors", {"lab_id": lab_id, "name": name, "contact": clean(f.get("contact"), 150), "active": 1,
                                             "created_at": now_str()})
        audit.record("design_vendor_added", "design_vendor", vid, f"Designer added: {name}")
        flash("Designer added. Now fill in their price list.", "success")
        return redirect(url_for("lab_design.designers") + f"#designer-{vid}")
    rows = conn.all(f"SELECT d.*, (SELECT COUNT(*) FROM design_jobs j WHERE j.vendor_id = d.id AND j.status != 'cancelled') AS jobs, "
                    f"(SELECT COALESCE(SUM(amount_cents), 0) FROM design_jobs j WHERE j.vendor_id = d.id AND j.status = 'delivered' AND j.voucher_id IS NULL) AS unpaid "
                    f"FROM design_vendors d WHERE d.lab_id IN ({_in(ids)}) ORDER BY d.active DESC, d.name", ids)
    return render_template("staff/lab_design/designers.html", rows=rows, labs=labs, DEFAULT_SERVICES=DEFAULT_SERVICES,
                           services=_services(conn, [r["id"] for r in rows], active_only=False))


@bp.route("/vouchers", methods=["POST"])
@login_required
def voucher_create():
    """Pay a designer for the ticked delivered cases: one voucher, saved as a lab expense too."""
    _need_billing()
    conn = get_db()
    ids = _lab_ids()
    job_ids = [to_int(x) for x in request.form.getlist("job_id") if to_int(x)]
    back = redirect(url_for("lab_design.index", show="unpaid"))
    if not job_ids:
        flash("Tick the delivered cases to pay.", "error")
        return back
    jobs = conn.all(f"SELECT * FROM design_jobs WHERE id IN ({_in(job_ids)}) AND lab_id IN ({_in(ids)})", [*job_ids, *ids])
    if len(jobs) != len(set(job_ids)):
        abort(404)
    if any(j["status"] != "delivered" or j["voucher_id"] for j in jobs):
        flash("Only delivered cases that aren't paid yet can go on a voucher.", "error")
        return back
    if len({j["vendor_id"] for j in jobs}) > 1 or len({j["lab_id"] for j in jobs}) > 1:
        flash("One voucher is for one designer: tick cases of the same designer.", "error")
        return back
    pay = lab_parse_pay(request.form.get("paid_with"), conn)
    if not pay:
        flash("Choose how the designer is paid.", "error")
        return back
    issued = parse_date(request.form.get("issued_on")) or today()
    if issued > today():
        flash("The voucher date can't be in the future.", "error")
        return back
    vendor = conn.one("SELECT * FROM design_vendors WHERE id = ?", (jobs[0]["vendor_id"],))
    total, units = sum(j["amount_cents"] for j in jobs), sum(j["units"] for j in jobs)
    if total <= 0:
        flash("The ticked cases add up to ₱0. Set the price per unit first.", "error")
        return back
    lab_id = jobs[0]["lab_id"]
    period = next((c for c in cutoffs() if c["key"] == request.form.get("period")), None)
    with conn.transaction():
        seq = (conn.scalar("SELECT COUNT(*) FROM design_vouchers WHERE substr(issued_on, 1, 4) = ?", (str(issued.year),)) or 0) + 1
        number = f"DV-{issued.year}-{seq:04d}"
        while conn.scalar("SELECT 1 FROM design_vouchers WHERE number = ?", (number,)):
            seq += 1
            number = f"DV-{issued.year}-{seq:04d}"
        exp = conn.insert("lab_expenses", {"lab_id": lab_id, "expense_date": issued.isoformat(), "category": "Outsourced design",
                                           "item": f"Design, {units} unit{'s' if units != 1 else ''}", "description": f"Payment voucher {number}",
                                           "qty": units, "unit_price_cents": None, "amount_cents": total, "payee": vendor["name"],
                                           "method": pay[0], "account": pay[1], "reference": clean(request.form.get("reference"), 80) or number,
                                           "notes": "", "created_by": g.user.id, "created_at": now_str()})
        vid = conn.insert("design_vouchers", {"number": number, "lab_id": lab_id, "vendor_id": vendor["id"], "issued_on": issued.isoformat(),
                                              "units": units, "total_cents": total, "method": pay[0], "account": pay[1],
                                              "reference": clean(request.form.get("reference"), 80), "notes": clean(request.form.get("notes"), 300),
                                              "period_from": min(j["delivered_on"] for j in jobs) if not period else period["start"].isoformat(),
                                              "period_to": max(j["delivered_on"] for j in jobs) if not period else period["end"].isoformat(),
                                              "expense_id": exp, "created_by": g.user.id, "created_at": now_str()})
        conn.execute(f"UPDATE design_jobs SET voucher_id = ?, updated_at = ? WHERE id IN ({_in(job_ids)})", (vid, now_str(), *job_ids))
    audit.record("design_voucher_issued", "design_voucher", vid, f"Payment voucher {number} for {vendor['name']}: {units} units",
                 {"total_cents": total, "jobs": job_ids})
    flash(f"Voucher {number} made. Print it and have the designer sign it as received.", "success")
    return redirect(url_for("lab_design.voucher", voucher_id=vid))


@bp.route("/vouchers/<int:voucher_id>", methods=["GET", "POST"])
@login_required
def voucher(voucher_id):
    _need_billing()
    conn = get_db()
    v = _voucher(conn, voucher_id)
    if request.method == "POST":
        action = request.form.get("action")
        if action == "void" and v["status"] == "issued":
            reason = clean(request.form.get("reason"), 200)
            if not reason:
                flash("Give a reason for voiding the voucher.", "error")
                return redirect(url_for("lab_design.voucher", voucher_id=voucher_id))
            with conn.transaction():
                conn.update("design_vouchers", voucher_id, {"status": "void", "void_reason": reason, "voided_by": g.user.id, "voided_at": now_str()})
                conn.execute("UPDATE design_jobs SET voucher_id = NULL, updated_at = ? WHERE voucher_id = ?", (now_str(), voucher_id))
                if v["expense_id"]:
                    conn.execute("UPDATE lab_expenses SET status = 'void', void_reason = ?, voided_by = ?, voided_at = ? WHERE id = ?",
                                 (f"Voucher {v['number']} voided: {reason}", g.user.id, now_str(), v["expense_id"]))
            audit.record("design_voucher_voided", "design_voucher", voucher_id, f"Payment voucher {v['number']} voided", {"reason": reason})
            flash("Voucher voided. Its cases are unpaid again, and its lab expense was voided.", "success")
        elif action == "proof":
            f = request.files.get("proof")
            if not f or not f.filename:
                flash("Choose the GCash or bank screenshot (or PDF) of the payment.", "error")
            else:
                from ..uploads import IMAGE_TYPES, save_document, save_private_photo, sniff
                head = f.stream.read(16)
                f.stream.seek(0)
                if sniff(head) in IMAGE_TYPES:
                    stored, err = save_private_photo(f, "design-vouchers")
                else:
                    stored, _m, _s, _o, err = save_document(f)
                if err:
                    flash(err, "error")
                else:
                    conn.update("design_vouchers", voucher_id, {"proof_stored": stored})
                    audit.record("design_voucher_proof", "design_voucher", voucher_id, f"Proof of payment added to voucher {v['number']}")
                    flash("Proof of payment saved. It is added to the payment receipt.", "success")
        elif action == "signed":
            f = request.files.get("signed")
            if not f or not f.filename:
                flash("Take a picture of the voucher signed by the designer.", "error")
            else:
                from ..uploads import IMAGE_TYPES, save_document, save_private_photo, sniff
                head = f.stream.read(16)
                f.stream.seek(0)
                if sniff(head) in IMAGE_TYPES:
                    stored, err = save_private_photo(f, "design-vouchers")
                else:
                    stored, _m, _s, _o, err = save_document(f)
                if err:
                    flash(err, "error")
                else:
                    conn.update("design_vouchers", voucher_id, {"signed_stored": stored})
                    if v["expense_id"]:
                        conn.execute("UPDATE lab_expenses SET receipt_stored = ? WHERE id = ?", (stored, v["expense_id"]))
                    audit.record("design_voucher_signed", "design_voucher", voucher_id, f"Signed copy of voucher {v['number']} uploaded")
                    flash("Signed voucher saved.", "success")
        return redirect(url_for("lab_design.voucher", voucher_id=voucher_id))
    jobs = conn.all("SELECT * FROM design_jobs WHERE voucher_id = ? ORDER BY sent_on, id", (voucher_id,))
    if v["status"] == "void":
        jobs = []
    return render_template("staff/lab_design/voucher.html", v=v, jobs=jobs, lab=_lab_header(conn, v["lab_id"]),
                           pay_label=lab_pay_label(v["method"], v["account"]), short_name=short_name,
                           printing=request.args.get("print") == "1")


@bp.route("/vouchers/<int:voucher_id>/receipt.pdf")
@login_required
def voucher_receipt(voucher_id):
    """The payment receipt to send to the designer (PDF), with the proof of payment picture if there is one."""
    _need_billing()
    from ..design_receipt_pdf import render_receipt
    from ..uploads import document_path
    conn = get_db()
    v = _voucher(conn, voucher_id)
    if v["status"] != "issued":
        abort(404)
    jobs = conn.all("SELECT * FROM design_jobs WHERE voucher_id = ? ORDER BY sent_on, id", (voucher_id,))
    proof = None
    if v["proof_stored"] and not v["proof_stored"].lower().endswith(".pdf"):
        proof = document_path(v["proof_stored"])
    pdf = render_receipt(v, jobs, _lab_header(conn, v["lab_id"]), lab_pay_label(v["method"], v["account"]), short_name, proof)
    audit.record("design_receipt_pdf", "design_voucher", voucher_id, f"Payment receipt {v['number']} downloaded")
    return Response(pdf, mimetype="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="payment-receipt-{v["number"]}.pdf"', "Cache-Control": "private, no-store"})


@bp.route("/vouchers/<int:voucher_id>/file/<kind>")
@login_required
def voucher_file(voucher_id, kind):
    _need_billing()
    from ..uploads import document_path
    v = _voucher(get_db(), voucher_id)
    stored = {"signed": v["signed_stored"], "proof": v["proof_stored"]}.get(kind)
    if not stored:
        abort(404)
    resp = send_file(document_path(stored), max_age=0)
    resp.headers["Cache-Control"] = "private, no-store"
    return resp
