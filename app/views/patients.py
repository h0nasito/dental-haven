"""Patient profiles, medical/dental history, clinical notes, procedures, treatment plans and documents."""
from __future__ import annotations

import json

import re

from flask import Blueprint, abort, flash, g, redirect, render_template, request, jsonify, send_file, url_for

from .. import audit
from ..auth import require
from ..db import get_db
from ..patient_search import best_first, name_match
from ..permissions import can_see_clinical, can_see_patient, patient_scope
from ..uploads import document_path, save_document
from ..util import clean, now_str, parse_date, parse_money, to_int, today
from .common import branches_for_user, dentists, paginate, services

bp = Blueprint("patients", __name__, url_prefix="/staff/patients")

PROFILE_FIELDS = ["first_name", "middle_name", "last_name", "occupation", "civil_status", "emergency_contact", "emergency_phone", "birth_date", "sex", "phone", "email", "address", "preferred_branch_id",
                  "consent_privacy", "consent_marketing", "contact_sms", "contact_email", "contact_messenger",
                  "opt_out_all", "news_opt_out", "preferred_channel", "admin_notes"]
HISTORY_FIELDS = ["medical_conditions", "allergies", "medications", "dental_history", "other_notes"]
DOC_CATEGORIES = {
    "xray": ("X-ray / imaging", True), "lab": ("Lab / prosthesis record", True), "referral": ("Referral letter", True),
    "clinical_photo": ("Clinical photo", True), "consent_form": ("Signed consent form", False),
    "id": ("ID / HMO card", False), "other": ("Other", True),
}
PLAN_STATUSES = ["draft", "presented", "accepted", "in_progress", "completed", "declined"]
ITEM_STATUSES = ["pending", "scheduled", "done", "declined"]
CONTACT_FIELDS = ["phone", "email", "emergency_contact", "emergency_phone"]
PHONE_RE = re.compile(r"^[0-9+()\-\s]{7,20}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def next_chart_no(conn) -> str:
    n = (conn.scalar("SELECT MAX(id) FROM patients") or 0) + 1
    while conn.one("SELECT id FROM patients WHERE chart_no = ?", (f"DH-{n:06d}",)):
        n += 1
    return f"DH-{n:06d}"


def _load(patient_id):
    conn = get_db()
    if not can_see_patient(conn, g.user, patient_id):
        # don't reveal whether the record exists
        abort(404 if not conn.one("SELECT id FROM patients WHERE id = ?", (patient_id,)) else 403)
    return conn.one("SELECT p.*, b.name AS preferred_branch FROM patients p LEFT JOIN branches b ON b.id = p.preferred_branch_id "
                    "WHERE p.id = ?", (patient_id,))


def _require_clinical(patient_id, edit=False, perm=None):
    if not can_see_clinical(get_db(), g.user, patient_id):
        abort(403)
    if edit and not g.user.can(perm or "clinical.edit"):
        abort(403)


# ---------------------------------------------------------------------------
# List / search
# ---------------------------------------------------------------------------

@bp.route("/", methods=["GET", "POST"])
@require("patients.view")
def index():
    conn = get_db()
    frag, params = patient_scope(g.user, "p")
    q = clean(request.form.get("q"), 80) if request.method == "POST" else ""
    show = request.args.get("show", "")
    can_delete = g.user.can("patients.delete")
    if show not in ("incomplete", "deleted") or (show == "deleted" and not can_delete):
        show = ""
    per = to_int(request.args.get("per")) if request.args.get("per") in ("30", "100", "200") else 30
    where, args = [frag, "p.active = 0" if show == "deleted" else "p.active = 1"], list(params)
    if show == "incomplete":
        # first or last name without a single letter, e.g. ",,", "-", "...", "'@@@"
        where.append("(NOT lower(p.first_name) GLOB '*[a-z]*' OR NOT lower(p.last_name) GLOB '*[a-z]*')")
    order, order_args = "p.last_name, p.first_name", []
    if q:
        cond, cargs = _search_cond(q)
        where.append(cond)
        args += cargs
        order, order_args = best_first(q)
    total = conn.scalar(f"SELECT COUNT(*) FROM patients p WHERE {' AND '.join(where)}", args)
    pg = paginate(total, per)
    rows = conn.all(
        "SELECT p.*, b.name AS branch, du.name AS deleted_by_name, "
        "(SELECT MAX(start_at) FROM appointments a WHERE a.patient_id = p.id AND a.status = 'completed') AS last_visit, "
        "(SELECT MIN(start_at) FROM appointments a WHERE a.patient_id = p.id AND a.status IN ('requested','confirmed') AND a.start_at >= ?) AS next_visit "
        f"FROM patients p LEFT JOIN branches b ON b.id = p.preferred_branch_id LEFT JOIN users du ON du.id = p.deleted_by "
        f"WHERE {' AND '.join(where)} "
        + ("ORDER BY p.deleted_at DESC, p.id DESC" if show == "deleted" else f"ORDER BY {order}")
        + " LIMIT ? OFFSET ?", [today().isoformat(), *args, *([] if show == "deleted" else order_args), pg["limit"], pg["offset"]])
    return render_template("staff/patients/index.html", rows=rows, pg=pg, q=q, show=show, per=per, can_delete=can_delete)


def _search_cond(q: str) -> tuple[str, list]:
    """Name / chart number (word by word), plus mobile or email for users allowed to see contact details
    (otherwise a search would reveal them), plus the old MyMedsPH id."""
    cond, args = name_match(q)
    like = f"%{q.lower().strip()}%"
    extra, eargs = "p.legacy_id = ?", [q.strip()]
    if g.user.can("patients.contact"):
        digits = "".join(ch for ch in q if ch.isdigit())
        extra += " OR lower(p.email) LIKE ?"
        eargs.append(like)
        if len(digits) >= 4:
            extra += " OR replace(replace(replace(p.phone, ' ', ''), '-', ''), '+63', '0') LIKE ?"
            eargs.append(f"%{digits[-10:] if len(digits) > 10 else digits}%")
    return f"({cond} OR {extra})", [*args, *eargs]


@bp.route("/suggest", methods=["POST"])
@require("patients.view")
def suggest():
    """Names suggested while typing in the patient search. POST, so names never end up in web addresses or server logs."""
    conn = get_db()
    q = clean(request.form.get("q"), 80)
    if len(q.strip()) < 2:
        return jsonify(results=[])
    frag, params = patient_scope(g.user, "p")
    cond, cargs = _search_cond(q)
    order, oargs = best_first(q)
    rows = conn.all(f"SELECT p.id, p.first_name, p.middle_name, p.last_name, p.chart_no, b.name AS branch FROM patients p "
                    f"LEFT JOIN branches b ON b.id = p.preferred_branch_id WHERE {frag} AND p.active = 1 AND {cond} ORDER BY {order} LIMIT 8",
                    [*params, *cargs, *oargs])
    resp = jsonify(results=[{"id": r["id"], "name": f"{r['last_name']}, {r['first_name']}" + (f" {r['middle_name'][:1]}." if r["middle_name"] else ""),
                             "chart_no": r["chart_no"] or "", "branch": r["branch"] or "",
                             "url": url_for("patients.detail", patient_id=r["id"])} for r in rows])
    resp.headers["Cache-Control"] = "no-store"
    return resp


@bp.route("/bulk", methods=["POST"])
@require("patients.view")
def bulk():
    """Delete (archive) or restore several patients at once, e.g. to clean up junk records after an import."""
    conn = get_db()
    action = request.form.get("action")
    back = request.form.get("next") or url_for("patients.index")
    if not back.startswith("/staff/patients"):
        back = url_for("patients.index")
    if action == "delete" and not g.user.can("patients.delete"):
        abort(403)
    if action == "restore" and not g.user.can("users.manage"):
        abort(403)
    if action not in ("delete", "restore", "merge"):
        abort(400)
    ids = sorted({i for i in (to_int(x) for x in request.form.getlist("ids")) if i})[:500]
    if action == "merge":
        if len(ids) != 2:
            flash("Tick exactly two records of the same patient to merge them.", "error")
            return redirect(back)
        return redirect(url_for("patients.merge", a=ids[0], b=ids[1]))
    if not ids:
        flash("Tick at least one patient first.", "error")
        return redirect(back)
    reason = clean(request.form.get("reason"), 300)
    if action == "delete" and not reason:
        flash("Give a reason for deleting these patients (e.g. “Junk records from the MyMedsPH import”).", "error")
        return redirect(back)
    frag, params = patient_scope(g.user, "p")
    marks = ",".join("?" * len(ids))
    rows = conn.all(f"SELECT p.id, p.chart_no FROM patients p WHERE p.id IN ({marks}) AND p.active = ? AND {frag}",
                    [*ids, 1 if action == "delete" else 0, *params])
    with conn.transaction():
        for r in rows:
            if action == "delete":
                conn.execute("UPDATE patients SET active = 0, deleted_at = ?, deleted_by = ?, deleted_reason = ?, updated_at = ? WHERE id = ?",
                             (now_str(), g.user.id, reason, now_str(), r["id"]))
                conn.execute("UPDATE reminders SET status = 'cancelled', result_note = 'Patient deleted' WHERE patient_id = ? AND status = 'pending'",
                             (r["id"],))
                audit.record("patient_deleted", "patient", r["id"], f"Deleted patient {r['chart_no']}", {"reason": reason, "bulk": True})
            else:
                conn.execute("UPDATE patients SET active = 1, deleted_at = NULL, deleted_by = NULL, deleted_reason = '', updated_at = ? WHERE id = ?",
                             (now_str(), r["id"]))
                audit.record("patient_restored", "patient", r["id"], f"Restored patient {r['chart_no']}", {"bulk": True})
    n = len(rows)
    flash((f"Deleted {n} patient(s). Their records are archived; a super admin can restore them under Deleted patients."
           if action == "delete" else f"Restored {n} patient(s)."), "success")
    return redirect(back)


# ---------------------------------------------------------------------------
# Create / edit profile
# ---------------------------------------------------------------------------

def _profile_from_form(form):
    return {
        "first_name": clean(form.get("first_name"), 80), "last_name": clean(form.get("last_name"), 80),
        "middle_name": clean(form.get("middle_name"), 80), "occupation": clean(form.get("occupation"), 120),
        "civil_status": clean(form.get("civil_status"), 40), "emergency_contact": clean(form.get("emergency_contact"), 120),
        "emergency_phone": clean(form.get("emergency_phone"), 25),
        "birth_date": clean(form.get("birth_date"), 10) or None, "sex": clean(form.get("sex"), 20),
        "phone": clean(form.get("phone"), 25), "email": clean(form.get("email"), 200).lower(),
        "address": clean(form.get("address"), 300), "preferred_branch_id": to_int(form.get("preferred_branch_id")),
        "consent_privacy": 1 if form.get("consent_privacy") else 0,
        "consent_marketing": 1 if form.get("consent_marketing") else 0,
        "contact_sms": 1 if form.get("contact_sms") else 0, "contact_email": 1 if form.get("contact_email") else 0,
        "contact_messenger": 1 if form.get("contact_messenger") else 0, "opt_out_all": 1 if form.get("opt_out_all") else 0,
        "news_opt_out": 1 if form.get("news_opt_out") else 0,
        "preferred_channel": form.get("preferred_channel") if form.get("preferred_channel") in ("sms", "email", "messenger", "call") else "",
        "admin_notes": clean(form.get("admin_notes"), 1000),
    }


def _validate_profile(v):
    errors = {}
    if not v["first_name"]:
        errors["first_name"] = "Enter a first name."
    if not v["last_name"]:
        errors["last_name"] = "Enter a last name."
    if v["birth_date"]:
        d = parse_date(v["birth_date"])
        if not d or d > today() or d.year < 1900:
            errors["birth_date"] = "Enter a valid date of birth."
    if v["phone"] and not PHONE_RE.match(v["phone"]):
        errors["phone"] = "Check the mobile number."
    if v["email"] and not EMAIL_RE.match(v["email"]):
        errors["email"] = "Check the email address."
    if not v["preferred_branch_id"] or not g.user.in_branch(v["preferred_branch_id"]):
        errors["preferred_branch_id"] = "Choose one of your branches."
    if v["contact_sms"] and not v["phone"]:
        errors["contact_sms"] = "Add a mobile number to allow SMS."
    if v["contact_email"] and not v["email"]:
        errors["contact_email"] = "Add an email to allow email."
    return errors


@bp.route("/new", methods=["GET", "POST"])
@require("patients.manage")
def new():
    conn = get_db()
    v = {f: "" for f in PROFILE_FIELDS}
    v.update({"preferred_branch_id": g.user.active_branch_id or (g.user.branch_ids[0] if g.user.branch_ids else None),
              "consent_privacy": 0, "contact_sms": 0, "contact_email": 0, "contact_messenger": 0, "opt_out_all": 0,
              "consent_marketing": 0, "news_opt_out": 0})
    # pre-filled from another page (e.g. Move to Branch cases): name and branch
    for k in ("first_name", "last_name"):
        if request.args.get(k):
            v[k] = clean(request.args.get(k), 80).title()
    if to_int(request.args.get("branch")) in g.user.branch_ids:
        v["preferred_branch_id"] = to_int(request.args.get("branch"))
    errors = {}
    if request.method == "POST":
        v = _profile_from_form(request.form)
        errors = _validate_profile(v)
        if not errors:
            dup = conn.one("SELECT id FROM patients WHERE lower(first_name) = lower(?) AND lower(last_name) = lower(?) "
                           "AND (birth_date = ? OR (phone != '' AND phone = ?))",
                           (v["first_name"], v["last_name"], v["birth_date"] or "-", v["phone"] or "-"))
            if dup and not request.form.get("confirm_duplicate"):
                errors["_form"] = ["A patient with the same name and birth date or phone already exists. Check the list "
                                   "first, or tick 'This is a different person' to continue."]
                errors["_dup"] = True
        if not errors:
            data = dict(v)
            data.update({"chart_no": next_chart_no(conn), "source": "staff", "created_at": now_str(),
                         "created_by": g.user.id, "updated_at": now_str(),
                         "consent_privacy_at": now_str() if v["consent_privacy"] else None})
            with conn.transaction():
                pid = conn.insert("patients", data)
                conn.execute("INSERT INTO patient_history (patient_id, updated_at, updated_by) VALUES (?, ?, ?)",
                             (pid, now_str(), g.user.id))
                audit.record("patient_created", "patient", pid, f"Registered {data['chart_no']}", branch_id=v["preferred_branch_id"])
            flash("Patient registered.", "success")
            if request.args.get("then") == "labmove" and to_int(request.args.get("work")):
                return redirect(url_for("lab_works.work_move", work_id=to_int(request.args.get("work")), q=data["chart_no"]))
            if request.args.get("then") == "book" and g.user.can("appointments.manage"):
                return redirect(url_for("sched.appointment_new", patient_id=pid))
            return redirect(url_for("patients.detail", patient_id=pid))
    return render_template("staff/patients/form.html", v=v, errors=errors, p=None, branches=branches_for_user(g.user))


@bp.route("/<int:patient_id>/edit", methods=["GET", "POST"])
@require("patients.manage")
def edit(patient_id):
    conn = get_db()
    p = _load(patient_id)
    v = dict(p)
    errors = {}
    if request.method == "POST":
        v = _profile_from_form(request.form)
        if not g.user.can("patients.contact"):
            for k in CONTACT_FIELDS:  # fields weren't shown, so keep what's stored
                v[k] = p[k]
        errors = _validate_profile(v)
        if not errors:
            changes = audit.diff(dict(p), v, PROFILE_FIELDS)
            if changes:
                upd = dict(v)
                upd["updated_at"] = now_str()
                if v["consent_privacy"] and not p["consent_privacy"]:
                    upd["consent_privacy_at"] = now_str()
                conn.update("patients", patient_id, upd)
                audit.record("patient_updated", "patient", patient_id, "Updated profile: " + ", ".join(changes), changes,
                             v["preferred_branch_id"])
                if "opt_out_all" in changes and v["opt_out_all"]:
                    conn.execute("UPDATE reminders SET status='skipped_opt_out', result_note='Patient opted out' "
                                 "WHERE patient_id = ? AND status = 'pending'", (patient_id,))
            flash("Profile saved.", "success")
            return redirect(url_for("patients.detail", patient_id=patient_id))
    return render_template("staff/patients/form.html", v=v, errors=errors, p=p, branches=branches_for_user(g.user))


# ---------------------------------------------------------------------------
# Detail
# ---------------------------------------------------------------------------

def _age(birth):
    from ..util import parse_date
    b = parse_date(birth) if birth else None
    if not b:
        return None
    t = today()
    return t.year - b.year - ((t.month, t.day) < (b.month, b.day))


def svc_key(text) -> str:
    """A service name for matching a procedure with its bill line: lower case, the part before " · ", without a trailing
    dash or extra spaces ("Oral Prophylaxis (Moderate) -" = "Oral prophylaxis (moderate)")."""
    t = (text or "").split("\n", 1)[0].split(" · ")[0]
    return re.sub(r"\s+", " ", t).strip().rstrip("-–—:").strip().lower()


def progress_groups(conn, patient_id, procedures, notes):
    """Progress notes grouped like a visit log: one row per date + dentist, with the procedures done (priced from the
    invoice line with the same dentist, date and service or description), other billed lines, and clinical notes."""
    groups = {}

    def grp(day, dentist, branch=""):
        key = (day or "", dentist or "")
        gr = groups.setdefault(key, {"date": day, "dentist": dentist, "branches": set(), "lines": [], "notes": [], "invoices": {}, "procs": [],
                                     "billed": [], "made_by": []})
        if branch:
            gr["branches"].add(branch)
        return gr

    items = conn.all("SELECT ii.*, COALESCE(ii.done_on, substr(i.issued_at, 1, 10), substr(i.created_at, 1, 10)) AS day, i.number, i.id AS inv_id, i.status AS inv_status, u.name AS dentist, b.name AS branch FROM invoice_items ii "
                     "JOIN invoices i ON i.id = ii.invoice_id LEFT JOIN users u ON u.id = ii.dentist_id JOIN branches b ON b.id = i.branch_id "
                     "WHERE i.patient_id = ? AND i.status != 'void'", (patient_id,))
    pool = {}
    for it in items:
        it = dict(it)
        pool.setdefault((it["day"] or "", it["dentist"] or ""), []).append(it)
    branch_names = {b["id"]: b["name"] for b in conn.all("SELECT id, name FROM branches")}
    xray_nums = {r["id"]: dict(r) for r in conn.all("SELECT id, number, status FROM xrays WHERE patient_id = ?", (patient_id,))}
    # MyMedsPH visits come without a dentist: show the one on that day's bill (one dentist that day, or the same procedure)
    billed_by: dict[str, list] = {}
    for it in items:
        if it["dentist"]:
            billed_by.setdefault(it["day"] or "", []).append((svc_key(it["description"]), it["dentist"]))

    def who_did(pr, day, first):
        if pr["dentist"] or not pr["legacy_key"]:
            return pr["dentist"]
        lines = billed_by.get(day, [])
        names = {n for _, n in lines}
        if len(names) == 1:
            return next(iter(names))
        f = svc_key(first)
        return next((n for w, n in lines if w and f and (w.startswith(f) or f.startswith(w))), None)

    for pr in procedures:
        if pr["status"] != "completed":
            continue
        day = (pr["performed_at"] or pr["created_at"])[:10]
        first, _, extra = (pr["description"] or "").partition("\n")
        extra = extra.strip()
        who = who_did(pr, day, first)
        gr = grp(day, who, branch_names.get(pr["branch_id"], ""))
        price, inv = None, None
        # imported visits: "service\nnote" (MyMedsPH repeats the visit's note on every procedure: show it once)
        tooth = (pr["tooth"] or "").replace(" ", "")
        matches = [it for it in ([] if pr["xray_id"] else pool.get((day, who or ""), [])) if not it.get("_used") and (
            (pr["service_id"] and it["service_id"] == pr["service_id"]) or svc_key(it["description"]) == svc_key(first))]
        if tooth:          # the line for the same tooth first (two rebrackets on #44 and #45 keep their own prices)
            matches.sort(key=lambda it: (it.get("tooth") or "").replace(" ", "") != tooth)
        if matches:
            it = matches[0]
            it["_used"] = True
            price, inv = it["amount_cents"], it
        if inv:
            gr["invoices"][inv["inv_id"]] = inv["number"] or "Draft invoice"
            gr["branches"].add(inv["branch"])
        gr["lines"].append({"text": first, "tooth": pr["tooth"], "price": price, "proc": pr,
                            "xray": xray_nums.get(pr["xray_id"]) if pr["xray_id"] else None})
        if extra and extra not in gr.setdefault("visit_notes_text", []):
            gr["visit_notes_text"].append(extra)
        gr["procs"].append(pr)
    paid_by_inv: dict[int, int] = {}
    for (day, dentist), its in pool.items():
        for it in its:
            if it.get("_used"):
                continue
            gr = grp(day, dentist, it["branch"])
            gr["lines"].append({"text": it["description"], "tooth": "", "price": it["amount_cents"], "proc": None})
            if it["inv_id"] not in paid_by_inv:
                paid_by_inv[it["inv_id"]] = conn.scalar("SELECT COUNT(*) FROM payments WHERE invoice_id = ? AND status = 'valid'", (it["inv_id"],)) or 0
            gr["billed"].append({"item_id": it["id"], "inv_id": it["inv_id"], "number": it["number"], "status": it["inv_status"],
                                 "text": it["description"], "unit": it["unit_price_cents"], "has_pay": bool(paid_by_inv[it["inv_id"]])})
            gr["invoices"][it["inv_id"]] = it["number"] or "Draft invoice"
    from_visit = {r["note_id"]: (r["visit_date"], r["dentist"]) for r in conn.all(
        "SELECT v.note_id, v.visit_date, u.name AS dentist FROM visit_notes v LEFT JOIN users u ON u.id = v.dentist_id "
        "WHERE v.patient_id = ? AND v.note_id IS NOT NULL", (patient_id,))}
    for n in notes:
        if n["id"] in from_visit:
            day, who = from_visit[n["id"]]
        elif n["visit_date"]:                      # added later to an existing row ("Add note" in the row's ⋯ menu)
            day, who = n["visit_date"], n["visit_dentist"] or ""
        else:
            day, who = (n["appt_at"] or n["created_at"])[:10], n["author"]
        gr_ = grp(day, who)
        gr_["notes"].append(n)
        if n["author"] and n["author"] not in gr_["made_by"]:
            gr_["made_by"].append(n["author"])
    docs, by_visit = {}, {}
    for d in conn.all("SELECT substr(uploaded_at, 1, 10) AS day, visit_note_id, COUNT(*) AS n FROM patient_documents WHERE patient_id = ? "
                      "GROUP BY day, visit_note_id", (patient_id,)):
        if d["visit_note_id"]:
            by_visit[d["visit_note_id"]] = by_visit.get(d["visit_note_id"], 0) + d["n"]
        else:
            docs[d["day"]] = docs.get(d["day"], 0) + d["n"]
    for vn in conn.all("SELECT v.id, v.visit_date, v.recall_date, v.recall_reason, v.recalls_json, v.signature_name, v.invoice_id, u.name AS dentist, "
                       "b.name AS branch, cu.name AS made_by FROM visit_notes v LEFT JOIN users u ON u.id = v.dentist_id "
                       "LEFT JOIN branches b ON b.id = v.branch_id LEFT JOIN users cu ON cu.id = v.created_by "
                       "WHERE v.patient_id = ? AND v.status = 'saved' AND v.cancelled_at IS NULL", (patient_id,)):
        gr = grp(vn["visit_date"], vn["dentist"], vn["branch"] or "")
        vn = dict(vn)
        vn["recalls"] = json.loads(vn["recalls_json"]) if vn["recalls_json"] else (
            [{"date": vn["recall_date"], "reason": vn["recall_reason"]}] if vn["recall_date"] else [])
        gr.setdefault("visits", []).append(vn)
        if vn["made_by"] and vn["made_by"] not in gr["made_by"]:
            gr["made_by"].insert(0, vn["made_by"])
    out = sorted(groups.values(), key=lambda x: (x["date"] or "", x["dentist"] or ""), reverse=True)
    for gr in out:
        gr["attachments"] = docs.get(gr["date"], 0) + sum(by_visit.get(v["id"], 0) for v in gr.get("visits", []))
        gr["branch"] = ", ".join(sorted(b for b in gr["branches"] if b))
    # Leave out rows with nothing left to show, e.g. a progress note whose bill was voided (no procedures, notes,
    # files, recall or patient signature). The voided bill itself stays under Bills ("Show voided bills").
    return [gr for gr in out if gr["lines"] or gr["notes"] or gr["attachments"]
            or any(v["recall_date"] or v["signature_name"] for v in gr.get("visits", []))]


@bp.route("/<int:patient_id>")
@require("patients.view")
def detail(patient_id):
    conn = get_db()
    p = _load(patient_id)
    tab = request.args.get("tab", "profile")
    tab = {"overview": "profile", "clinical": "notes"}.get(tab, tab)
    if tab not in ("profile", "notes", "plans", "chart", "billing", "rx", "certs", "xray", "documents", "remarks", "diagnosis", "lab", "changes", "consents"):
        tab = "profile"
    clinical = can_see_clinical(conn, g.user, patient_id)
    if tab in ("notes", "plans", "chart", "rx", "certs", "diagnosis") and not clinical:
        abort(403)
    ctx = {"p": p, "tab": tab, "clinical": clinical}
    appt_where = "a.patient_id = ?"
    appt_params = [patient_id]
    if g.user.role == "dentist":
        pass  # dentists see the visit list for assigned patients
    elif not g.user.is_super_admin:
        marks = ",".join("?" for _ in g.user.branch_ids) or "NULL"
        appt_where += f" AND a.branch_id IN ({marks})"
        appt_params += g.user.branch_ids
    ctx["appointments"] = conn.all(
        "SELECT a.*, s.name AS service, u.name AS dentist, b.name AS branch FROM appointments a JOIN services s ON s.id = a.service_id "
        f"LEFT JOIN users u ON u.id = a.dentist_id JOIN branches b ON b.id = a.branch_id WHERE {appt_where} ORDER BY a.start_at DESC LIMIT 50",
        appt_params)
    from .leads import auto_close_booked
    auto_close_booked(conn, patient_id)
    ctx["followups"] = conn.all("SELECT f.*, u.name AS assignee FROM follow_ups f LEFT JOIN users u ON u.id = f.assignee_id "
                                "WHERE f.patient_id = ? ORDER BY f.status, f.due_at LIMIT 30", (patient_id,)) \
        if g.user.can("followups.view") else []
    if g.user.can("quotes.view"):
        ctx["quotes"] = conn.all("SELECT q.*, u.name AS dentist, b.name AS branch FROM quotations q JOIN branches b ON b.id = q.branch_id "
                                 "LEFT JOIN users u ON u.id = q.dentist_id WHERE q.patient_id = ? ORDER BY q.id DESC LIMIT 20", (patient_id,))
    if g.user.can("billing.view"):
        ctx["invoices"] = conn.all(
            "SELECT i.*, b.name AS branch, (SELECT COALESCE(SUM(CASE WHEN kind='payment' THEN amount_cents ELSE -amount_cents END),0) "
            "FROM payments WHERE invoice_id = i.id AND status = 'valid') AS paid, u.name AS created_by_name FROM invoices i "
            "JOIN branches b ON b.id = i.branch_id LEFT JOIN users u ON u.id = i.created_by "
            "WHERE i.patient_id = ? ORDER BY COALESCE(i.issued_at, substr(i.created_at, 1, 10)) DESC, i.id DESC", (patient_id,))
        # bills with a balance first (newest first), then the rest by date
        ctx["invoices"] = sorted(ctx["invoices"], key=lambda i: not (i["status"] not in ("void", "draft") and i["total_cents"] - i["paid"] > 0))
        if tab == "billing":
            from ..billing import commission_dentists, invoice_commission_info
            ctx["to_bill"] = notes_to_bill(conn, g.user.branch_ids, patient_id)
            ctx["comm_dentists"] = commission_dentists(conn)
            for inv in ctx["invoices"]:
                inv["comm_info"] = invoice_commission_info(conn, inv)
                inv["lines"] = ", ".join(it["description"] + (f"(#{it['tooth']})" if it["tooth"] else "")
                                         for it in conn.all("SELECT description, tooth FROM invoice_items WHERE invoice_id = ? ORDER BY id", (inv["id"],)))
        ctx["balance"] = sum((i["total_cents"] - i["paid"]) for i in ctx["invoices"] if i["status"] == "issued")
        from ..billing import credit_balance
        ctx["credit"] = credit_balance(conn, patient_id)
        ctx["credit_rows"] = conn.all("SELECT c.*, u.name AS by_name FROM patient_credits c LEFT JOIN users u ON u.id = c.created_by "
                                      "WHERE c.patient_id = ? ORDER BY c.id DESC LIMIT 30", (patient_id,))
        ctx["my_branches"] = branches_for_user(g.user)
        ctx["legacy_bills"] = conn.all("SELECT * FROM legacy_bills WHERE patient_id = ? AND invoice_id IS NULL ORDER BY bill_date DESC, id DESC LIMIT 100",
                                       (patient_id,))
        ctx["legacy_total"] = conn.one("SELECT COUNT(*) AS n, COALESCE(SUM(total_cents), 0) AS total FROM legacy_bills WHERE patient_id = ? "
                                       "AND invoice_id IS NULL", (patient_id,))
    ctx["assigned"] = conn.all("SELECT u.id, u.name FROM patient_assignments pa JOIN users u ON u.id = pa.dentist_id "
                               "WHERE pa.patient_id = ? ORDER BY u.name", (patient_id,))
    if clinical:
        ctx["history"] = conn.one("SELECT h.*, u.name AS updated_by_name FROM patient_history h LEFT JOIN users u ON u.id = h.updated_by "
                                  "WHERE h.patient_id = ?", (patient_id,)) or {}
        ctx["notes"] = conn.all("SELECT n.*, u.name AS author, a.start_at AS appt_at FROM clinical_notes n JOIN users u ON u.id = n.author_id "
                                "LEFT JOIN appointments a ON a.id = n.appointment_id WHERE n.patient_id = ? AND n.deleted_at IS NULL ORDER BY n.created_at DESC",
                                (patient_id,))
        ctx["procedures"] = conn.all("SELECT pr.*, u.name AS dentist, s.name AS service FROM procedures pr LEFT JOIN users u ON u.id = pr.performed_by "
                                     "LEFT JOIN services s ON s.id = pr.service_id WHERE pr.patient_id = ? ORDER BY COALESCE(pr.performed_at, pr.created_at) DESC",
                                     (patient_id,))
        plans = conn.all("SELECT t.*, u.name AS dentist FROM treatment_plans t LEFT JOIN users u ON u.id = t.dentist_id "
                         "WHERE t.patient_id = ? ORDER BY t.created_at DESC", (patient_id,))
        for plan in plans:
            plan["items"] = conn.all("SELECT i.*, s.name AS service FROM treatment_plan_items i LEFT JOIN services s ON s.id = i.service_id "
                                     "WHERE i.plan_id = ? ORDER BY i.seq, i.id", (plan["id"],))
        ctx["plans"] = plans
    if clinical and tab == "chart":
        from .chart import ADULT, CHILD, CONDITIONS, FILL, MARK, SEG_PATHS, SURFACES, chart_state, regions, tooth_views
        entries, latest = chart_state(conn, patient_id)
        dentition = "child" if request.args.get("dentition") == "child" else "adult"
        sel = request.args.get("tooth")
        all_teeth = [t for rows in (CHILD["upper"], ADULT["upper"], ADULT["lower"], CHILD["lower"]) for t in rows]
        ctx.update(chart_rows=CHILD if dentition == "child" else ADULT, chart_latest=latest, chart_entries=entries,
                   chart_adult=ADULT, chart_child=CHILD, chart_views=tooth_views(entries), chart_regions={str(t): regions(t) for t in all_teeth},
                   seg_paths=SEG_PATHS, fill_classes=FILL, mark_classes=MARK, all_teeth=all_teeth,
                   conditions=CONDITIONS, surfaces=SURFACES, dentition=dentition, sel_tooth=sel,
                   sel_entries=[e for e in entries if e["tooth"] == sel] if sel else [], today_iso=today().isoformat())
        # photos taken with chart entries (of the selected tooth, or the recent ones)
        ids = [e["id"] for e in ctx["sel_entries"]] if sel else [e["id"] for e in entries[:30]]
        photos: dict[int, list] = {}
        if ids:
            for d in conn.all(f"SELECT id, chart_entry_id, title, original_name, mime FROM patient_documents WHERE patient_id = ? "
                              f"AND chart_entry_id IN ({','.join('?' * len(ids))}) ORDER BY id", [patient_id, *ids]):
                photos.setdefault(d["chart_entry_id"], []).append(d)
        ctx["chart_photos"] = photos
        hist: dict[str, list] = {}
        for e in entries:
            hist.setdefault(e["tooth"], []).append({"l": CONDITIONS[e["condition"]][0] if e["condition"] in CONDITIONS else e["condition"],
                                                    "s": e["surfaces"], "n": e["note"], "d": e["recorded_on"], "b": e["by_name"] or ""})
        ctx["chart_hist"] = hist
        ctx["cond_tags"] = {k: v[1] for k, v in CONDITIONS.items()}
        from .chart import EXTENT, EXTENT_OF, ORAL, oral_state
        exams = oral_state(conn, patient_id)
        ctx.update(chart_view="oral" if request.args.get("view") == "oral" else "teeth", oral_exams=exams,
                   oral_latest=exams[0] if exams else None, oral_fields=ORAL, oral_extent=EXTENT, oral_extent_of=EXTENT_OF)
    if g.user.can("lab.view") or g.user.is_super_admin:
        ctx["lab_cases"] = conn.all("SELECT c.*, l.name AS lab FROM lab_cases c JOIN laboratories l ON l.id = c.lab_id "
                                    "WHERE c.patient_id = ? ORDER BY c.id DESC LIMIT 10", (patient_id,))
    if clinical and tab == "notes":
        import json
        ctx["pn_groups"] = progress_groups(conn, patient_id, ctx["procedures"], ctx["notes"])
        ctx["my_branches"] = branches_for_user(g.user)
        ctx["proc_prices"] = {ln["proc"]["id"]: (ln["price"] if ln["price"] is not None else ln["proc"]["price_cents"])
                              for gr in ctx["pn_groups"] for ln in gr["lines"] if ln["proc"]}
        from ..fee_schedule import picker_options
        ctx["price_options"] = picker_options(conn) or conn.all(
            "SELECT pi.name, pi.service_id, pi.price_from_cents AS price, pi.unit, '' AS category, 1 AS per_count FROM price_items pi "
            "WHERE pi.sample = 0 UNION ALL SELECT s.name, s.id, s.default_price_cents, '', '', 1 FROM services s WHERE s.active = 1 ORDER BY 1")
        ctx["drafts"] = conn.all("SELECT v.*, u.name AS by_name FROM visit_notes v LEFT JOIN users u ON u.id = v.created_by "
                                 "WHERE v.patient_id = ? AND v.status = 'draft' ORDER BY v.id DESC", (patient_id,))
        for d in ctx["drafts"]:
            d["lines"] = json.loads(d["lines_json"] or "[]")
            d["lab"] = json.loads(d["lab_json"]) if d.get("lab_json") else None
            d["recalls"] = json.loads(d["recalls_json"]) if d.get("recalls_json") else (
                [{"date": d["recall_date"], "reason": d["recall_reason"]}] if d.get("recall_date") or d.get("recall_reason") else [])
        want = to_int(request.args.get("draft"))
        ctx["draft"] = next((d for d in ctx["drafts"] if d["id"] == want), None)
        ctx["note_branches"] = branches_for_user(g.user)
        if g.user.can("lab.manage"):
            from .labs import case_types as _ct, materials as _mt
            ctx["note_labs"] = conn.all("SELECT id, name FROM laboratories WHERE active = 1 ORDER BY name")
            ctx["note_case_types"], ctx["note_materials"] = _ct(conn), _mt(conn)
        ctx["default_branch"] = g.user.active_branch_id if g.user.active_branch_id else (
            p["preferred_branch_id"] if p["preferred_branch_id"] and g.user.in_branch(p["preferred_branch_id"]) else
            (ctx["note_branches"][0]["id"] if ctx["note_branches"] else None))
    if clinical and tab in ("rx", "certs"):
        ctx["prescriptions"] = conn.all(
            "SELECT r.*, u.name AS prescriber FROM prescriptions r LEFT JOIN users u ON u.id = r.prescriber_id "
            "WHERE r.patient_id = ? AND r.deleted = 0 ORDER BY r.prescribed_on DESC, r.id DESC", (patient_id,))
        for r in ctx["prescriptions"]:
            r["meds"] = ", ".join(i["medicine"] for i in conn.all(
                "SELECT medicine FROM prescription_items WHERE prescription_id = ? ORDER BY seq", (r["id"],)))
        ctx["certificates"] = conn.all("SELECT c.*, u.name AS dentist FROM certificates c LEFT JOIN users u ON u.id = c.issued_by "
                                       "WHERE c.patient_id = ? AND c.deleted = 0 ORDER BY c.issued_on DESC, c.id DESC", (patient_id,))
    doc_where = "d.patient_id = ?" + ("" if clinical else " AND d.clinical = 0")
    ctx["documents"] = conn.all(f"SELECT d.*, u.name AS uploader FROM patient_documents d LEFT JOIN users u ON u.id = d.uploaded_by "
                                f"WHERE {doc_where} ORDER BY d.uploaded_at DESC", (patient_id,))
    if tab == "consents":
        if not (clinical or g.user.can("consent.take")):
            abort(403)
        ctx["consent_forms"] = conn.all("SELECT * FROM consent_templates WHERE active = 1 ORDER BY sort_order, id")
        ctx["consents"] = conn.all("SELECT c.*, u.name AS dentist FROM patient_consents c LEFT JOIN users u ON u.id = c.dentist_id "
                                   "WHERE c.patient_id = ? ORDER BY c.status = 'void', c.signed_at DESC", (patient_id,))
    if tab == "remarks":
        ctx["remarks"] = conn.all("SELECT r.*, u.name AS author FROM patient_remarks r LEFT JOIN users u ON u.id = r.author_id "
                                  "WHERE r.patient_id = ? AND r.deleted = 0 ORDER BY r.id DESC", (patient_id,))
    if clinical and tab == "diagnosis":
        ctx["diagnoses"] = conn.all("SELECT d.*, u.name AS dentist FROM patient_diagnoses d LEFT JOIN users u ON u.id = d.dentist_id "
                                    "WHERE d.patient_id = ? ORDER BY d.status, d.diagnosed_on DESC, d.id DESC", (patient_id,))
    if tab == "xray":
        if not g.user.can("xray.view"):
            abort(403)
        from .xray import paid_of, requested_label
        rows = conn.all("SELECT x.*, b.name AS branch, rq.name AS requested_name, r.name AS referrer_name, r.clinic AS referrer_clinic, "
                        "(SELECT group_concat(description || CASE WHEN tooth != '' THEN ' #' || tooth ELSE '' END, ', ') FROM xray_items WHERE xray_id = x.id) AS what, "
                        "(SELECT COUNT(*) FROM xray_files f WHERE f.xray_id = x.id) AS files FROM xrays x JOIN branches b ON b.id = x.branch_id "
                        "LEFT JOIN users rq ON rq.id = x.requested_by LEFT JOIN xray_referrers r ON r.id = x.referrer_id "
                        "WHERE x.patient_id = ? ORDER BY x.taken_on DESC, x.id DESC", (patient_id,))
        rows = [r for r in rows if g.user.in_branch(r["branch_id"])]
        paid = paid_of(conn, [r["id"] for r in rows])
        ctx["xrays"] = [{**dict(r), "requested": requested_label(r),
                         "balance": r["total_cents"] - paid.get(r["id"], 0) if r["status"] == "ok" else 0} for r in rows]
    if tab == "changes":
        if not (clinical or g.user.is_super_admin):
            abort(403)
        ctx["changes"] = conn.all("SELECT a.*, u.name AS actor FROM audit_log a LEFT JOIN users u ON u.id = a.actor_id "
                                  "WHERE a.entity_type = 'patient' AND a.entity_id = ? ORDER BY a.id DESC LIMIT 200", (patient_id,))
    done = [a for a in ctx["appointments"] if a["status"] in ("checked_in", "completed")]
    ctx["last_visit"] = done[0] if done else None
    ctx["age"] = _age(p["birth_date"])
    ctx["today_iso"] = ctx.get("today_iso") or today().isoformat()
    ctx.update(services=services(), doc_categories=DOC_CATEGORIES, plan_statuses=PLAN_STATUSES, item_statuses=ITEM_STATUSES,
               all_dentists=dentists(), recent_appts=[a for a in ctx["appointments"] if a["status"] in ("checked_in", "completed")][:10])
    return render_template("staff/patients/detail.html", **ctx)


# ---------------------------------------------------------------------------
# Clinical updates
# ---------------------------------------------------------------------------

@bp.route("/<int:patient_id>/history", methods=["POST"])
@require("clinical.edit")
def history(patient_id):
    conn = get_db()
    _load(patient_id)
    _require_clinical(patient_id, edit=True)
    before = conn.one("SELECT * FROM patient_history WHERE patient_id = ?", (patient_id,))
    v = {f: clean(request.form.get(f), 4000) for f in HISTORY_FIELDS}
    alert = clean(request.form.get("alert_flag"), 120)
    with conn.transaction():
        if before:
            conn.execute("UPDATE patient_history SET " + ", ".join(f"{f} = ?" for f in HISTORY_FIELDS) +
                         ", updated_at = ?, updated_by = ? WHERE patient_id = ?", [*v.values(), now_str(), g.user.id, patient_id])
        else:
            conn.execute("INSERT INTO patient_history (patient_id, " + ", ".join(HISTORY_FIELDS) + ", updated_at, updated_by) VALUES (?, "
                         + ", ".join("?" for _ in HISTORY_FIELDS) + ", ?, ?)", [patient_id, *v.values(), now_str(), g.user.id])
        p = conn.one("SELECT alert_flag FROM patients WHERE id = ?", (patient_id,))
        changes = audit.diff(dict(before) if before else {}, v, HISTORY_FIELDS)
        if alert != p["alert_flag"]:
            conn.execute("UPDATE patients SET alert_flag = ?, updated_at = ? WHERE id = ?", (alert, now_str(), patient_id))
            changes["alert_flag"] = [p["alert_flag"], alert]
        if changes:
            audit.record("history_updated", "patient", patient_id, "Updated medical/dental history: " + ", ".join(changes), changes)
    flash("History saved.", "success")
    return redirect(url_for("patients.detail", patient_id=patient_id, tab="clinical"))


@bp.route("/<int:patient_id>/notes", methods=["POST"])
@require("progress.add")
def add_note(patient_id):
    conn = get_db()
    _load(patient_id)
    _require_clinical(patient_id, edit=True, perm="progress.add")
    body = clean(request.form.get("body"), 8000)
    appt_id = to_int(request.form.get("appointment_id"))
    if appt_id and not conn.one("SELECT id FROM appointments WHERE id = ? AND patient_id = ?", (appt_id, patient_id)):
        appt_id = None
    amends = to_int(request.form.get("amends"))
    visit_date = parse_date(request.form.get("visit_date"))
    visit_dentist = clean(request.form.get("visit_dentist"), 120) if visit_date else ""
    if not body:
        flash("Write the note first.", "error")
    else:
        nid = conn.insert("clinical_notes", {"patient_id": patient_id, "appointment_id": appt_id, "author_id": g.user.id,
                                             "body": body, "created_at": now_str(), "amended": 1 if amends else 0,
                                             "visit_date": visit_date.isoformat() if visit_date else None,
                                             "visit_dentist": visit_dentist or None})
        audit.record("clinical_note_added", "patient", patient_id, "Added clinical note" + (f" (amends note #{amends})" if amends else "")
                     + (f" to the progress note of {visit_date.isoformat()}" if visit_date else ""), {"note_id": nid})
        flash("Note added. Notes can't be edited; add another note to correct one.", "success")
    return redirect(url_for("patients.detail", patient_id=patient_id, tab="clinical"))


@bp.route("/<int:patient_id>/remarks", methods=["POST"])
@require("patients.view")
def remarks(patient_id):
    """Front-desk remarks (e.g. 'prefers text messages', 'bring HMO card'). Not for clinical findings."""
    conn = get_db()
    _load(patient_id)
    if request.form.get("action") == "delete":
        rid = to_int(request.form.get("remark_id"))
        r = conn.one("SELECT * FROM patient_remarks WHERE id = ? AND patient_id = ? AND deleted = 0", (rid, patient_id))
        if not r or not (r["author_id"] == g.user.id or g.user.can("patients.manage")):
            abort(403)
        conn.execute("UPDATE patient_remarks SET deleted = 1 WHERE id = ?", (rid,))
        audit.record("patient_remark_deleted", "patient", patient_id, "Removed a remark", {"remark_id": rid})
        flash("Remark removed.", "success")
    else:
        body = clean(request.form.get("body"), 1000)
        if not body:
            flash("Write the remark first.", "error")
        else:
            rid = conn.insert("patient_remarks", {"patient_id": patient_id, "body": body, "author_id": g.user.id, "created_at": now_str()})
            audit.record("patient_remark_added", "patient", patient_id, "Added a remark", {"remark_id": rid})
            flash("Remark added.", "success")
    return redirect(url_for("patients.detail", patient_id=patient_id, tab="remarks"))


@bp.route("/<int:patient_id>/diagnoses", methods=["POST"])
@require("progress.add")
def diagnoses(patient_id):
    conn = get_db()
    _load(patient_id)
    _require_clinical(patient_id, edit=True, perm="progress.add")
    action = request.form.get("action", "add")
    if action in ("resolve", "reopen"):
        did = to_int(request.form.get("diagnosis_id"))
        if not conn.one("SELECT id FROM patient_diagnoses WHERE id = ? AND patient_id = ?", (did, patient_id)):
            abort(404)
        st = "resolved" if action == "resolve" else "active"
        conn.execute("UPDATE patient_diagnoses SET status = ?, updated_at = ? WHERE id = ?", (st, now_str(), did))
        audit.record("diagnosis_updated", "patient", patient_id, f"Diagnosis marked {st}", {"diagnosis_id": did})
        flash(f"Diagnosis marked {st}.", "success")
    else:
        diag = clean(request.form.get("diagnosis"), 200)
        day = parse_date(request.form.get("diagnosed_on")) or today()
        dentist_id = to_int(request.form.get("dentist_id")) or (g.user.id if g.user.role == "dentist" else None)
        if not diag:
            flash("Enter the diagnosis.", "error")
        elif day > today():
            flash("The date can't be in the future.", "error")
        else:
            did = conn.insert("patient_diagnoses", {"patient_id": patient_id, "diagnosed_on": day.isoformat(),
                                                    "tooth": clean(request.form.get("tooth"), 40), "diagnosis": diag,
                                                    "notes": clean(request.form.get("notes"), 2000), "dentist_id": dentist_id,
                                                    "created_by": g.user.id, "created_at": now_str()})
            audit.record("diagnosis_added", "patient", patient_id, "Added a diagnosis", {"diagnosis_id": did})
            flash("Diagnosis added.", "success")
    return redirect(url_for("patients.detail", patient_id=patient_id, tab="diagnosis"))


@bp.route("/<int:patient_id>/procedures", methods=["POST"])
@require("progress.add")
def add_procedure(patient_id):
    conn = get_db()
    p = _load(patient_id)
    _require_clinical(patient_id, edit=True, perm="progress.add")
    desc = clean(request.form.get("description"), 300)
    status = request.form.get("status", "completed")
    appt_id = to_int(request.form.get("appointment_id"))
    appt = conn.one("SELECT * FROM appointments WHERE id = ? AND patient_id = ?", (appt_id, patient_id)) if appt_id else None
    performed = parse_date(request.form.get("performed_at"))
    if not desc or status not in ("planned", "completed"):
        flash("Describe the procedure.", "error")
    else:
        prid = conn.insert("procedures", {
            "patient_id": patient_id, "appointment_id": appt["id"] if appt else None,
            "service_id": to_int(request.form.get("service_id")), "branch_id": appt["branch_id"] if appt else p["preferred_branch_id"],
            "tooth": clean(request.form.get("tooth"), 40), "description": desc, "status": status,
            "performed_by": g.user.id if status == "completed" else None,
            "performed_at": (performed or today()).isoformat() if status == "completed" else None, "created_at": now_str()})
        audit.record("procedure_added", "patient", patient_id, f"Recorded procedure: {desc[:60]}", {"procedure_id": prid})
        if status == "completed":
            _tell_cashier(conn, patient_id, appt["branch_id"] if appt else p["preferred_branch_id"], 1)
        flash("Procedure recorded." + (" The cashier was notified to bill it." if status == "completed" and not g.user.can("billing.manage") else ""),
              "success")
    return redirect(url_for("patients.detail", patient_id=patient_id, tab="clinical"))


def _tell_cashier(conn, patient_id, branch_id, n_svc):
    """Someone who can't make bills recorded work: notify the branch's billing staff (no patient name in it)."""
    if g.user.can("billing.manage") or not branch_id:
        return
    from ..approvals import approvers
    from ..notices import notify
    notify(conn, approvers(conn, "billing.manage", branch_id), "to_bill",
           f"Procedure to bill: {n_svc} service{'s' if n_svc != 1 else ''} by {g.user.name}",
           "Open the patient's Bills & Payment and press Create bill.",
           url_for("patients.detail", patient_id=patient_id, tab="billing"), exclude=g.user.id)


PLAN_ACTION_PERMS = {"create": "plans.add", "add_item": "plans.edit", "item_status": "plans.edit", "plan_status": "plans.edit",
                     "delete": "plans.delete", "generate": "plans.generate"}


@bp.route("/<int:patient_id>/plans", methods=["POST"])
@require("patients.view")
def plans(patient_id):
    conn = get_db()
    _load(patient_id)
    action = request.form.get("action")
    if action not in PLAN_ACTION_PERMS:
        abort(400)
    _require_clinical(patient_id, edit=True, perm=PLAN_ACTION_PERMS[action])
    if action == "create":
        title = clean(request.form.get("title"), 150)
        if not title:
            flash("Give the plan a title.", "error")
        else:
            plan_id = conn.insert("treatment_plans", {"patient_id": patient_id, "dentist_id": g.user.id if g.user.role == "dentist" else to_int(request.form.get("dentist_id")),
                                                      "title": title, "notes": clean(request.form.get("notes"), 2000),
                                                      "status": "draft", "created_at": now_str(), "updated_at": now_str()})
            audit.record("plan_created", "patient", patient_id, f"Created treatment plan: {title}", {"plan_id": plan_id})
            flash("Treatment plan created. Add the planned items below.", "success")
    else:
        plan_id = to_int(request.form.get("plan_id"))
        plan = conn.one("SELECT * FROM treatment_plans WHERE id = ? AND patient_id = ?", (plan_id, patient_id))
        if not plan:
            abort(404)
        if action == "add_item":
            desc = clean(request.form.get("description"), 300)
            est = parse_money(request.form.get("estimate"))
            if not desc:
                flash("Describe the planned item.", "error")
            else:
                seq = (conn.scalar("SELECT MAX(seq) FROM treatment_plan_items WHERE plan_id = ?", (plan_id,)) or 0) + 1
                conn.insert("treatment_plan_items", {"plan_id": plan_id, "service_id": to_int(request.form.get("service_id")),
                                                     "tooth": clean(request.form.get("tooth"), 40), "description": desc,
                                                     "estimate_cents": est, "status": "pending", "seq": seq})
                conn.execute("UPDATE treatment_plans SET updated_at = ? WHERE id = ?", (now_str(), plan_id))
                audit.record("plan_item_added", "patient", patient_id, f"Plan '{plan['title']}': added {desc[:60]}")
        elif action == "item_status":
            item_id = to_int(request.form.get("item_id"))
            st = request.form.get("status")
            item = conn.one("SELECT * FROM treatment_plan_items WHERE id = ? AND plan_id = ?", (item_id, plan_id))
            if item and st in ITEM_STATUSES:
                conn.execute("UPDATE treatment_plan_items SET status = ? WHERE id = ?", (st, item_id))
                audit.record("plan_item_status", "patient", patient_id, f"Plan item '{item['description'][:50]}' → {st}")
        elif action == "plan_status":
            st = request.form.get("status")
            if st in PLAN_STATUSES:
                conn.execute("UPDATE treatment_plans SET status = ?, updated_at = ? WHERE id = ?", (st, now_str(), plan_id))
                audit.record("plan_status", "patient", patient_id, f"Plan '{plan['title']}' → {st}")
        elif action == "delete":
            items = conn.all("SELECT * FROM treatment_plan_items WHERE plan_id = ?", (plan_id,))
            with conn.transaction():
                conn.execute("DELETE FROM treatment_plan_items WHERE plan_id = ?", (plan_id,))
                conn.execute("DELETE FROM treatment_plans WHERE id = ?", (plan_id,))
                audit.record("plan_deleted", "patient", patient_id, f"Deleted treatment plan '{plan['title']}'",
                             {"plan": dict(plan), "items": items})
            flash("Treatment plan deleted. A copy is kept in the audit trail.", "success")
        elif action == "generate":
            # MyMedsPH "Generate Progress Note": record a planned item as done in the progress notes.
            item_id = to_int(request.form.get("item_id"))
            item = conn.one("SELECT * FROM treatment_plan_items WHERE id = ? AND plan_id = ?", (item_id, plan_id))
            if item and item["status"] != "done":
                with conn.transaction():
                    pat = conn.one("SELECT preferred_branch_id FROM patients WHERE id = ?", (patient_id,))
                    prid = conn.insert("procedures", {"patient_id": patient_id, "service_id": item["service_id"],
                                                      "price_cents": item["estimate_cents"],
                                                      "branch_id": pat["preferred_branch_id"], "tooth": item["tooth"],
                                                      "description": item["description"], "status": "completed",
                                                      "performed_by": g.user.id, "performed_at": today().isoformat(), "created_at": now_str()})
                    conn.execute("UPDATE treatment_plan_items SET status = 'done' WHERE id = ?", (item_id,))
                    audit.record("progress_generated", "patient", patient_id, f"Progress note from plan item: {item['description'][:60]}",
                                 {"procedure_id": prid, "plan_item_id": item_id})
                    _tell_cashier(conn, patient_id, pat["preferred_branch_id"], 1)
                flash("Progress note added and the plan item marked done.", "success")
    return redirect(url_for("patients.detail", patient_id=patient_id, tab="plans"))


# ---------------------------------------------------------------------------
# Documents
# ---------------------------------------------------------------------------

@bp.route("/<int:patient_id>/documents", methods=["POST"])
@require("documents.upload")
def upload(patient_id):
    conn = get_db()
    _load(patient_id)
    category = request.form.get("category", "other")
    if category not in DOC_CATEGORIES:
        abort(400)
    is_clinical = DOC_CATEGORIES[category][1]
    if is_clinical and not can_see_clinical(conn, g.user, patient_id):
        abort(403)
    wants_json = request.headers.get("X-Requested-With") == "fetch"
    back = url_for("patients.detail", patient_id=patient_id, tab="documents")
    files = [f for f in request.files.getlist("files") + request.files.getlist("file") if f and f.filename]
    if not files:
        if wants_json:
            return jsonify(ok=False, error="Choose a file to upload."), 400
        flash("Choose a file to upload.", "error")
        return redirect(back)
    if len(files) > MAX_UPLOADS:
        msg = f"Upload up to {MAX_UPLOADS} files at a time."
        if wants_json:
            return jsonify(ok=False, error=msg), 400
        flash(msg, "error")
        return redirect(back)
    title = _doc_title(request.form.get("title"))
    number = to_int(request.form.get("n"))   # set by the page when it sends several files one by one
    done, errors = 0, []
    for i, f in enumerate(files, 1):
        stored, mime, size, original, err = save_document(f)
        if err:
            errors.append(f"{f.filename}: {err}")
            continue
        t = title
        if title and (len(files) > 1 or number):
            t = f"{title} ({number or i})"
        did = conn.insert("patient_documents", {"patient_id": patient_id, "category": category, "clinical": 1 if is_clinical else 0,
                                                "title": t, "original_name": original, "stored_name": stored, "mime": mime,
                                                "size_bytes": size, "uploaded_by": g.user.id, "uploaded_at": now_str()})
        audit.record("document_uploaded", "patient", patient_id, f"Uploaded {DOC_CATEGORIES[category][0]}", {"document_id": did})
        done += 1
    if wants_json:
        return jsonify(ok=not errors, saved=done, error="; ".join(errors)), (200 if not errors else 400)
    if done:
        flash(f"{done} file{'s' if done != 1 else ''} uploaded." if done > 1 else "Document uploaded.", "success")
    for e in errors[:5]:
        flash(e, "error")
    return redirect(back)


MAX_UPLOADS = 20   # files per upload on the Uploads tab (the page sends them one by one, so each request stays small)


def _doc_title(raw) -> str:
    """A file's display name: one line, no path characters."""
    t = clean(raw, 120).replace("/", "-").replace("\\", "-")
    return " ".join(t.split())


def download_name(d) -> str:
    """Download as the given name, keeping the original file's extension (e.g. "Panoramic x-ray.jpeg")."""
    if not d["title"]:
        return d["original_name"]
    ext = d["original_name"].rsplit(".", 1)[-1].lower() if "." in d["original_name"] else ""
    return d["title"] + (f".{ext}" if ext and not d["title"].lower().endswith(f".{ext}") else "")


@bp.route("/<int:patient_id>/documents/<int:doc_id>/rename", methods=["POST"])
@require("documents.upload")
def document_rename(patient_id, doc_id):
    conn = get_db()
    _load(patient_id)
    d = conn.one("SELECT * FROM patient_documents WHERE id = ? AND patient_id = ?", (doc_id, patient_id))
    if not d:
        abort(404)
    if d["clinical"] and not can_see_clinical(conn, g.user, patient_id):
        abort(403)
    upd = {"title": _doc_title(request.form.get("title"))}
    category = request.form.get("category")
    if category and category != d["category"]:
        if category not in DOC_CATEGORIES:
            abort(400)
        if DOC_CATEGORIES[category][1] and not can_see_clinical(conn, g.user, patient_id):
            abort(403)
        upd.update(category=category, clinical=1 if DOC_CATEGORIES[category][1] else 0)
    conn.update("patient_documents", doc_id, upd)
    audit.record("document_renamed", "patient", patient_id, f"Renamed document #{doc_id}", {"document_id": doc_id, "category": upd.get("category")})
    flash("File name saved.", "success")
    return redirect(url_for("patients.detail", patient_id=patient_id, tab="documents"))


@bp.route("/<int:patient_id>/documents/<int:doc_id>")
@require("patients.view")
def document(patient_id, doc_id):
    conn = get_db()
    _load(patient_id)
    d = conn.one("SELECT * FROM patient_documents WHERE id = ? AND patient_id = ?", (doc_id, patient_id))
    if not d:
        abort(404)
    if d["clinical"] and not can_see_clinical(conn, g.user, patient_id):
        abort(403)
    audit.record("document_viewed", "patient", patient_id, f"Opened document #{doc_id}")
    resp = send_file(document_path(d["stored_name"]), mimetype=d["mime"], as_attachment=request.args.get("download") == "1",
                     download_name=download_name(d), max_age=0)
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["Content-Security-Policy"] = "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; sandbox"
    return resp


# ---------------------------------------------------------------------------
# Dentist assignment (controls dentist access to clinical records)
# ---------------------------------------------------------------------------

@bp.route("/<int:patient_id>/assign", methods=["POST"])
@require("users.manage")
def assign(patient_id):
    conn = get_db()
    _load(patient_id)
    dentist_id = to_int(request.form.get("dentist_id"))
    if not conn.one("SELECT id FROM users WHERE id = ? AND role = 'dentist'", (dentist_id,)):
        abort(400)
    if request.form.get("action") == "remove":
        conn.execute("DELETE FROM patient_assignments WHERE patient_id = ? AND dentist_id = ?", (patient_id, dentist_id))
        audit.record("dentist_unassigned", "patient", patient_id, "Removed dentist access", {"dentist_id": dentist_id})
    else:
        if not conn.one("SELECT 1 AS x FROM patient_assignments WHERE patient_id = ? AND dentist_id = ?", (patient_id, dentist_id)):
            conn.execute("INSERT INTO patient_assignments (patient_id, dentist_id, created_at, created_by) VALUES (?, ?, ?, ?)",
                         (patient_id, dentist_id, now_str(), g.user.id))
            audit.record("dentist_assigned", "patient", patient_id, "Granted dentist access", {"dentist_id": dentist_id})
    flash("Dentist access updated.", "success")
    return redirect(url_for("patients.detail", patient_id=patient_id))


# ---------------------------------------------------------------------------
# Progress note actions, attachment delete, patient delete
# ---------------------------------------------------------------------------

def bill_line_for(conn, pr, new_description: str | None = None):
    """The bill line of a progress-note procedure: on its own bill (recorded procedure or the visit's bill), else (imported
    visits) a bill line of the same patient, day and service. When the note's description was just changed (e.g. Replacement
    → Rebracket), the bill line may carry either name. A line for the same tooth wins over one for another tooth.
    Returns (invoice row, line row) or (None, None)."""
    names = {svc_key(pr["description"])} | ({svc_key(new_description)} if new_description else set())
    names.discard("")
    tooth = (pr["tooth"] or "").replace(" ", "")
    inv_ids = []
    if pr["invoice_id"]:
        inv_ids.append(pr["invoice_id"])
    if pr["visit_note_id"]:
        v = conn.one("SELECT invoice_id FROM visit_notes WHERE id = ?", (pr["visit_note_id"],))
        if v and v["invoice_id"]:
            inv_ids.append(v["invoice_id"])
    day = (pr["performed_at"] or pr["created_at"] or "")[:10]
    cands = conn.all("SELECT ii.*, i.id AS inv FROM invoice_items ii JOIN invoices i ON i.id = ii.invoice_id WHERE i.status != 'void' AND "
                     + (f"i.id IN ({','.join('?' * len(inv_ids))})" if inv_ids else
                        "i.patient_id = ? AND COALESCE(ii.done_on, substr(i.issued_at, 1, 10), substr(i.created_at, 1, 10)) = ?"),
                     inv_ids or [pr["patient_id"], day])
    same = [ln for ln in cands if (pr["service_id"] and ln["service_id"] == pr["service_id"]) or svc_key(ln["description"]) in names]
    if tooth:
        same = sorted((ln for ln in same if (ln["tooth"] or "").replace(" ", "") in (tooth, "")),
                      key=lambda ln: (ln["tooth"] or "").replace(" ", "") != tooth)
    if same:
        return conn.one("SELECT * FROM invoices WHERE id = ?", (same[0]["inv"],)), same[0]
    return None, None


def _set_proc_price(conn, pr, price: int, new_description: str | None = None) -> str:
    """Change the price of a progress-note procedure, and of its bill line if it has one (only while that bill has no
    payments). Returns an error message, or ''."""
    import json
    from ..billing import line_amount, paid_amount
    inv, ln = bill_line_for(conn, pr, new_description)
    if not inv and (pr["invoice_id"] or (pr["visit_note_id"] and conn.scalar(
            "SELECT invoice_id FROM visit_notes WHERE id = ?", (pr["visit_note_id"],)))):
        warn = ("The progress note's price was changed, but its line on the bill wasn't found (the names differ). "
                "Open the bill and change the price there with “Edit line”.")
    else:
        warn = ""
    if inv:
        if paid_amount(conn, inv["id"]) > 0:
            return "This bill already has a payment, so its price can't be changed here. Void the payment first, or use a discount on the bill."
        if inv["status"] == "issued" and not g.user.can("bills.edit"):
            return "Only someone who can edit bills can change the price of a billed procedure."
        conn.execute("UPDATE invoice_items SET unit_price_cents = ?, amount_cents = ? WHERE id = ?",
                     (price, line_amount(ln["qty"], price, ln["discount_cents"] or 0), ln["id"]))
        from .billing import _recalc
        _recalc(conn, inv["id"])
        audit.record("invoice_line_price", "invoice", inv["id"], f"Price of “{ln['description'][:60]}” changed from the progress note",
                     {"before": ln["unit_price_cents"], "after": price}, inv["branch_id"])
    conn.execute("UPDATE procedures SET price_cents = ? WHERE id = ?", (price, pr["id"]))
    if pr["visit_note_id"]:           # a note not billed yet: the cashier's bill uses the new price
        v = conn.one("SELECT lines_json, invoice_id FROM visit_notes WHERE id = ?", (pr["visit_note_id"],))
        if v and not v["invoice_id"]:
            try:
                raw = json.loads(v["lines_json"] or "[]")
            except ValueError:
                raw = []
            firsts = {(d or "").split("\n", 1)[0].strip().lower() for d in (pr["description"], new_description) if d}
            for r in raw:
                if (r.get("desc") or "").strip().lower() in firsts and (r.get("tooth") or "") == (pr["tooth"] or ""):
                    r["price"] = f"{price / 100:.2f}"
                    r["price_set"] = True          # set on purpose (₱0 = free), not just "no price yet"
                    break
            conn.execute("UPDATE visit_notes SET lines_json = ? WHERE id = ?", (json.dumps(raw), pr["visit_note_id"]))
    return warn


@bp.route("/<int:patient_id>/procedures/<int:proc_id>", methods=["POST"])
@require("progress.actions")
def procedure_action(patient_id, proc_id):
    conn = get_db()
    _load(patient_id)
    _require_clinical(patient_id, edit=True, perm="progress.actions")
    pr = conn.one("SELECT * FROM procedures WHERE id = ? AND patient_id = ?", (proc_id, patient_id))
    if not pr:
        abort(404)
    if request.form.get("action") == "delete":
        conn.execute("DELETE FROM procedures WHERE id = ?", (proc_id,))
        audit.record("progress_deleted", "patient", patient_id, f"Deleted progress note: {pr['description'][:60]}", {"entry": dict(pr)})
        flash("Progress note deleted. A copy is kept in the audit trail.", "success")
    else:
        desc = (request.form.get("description") or "").replace("\r\n", "\n").strip()[:8000]
        vals = {"description": desc or pr["description"],
                "tooth": clean(request.form.get("tooth"), 40),
                "performed_at": (parse_date(request.form.get("performed_at")) or parse_date(pr["performed_at"]) or today()).isoformat()}
        if "dentist_id" in request.form:
            did = _dentist_choice(conn, request.form.get("dentist_id"))
            if did is not False:
                vals.update(performed_by=did, legacy_dentist=0)       # set by staff: a later billing report upload keeps it
        raw_price = (request.form.get("price") or "").strip()
        new_price = parse_money(raw_price) if raw_price else None
        if raw_price and (new_price is None or new_price < 0):
            flash("Check the price.", "error")
            return redirect(url_for("patients.detail", patient_id=patient_id, tab="notes"))
        err = ""
        with conn.transaction():
            conn.update("procedures", proc_id, vals)
            # the visit's date follows when all of its procedures are moved to the new date (e.g. a visit entered a day late)
            if pr["visit_note_id"] and vals["performed_at"] != (pr["performed_at"] or "")[:10]:
                others = conn.scalar("SELECT COUNT(*) FROM procedures WHERE visit_note_id = ? AND substr(performed_at, 1, 10) != ?",
                                     (pr["visit_note_id"], vals["performed_at"]))
                if not others:
                    conn.execute("UPDATE visit_notes SET visit_date = ? WHERE id = ?", (vals["performed_at"], pr["visit_note_id"]))
            new_first = (vals["description"] or "").split("\n", 1)[0].strip()
            if new_first and svc_key(new_first) != svc_key(pr["description"]):      # renamed: the unpaid bill line follows
                from ..billing import paid_amount
                inv, ln = bill_line_for(conn, pr)
                if inv and not paid_amount(conn, inv["id"]) and (inv["status"] != "issued" or g.user.can("bills.edit")):
                    conn.execute("UPDATE invoice_items SET description = ? WHERE id = ?", (new_first[:200], ln["id"]))
                    audit.record("invoice_line_renamed", "invoice", inv["id"], f"“{ln['description'][:60]}” renamed to “{new_first[:60]}” "
                                 "from the progress note", None, inv["branch_id"])
            if new_price is not None and str(request.form.get("price_was") or "") != raw_price:
                err = _set_proc_price(conn, pr, new_price, vals["description"])
        audit.record("progress_edited", "patient", patient_id, "Edited progress note", audit.diff(dict(pr), vals, vals.keys()))
        flash(err, "error") if err else flash("Progress note updated.", "success")
    return redirect(url_for("patients.detail", patient_id=patient_id, tab="clinical"))


def _dentist_choice(conn, raw):
    """Form value -> dentist user id, None for 'not set', or False when it isn't a dentist."""
    if not raw:
        return None
    try:
        did = int(raw)
    except ValueError:
        return False
    return did if conn.one("SELECT id FROM users WHERE id = ? AND role = 'dentist'", (did,)) else False


@bp.route("/<int:patient_id>/procedures/branch", methods=["POST"])
@require("progress.actions")
def procedures_branch(patient_id):
    """Move one visit (progress notes row) to another branch, e.g. when the wrong branch was chosen. Its bill moves too
    while nothing is paid on it; a bill with payments stays at the branch that received the money."""
    from ..billing import paid_amount
    conn = get_db()
    _load(patient_id)
    _require_clinical(patient_id, edit=True, perm="progress.actions")
    back = redirect(url_for("patients.detail", patient_id=patient_id, tab="notes"))
    bid = to_int(request.form.get("branch_id"))
    if not bid or not g.user.in_branch(bid) or not conn.one("SELECT id FROM branches WHERE id = ? AND active = 1", (bid,)):
        flash("Choose one of your branches.", "error")
        return back
    ids = [int(x) for x in request.form.getlist("ids") if x.isdigit()][:200]
    vids = [int(x) for x in request.form.getlist("vids") if x.isdigit()][:50]
    procs = conn.all(f"SELECT * FROM procedures WHERE patient_id = ? AND id IN ({','.join('?' * len(ids))})", (patient_id, *ids)) if ids else []
    vids = sorted(set(vids) | {p["visit_note_id"] for p in procs if p["visit_note_id"]})
    notes = conn.all(f"SELECT * FROM visit_notes WHERE patient_id = ? AND id IN ({','.join('?' * len(vids))})", (patient_id, *vids)) if vids else []
    if not procs and not notes:
        flash("Nothing to move.", "error")
        return back
    for row in [*procs, *notes]:
        if row["branch_id"] and not g.user.in_branch(row["branch_id"]):
            abort(403)
    invs, kept = {}, []
    for pr in procs:
        inv, _ln = bill_line_for(conn, pr)
        if inv:
            invs[inv["id"]] = inv
    for v in notes:
        if v["invoice_id"] and v["invoice_id"] not in invs:
            invs[v["invoice_id"]] = conn.one("SELECT * FROM invoices WHERE id = ?", (v["invoice_id"],))
    with conn.transaction():
        for pr in procs:
            conn.execute("UPDATE procedures SET branch_id = ? WHERE id = ?", (bid, pr["id"]))
        for v in notes:
            conn.execute("UPDATE visit_notes SET branch_id = ? WHERE id = ?", (bid, v["id"]))
        moved = 0
        for inv in invs.values():
            if not inv or inv["branch_id"] == bid or inv["status"] == "void":
                continue
            if paid_amount(conn, inv["id"]) or conn.scalar("SELECT COUNT(*) FROM payments WHERE invoice_id = ? AND status = 'valid'", (inv["id"],)):
                kept.append(inv["number"] or "draft bill")
                continue
            conn.execute("UPDATE invoices SET branch_id = ? WHERE id = ?", (bid, inv["id"]))
            moved += 1
        bname = conn.scalar("SELECT name FROM branches WHERE id = ?", (bid,))
        audit.record("progress_branch_changed", "patient", patient_id, f"Moved a visit to {bname}",
                     {"procedures": [p["id"] for p in procs], "visit_notes": [v["id"] for v in notes],
                      "from": sorted({r["branch_id"] or 0 for r in [*procs, *notes]}), "to": bid, "bills_moved": moved, "bills_kept": kept}, bid)
    flash(f"Visit moved to {bname}." + (" Its bill moved too." if moved else "")
          + (f" {', '.join(kept)} already has payments, so it stays at its branch." if kept else ""), "success")
    return back


@bp.route("/<int:patient_id>/procedures/dentist", methods=["POST"])
@require("progress.actions")
def procedures_dentist(patient_id):
    """Set the dentist on all the procedures of one visit (progress notes row)."""
    conn = get_db()
    _load(patient_id)
    _require_clinical(patient_id, edit=True, perm="progress.actions")
    did = _dentist_choice(conn, request.form.get("dentist_id"))
    ids = [int(x) for x in request.form.getlist("ids") if x.isdigit()][:200]
    if did is False or not ids:
        flash("Choose a dentist.", "error")
        return redirect(url_for("patients.detail", patient_id=patient_id, tab="notes"))
    marks = ",".join("?" * len(ids))
    rows = conn.all(f"SELECT id, performed_by FROM procedures WHERE patient_id = ? AND id IN ({marks})", (patient_id, *ids))
    for r in rows:
        conn.execute("UPDATE procedures SET performed_by = ?, legacy_dentist = 0 WHERE id = ?", (did, r["id"]))
    audit.record("progress_edited", "patient", patient_id, "Set the dentist on a visit",
                 {"procedures": [r["id"] for r in rows], "from": sorted({r["performed_by"] or 0 for r in rows}), "to": did})
    flash("Dentist saved for this visit.", "success")
    return redirect(url_for("patients.detail", patient_id=patient_id, tab="notes"))


@bp.route("/<int:patient_id>/notes/<int:note_id>/delete", methods=["POST"])
@require("progress.actions")
def note_delete(patient_id, note_id):
    """Remove a written progress note (super admin only, with a reason). It's hidden, not erased: the audit trail keeps
    the text, and a MyMedsPH re-import won't bring it back."""
    if not g.user.is_super_admin:
        abort(403)
    conn = get_db()
    _load(patient_id)
    n = conn.one("SELECT * FROM clinical_notes WHERE id = ? AND patient_id = ? AND deleted_at IS NULL", (note_id, patient_id))
    if not n:
        abort(404)
    reason = clean(request.form.get("reason"), 300)
    if len(reason) < 3:
        flash("Write why this note is being deleted (for example: duplicate, wrong patient).", "error")
        return redirect(url_for("patients.detail", patient_id=patient_id, tab="notes"))
    conn.execute("UPDATE clinical_notes SET deleted_at = ?, deleted_by = ?, deleted_reason = ? WHERE id = ?",
                 (now_str(), g.user.id, reason, note_id))
    audit.record("progress_note_deleted", "patient", patient_id, f"Deleted written progress note #{note_id}",
                 {"reason": reason, "body": n["body"], "created_at": n["created_at"]})
    flash("Note deleted. The original text is kept in the audit trail.", "success")
    return redirect(url_for("patients.detail", patient_id=patient_id, tab="notes"))


@bp.route("/<int:patient_id>/documents/<int:doc_id>/delete", methods=["POST"])
@require("documents.delete")
def document_delete(patient_id, doc_id):
    conn = get_db()
    _load(patient_id)
    d = conn.one("SELECT * FROM patient_documents WHERE id = ? AND patient_id = ?", (doc_id, patient_id))
    if not d:
        abort(404)
    if d["clinical"] and not can_see_clinical(conn, g.user, patient_id):
        abort(403)
    conn.execute("DELETE FROM patient_documents WHERE id = ?", (doc_id,))
    try:
        document_path(d["stored_name"]).unlink(missing_ok=True)
    except ValueError:
        pass
    audit.record("document_deleted", "patient", patient_id, f"Deleted attachment {d['original_name']}", {"document": dict(d)})
    flash("Attachment deleted.", "success")
    return redirect(url_for("patients.detail", patient_id=patient_id, tab="documents"))


@bp.route("/<int:patient_id>/photo", methods=["GET", "POST"])
@require("patients.view")
def photo(patient_id):
    """The patient's profile photo. GET shows it (only to staff who can see the patient); POST uploads, replaces or removes it."""
    conn = get_db()
    p = _load(patient_id)
    if request.method == "GET":
        if not p["photo"]:
            abort(404)
        try:
            path = document_path(p["photo"])
        except ValueError:
            abort(404)
        if not path.exists():
            abort(404)
        resp = send_file(path, max_age=0)
        resp.headers["Cache-Control"] = "private, no-store"
        return resp
    if not g.user.can("patients.manage"):
        abort(403)
    old = p["photo"]
    if request.form.get("action") == "remove":
        new = None
    else:
        from ..uploads import save_private_image
        f = request.files.get("photo")
        if not f or not f.filename:
            flash("Choose a photo, or take one with the camera.", "error")
            return redirect(url_for("patients.detail", patient_id=patient_id))
        new, err = save_private_image(f, "patient_photos")
        if err:
            flash(err, "error")
            return redirect(url_for("patients.detail", patient_id=patient_id))
    conn.execute("UPDATE patients SET photo = ?, updated_at = ? WHERE id = ?", (new, now_str(), patient_id))
    if old:
        try:
            document_path(old).unlink(missing_ok=True)
        except ValueError:
            pass
    audit.record("patient_photo_removed" if new is None else "patient_photo_updated", "patient", patient_id,
                 ("Removed" if new is None else "Updated") + f" profile photo of {p['chart_no']}")
    flash("Photo removed." if new is None else "Photo saved.", "success")
    return redirect(url_for("patients.detail", patient_id=patient_id))


@bp.route("/merge", methods=["GET", "POST"])
@require("patients.delete")
def merge():
    """Combine two records of the same patient: pick the one to keep; everything of the other moves to it."""
    from .. import patient_merge as pm
    conn = get_db()
    a_id, b_id = to_int(request.values.get("a")), to_int(request.values.get("b"))
    if not a_id or not b_id or a_id == b_id:
        abort(400)
    a, b = _load(a_id), _load(b_id)
    if not (a["active"] and b["active"]):
        flash("Both records must be active (not deleted).", "error")
        return redirect(url_for("patients.index"))
    if request.method == "POST":
        keep = to_int(request.form.get("keep"))
        if keep not in (a_id, b_id):
            flash("Choose the record to keep.", "error")
        else:
            src, dst = (b, a) if keep == a_id else (a, b)
            moved = pm.counts(conn, src["id"])
            with conn.transaction(immediate=True):
                pm.merge(conn, src["id"], dst["id"], g.user.id, now_str())
                audit.record("patient_merged", "patient", dst["id"], f"Merged {src['chart_no']} into {dst['chart_no']}",
                             {"from_patient_id": src["id"], "moved": moved})
                audit.record("patient_deleted", "patient", src["id"], f"Merged into {dst['chart_no']}", {"merged_into": dst["id"]})
            flash(f"Merged. Everything from {src['chart_no']} is now under {dst['chart_no']}; {src['chart_no']} is archived.", "success")
            return redirect(url_for("patients.detail", patient_id=dst["id"]))
    labels = {"invoices": "Bills", "visit_notes": "Progress notes", "procedures": "Procedures", "appointments": "Appointments",
              "xrays": "X-rays", "lab_cases": "Lab cases", "patient_documents": "Uploads", "patient_consents": "Consent forms",
              "prescriptions": "Prescriptions", "certificates": "Certificates", "patient_credits": "Credits", "chart_entries": "Chart entries",
              "clinical_notes": "Notes", "treatment_plans": "Treatment plans", "legacy_bills": "Old MyMedsPH bills"}
    def summary(pid):
        c = pm.counts(conn, pid)
        return [(labels[k], c[k]) for k in labels if c.get(k)]
    suggest = max((a, b), key=lambda p: (bool(p["consent_privacy"]), sum(pm.counts(conn, p["id"]).values()), -p["id"]))["id"]
    return render_template("staff/patients/merge.html", a=a, b=b, sa=summary(a_id), sb=summary(b_id), suggest=suggest,
                           branches={r["id"]: r["name"] for r in conn.all("SELECT id, name FROM branches")})


@bp.route("/<int:patient_id>/delete", methods=["POST"])
@require("patients.delete")
def delete_patient(patient_id):
    """Removes the patient from all lists. Records are kept (archived) for legal retention and can be restored by a super admin."""
    conn = get_db()
    p = _load(patient_id)
    reason = clean(request.form.get("reason"), 300)
    if not reason:
        flash("Give a reason for deleting this patient.", "error")
        return redirect(url_for("patients.detail", patient_id=patient_id))
    conn.execute("UPDATE patients SET active = 0, deleted_at = ?, deleted_by = ?, deleted_reason = ?, updated_at = ? WHERE id = ?",
                 (now_str(), g.user.id, reason, now_str(), patient_id))
    conn.execute("UPDATE reminders SET status = 'cancelled', result_note = 'Patient deleted' WHERE patient_id = ? AND status = 'pending'", (patient_id,))
    audit.record("patient_deleted", "patient", patient_id, f"Deleted patient {p['chart_no']}", {"reason": reason})
    flash("Patient deleted from the lists. Their records are archived, and a super admin can restore them.", "success")
    return redirect(url_for("patients.index"))


@bp.route("/<int:patient_id>/restore", methods=["POST"])
@require("users.manage")
def restore_patient(patient_id):
    conn = get_db()
    p = _load(patient_id)
    conn.execute("UPDATE patients SET active = 1, deleted_at = NULL, deleted_by = NULL, deleted_reason = '', updated_at = ? WHERE id = ?",
                 (now_str(), patient_id))
    audit.record("patient_restored", "patient", patient_id, f"Restored patient {p['chart_no']}")
    flash("Patient restored.", "success")
    return redirect(url_for("patients.detail", patient_id=patient_id))


# ---------------------------------------------------------------------------
# New progress note (one visit): services per tooth, notes, attachments, recall, optional bill, patient signature
# ---------------------------------------------------------------------------
TOOTH_SPLIT = re.compile(r"[,\s;/]+")


def _teeth(text: str) -> list[str]:
    return [t for t in TOOTH_SPLIT.split(text or "") if t]


def _pct_bp(text) -> int | None:
    """'10' or '12.5' (%) -> basis points; blank -> 0; invalid -> None."""
    t = (text or "").strip().rstrip("%")
    if not t:
        return 0
    try:
        v = round(float(t) * 100)
    except ValueError:
        return None
    return v if 0 <= v <= 10000 else None


def _visit_form():
    """Read the form into a plain dict (also what a draft stores)."""
    f = request.form
    lines = []
    for sid, desc, tooth, qty, unit, disc in zip(f.getlist("line_service_id"), f.getlist("line_desc"), f.getlist("line_tooth"),
                                                 f.getlist("line_qty"), f.getlist("line_price"), f.getlist("line_disc")):
        if not (desc or "").strip() and not (unit or "").strip():
            continue
        lines.append({"service_id": to_int(sid), "desc": clean(desc, 200), "tooth": clean(tooth, 60), "qty": clean(qty, 4),
                      "price": clean(unit, 20), "disc": clean(disc, 8)})
    recalls = []
    for d, r in zip(f.getlist("recall_date"), f.getlist("recall_reason")):
        d, r = clean(d, 10), clean(r, 200)
        if (d or r) and {"date": d, "reason": r} not in recalls:     # a reason without a date is kept in a draft, skipped on save
            recalls.append({"date": d, "reason": r})
    recalls.sort(key=lambda x: x["date"] or "9999")
    return {"visit_date": clean(f.get("visit_date"), 10), "recall_date": recalls[0]["date"] if recalls else "",
            "recall_reason": recalls[0]["reason"] if recalls else "", "recalls": recalls, "body": clean(f.get("body"), 8000),
            "dentist_id": to_int(f.get("dentist_id")), "branch_id": to_int(f.get("branch_id")),
            "bill_disc": clean(f.get("bill_disc"), 12), "cashier_note": clean(f.get("cashier_note"), 300), "bill_disc_kind": "peso" if f.get("bill_disc_kind") == "peso" else "pct", "create_bill": 1 if f.get("create_bill") else 0, "lines": lines,
            "lab": {"lab_id": to_int(f.get("lab_lab_id")), "case_type": clean(f.get("lab_case_type"), 80), "units": clean(f.get("lab_units"), 3),
                    "teeth": clean(f.get("lab_teeth"), 60), "shade": clean(f.get("lab_shade"), 30), "material": clean(f.get("lab_material"), 80),
                    "install_on": clean(f.get("lab_install_on"), 10), "instructions": clean(f.get("lab_instructions"), 1000),
                    "for": clean(f.get("lab_for"), 270)} if f.get("lab_add") == "1" else None}


def _note_lab_case(conn, v, patient_id, branch_id, dentist_id, visit) -> tuple[dict | None, str | None]:
    """Check the lab case typed in a progress note. Returns (case values, error)."""
    lab = v.get("lab")
    if not lab:
        return None, None
    if not g.user.can("lab.manage"):
        return None, "You can't send lab cases (Laboratory permission). Remove the lab case or ask a dentist."
    from .labs import case_types, is_case_type, materials
    if not conn.one("SELECT id FROM laboratories WHERE id = ? AND active = 1", (lab["lab_id"],)):
        return None, "Lab case: choose the laboratory."
    if not is_case_type(conn, lab["case_type"]):
        return None, "Lab case: choose the case type."
    units = to_int(lab["units"]) if lab["units"] else 1
    if not units or units < 1 or units > 99:
        return None, "Lab case: enter the number of units (1 to 99)."
    install = parse_date(lab["install_on"]) if lab["install_on"] else None
    if lab["install_on"] and (not install or install < visit):
        return None, "Lab case: the target installation date can't be before the visit."
    if lab["material"] and lab["material"] not in materials(conn):
        return None, "Lab case: choose the material from the list."
    return {"lab_id": lab["lab_id"], "case_type": lab["case_type"], "units": units, "teeth": lab["teeth"], "shade": lab["shade"],
            "material": lab["material"], "install_on": install.isoformat() if install else None, "instructions": lab["instructions"],
            "for": lab["for"]}, None


def _create_note_lab_case(conn, c, patient, branch_id, dentist_id, visit) -> int:
    """Make the lab case from a progress note (status sent, dated the visit) and tell the lab."""
    from ..notices import lab_staff, notify
    from .labs import case_summary
    row = {"case_type": c["case_type"], "units": c["units"], "arch": "", "teeth": c["teeth"][:60], "shade": c["shade"][:30],
           "material": c["material"][:80], "lab_fee_cents": None, "instructions": ""}
    cid = conn.insert("lab_cases", {"lab_id": c["lab_id"], "branch_id": branch_id, "patient_id": patient["id"], "dentist_id": dentist_id,
                                    **case_summary([row]), "instructions": c["instructions"], "status": "sent", "sent_on": visit.isoformat(),
                                    "due_on": c["install_on"], "try_in_on": None, "install_on": c["install_on"], "no_try_in": 0,
                                    "created_by": g.user.id, "created_at": now_str(), "updated_at": now_str()})
    conn.insert("lab_case_items", {"case_id": cid, **row, "sort_order": 0})
    conn.insert("lab_case_events", {"case_id": cid, "user_id": g.user.id, "status": "sent", "note": "Case created from a progress note",
                                    "created_at": now_str()})
    audit.record("lab_case_created", "patient", patient["id"], f"Lab case #{cid}: {c['case_type']} (from a progress note)",
                 {"lab_case_id": cid}, branch_id)
    branch = conn.one("SELECT name FROM branches WHERE id = ?", (branch_id,))
    notify(conn, lab_staff(conn, c["lab_id"]), "lab_case_new", f"New lab case #{cid}: {c['units']} × {c['case_type']}",
           f"From {branch['name'] if branch else 'a branch'}" + (f", install {c['install_on']}" if c["install_on"] else ""), f"/staff/lab/{cid}",
           exclude=g.user.id)
    return cid


def link_note_lab_case(conn, vid, inv) -> None:
    """Link the progress note's lab case to its procedure on the bill (so commission waits for installation)."""
    if not vid:
        return
    v = conn.one("SELECT lab_case_id, lab_json FROM visit_notes WHERE id = ?", (vid,))
    if not v or not v["lab_case_id"]:
        return
    import json
    want = (json.loads(v["lab_json"] or "{}") or {}).get("for") or ""
    desc, _, tooth = want.partition("|")
    items = conn.all("SELECT id, description, tooth FROM invoice_items WHERE invoice_id = ? AND lab_case_id IS NULL ORDER BY id", (inv,))
    hit = next((i for i in items if (i["description"] or "") == desc and (i["tooth"] or "") == tooth), None) \
        or next((i for i in items if (i["description"] or "") == desc), None) or (items[0] if len(items) == 1 else None)
    if hit:
        conn.execute("UPDATE invoice_items SET lab_case_id = ? WHERE id = ?", (v["lab_case_id"], hit["id"]))


def _bill_disc(v) -> tuple[int, int] | None:
    """The bill discount typed on a progress note: (percent in basis points, peso amount in cents); one of them is 0.
    None when it can't be read."""
    if v.get("bill_disc_kind") == "peso":
        amt = parse_money(v.get("bill_disc")) if (v.get("bill_disc") or "").strip() else 0
        return None if amt is None or amt < 0 else (0, amt)
    bp = _pct_bp(v.get("bill_disc"))
    return None if bp is None else (bp, 0)


def bill_discount_cents(total: int, bp: int, cents: int | None) -> int:
    """The bill-level discount on a total: a peso amount (never more than the total) or a percent."""
    return min(total, cents) if cents else round(total * (bp or 0) / 10000)


def visit_lines(conn, raw_lines) -> tuple[list[dict], str]:
    """A progress note's service lines with price, quantity and discount worked out. Returns (lines, error)."""
    from ..fee_schedule import picker_options
    per_count = {o["name"].upper(): o["per_count"] for o in picker_options(conn)}
    lines = []
    for ln in raw_lines:
        if not ln.get("desc"):
            return [], "Each service line needs a service or procedure."
        unit = parse_money(ln["price"]) if ln.get("price") else 0
        qty = to_int(ln.get("qty")) or (max(1, len(_teeth(ln.get("tooth") or ""))) if per_count.get(ln["desc"].upper(), True) else 1)
        disc_bp = _pct_bp(ln.get("disc"))
        if unit is None or not 1 <= qty <= 32 or disc_bp is None:
            return [], f"Check the price, quantity and discount % on “{ln['desc']}”."
        sub = qty * unit
        row = {**ln, "unit": unit, "qty": qty, "sub": sub, "disc_cents": round(sub * disc_bp / 10000)}
        # ₱0 typed over a service that has a price in the fee schedule: free on purpose (e.g. braces removal in the package),
        # not "no price yet" (an unpriced service fills 0.00 too, but has no list price to fall back to)
        if unit == 0 and str(ln.get("price") or "").strip() and fee_price(conn, ln["desc"], ln.get("service_id")) > 0:
            row["price_set"] = True
        lines.append(row)
    return lines, ""


def create_visit_bill(conn, vid: int | None, patient_id: int, branch_id: int, dentist_id: int, visit_date: str, lines: list[dict], bill_bp: int,
                      proc_ids: list[int] | None = None, bill_cents: int = 0, cashier_note: str = "") -> int:
    """The bill for a progress note's services, linked to the note (or to the recorded procedures). Issued and numbered,
    unless a service has no price yet: then it stays a draft for the cashier to set the price and issue it."""
    from ..billing import compute_totals, line_amount, next_invoice_number
    inv = conn.insert("invoices", {"branch_id": branch_id, "patient_id": patient_id, "status": "draft", "created_by": g.user.id,
                                   "created_at": now_str(), "notes": "Progress note", "cashier_note": cashier_note or ""})
    for ln in lines:
        conn.insert("invoice_items", {"invoice_id": inv, "service_id": ln.get("service_id"), "description": ln["desc"], "qty": ln["qty"],
                                      "unit_price_cents": ln["unit"], "discount_cents": ln["disc_cents"],
                                      "amount_cents": line_amount(ln["qty"], ln["unit"], ln["disc_cents"]), "tooth": ln.get("tooth") or "",
                                      "dentist_id": dentist_id, "done_on": visit_date})
    items = conn.all("SELECT * FROM invoice_items WHERE invoice_id = ?", (inv,))
    sub = sum(i["amount_cents"] for i in items)
    conn.update("invoices", inv, compute_totals(items, bill_discount_cents(sub, bill_bp, bill_cents), conn))
    if vid:
        conn.execute("UPDATE visit_notes SET invoice_id = ? WHERE id = ?", (inv, vid))
        link_note_lab_case(conn, vid, inv)
    for pid_ in proc_ids or []:
        conn.execute("UPDATE procedures SET invoice_id = ? WHERE id = ?", (inv, pid_))
    if any(unpriced_line(ln) for ln in lines):
        audit.record("invoice_created", "invoice", inv, "Draft bill from a progress note (prices to set)", branch_id=branch_id)
        return inv
    number = next_invoice_number(conn, branch_id)
    conn.execute("UPDATE invoices SET status = 'issued', number = ?, issued_at = ? WHERE id = ?", (number, today().isoformat(), inv))
    audit.record("invoice_issued", "invoice", inv, f"Issued {number} from a progress note", branch_id=branch_id)
    return inv


BILL_WAIT_DAYS = 60   # work older than this isn't listed as waiting for a bill


def _cannot_bill(conn) -> set[int]:
    """Users who can't make bills (dentists, assistants...): what they record is left for the cashier."""
    from ..permissions import load_user_permissions
    return {u["id"] for u in conn.all("SELECT id, role, access_role FROM users")
            if u["role"] != "super_admin" and "billing.manage" not in load_user_permissions(conn, u["id"], u["access_role"] or u["role"])}


def mark_set_prices(conn, vid, lines: list[dict]) -> None:
    """Lines whose price was changed on the progress note (Edit → Price) count as priced, even at ₱0. The edit also stores
    the price on the note's procedure, which covers prices changed before lines carried the flag."""
    set_ = {((r["description"] or "").split("\n", 1)[0].strip().lower(), r["tooth"] or "")
            for r in conn.all("SELECT description, tooth FROM procedures WHERE visit_note_id = ? AND price_cents IS NOT NULL", (vid,))}
    for ln in lines:
        if ((ln.get("desc") or "").strip().lower(), ln.get("tooth") or "") in set_:
            ln["price_set"] = True


def unpriced_line(ln) -> bool:
    """A ₱0 line with no price chosen yet (filled from the fee schedule / left for the cashier). A price set to ₱0 on
    purpose (Edit → Price on the progress note) is free, not unpriced."""
    return ln["unit"] <= 0 and not ln.get("price_set")


def fee_price(conn, desc: str, service_id=None) -> int:
    """A service's usual price: the fee schedule by name, else the website service's default price, else 0."""
    from ..fee_schedule import picker_options
    name = (desc or "").strip().upper()
    for o in picker_options(conn):
        if o["name"].upper() == name and o["price"]:
            return o["price"]
    if service_id:
        return conn.scalar("SELECT default_price_cents FROM services WHERE id = ?", (service_id,)) or 0
    return 0


def notes_to_bill(conn, branch_ids: list[int], patient_id: int | None = None) -> list[dict]:
    """Work waiting for a bill, newest first: saved progress notes with services, and procedures recorded without a
    progress note (Generate progress note from a plan, Record procedure). Not listed once billed or marked 'no bill
    needed'. Services without a price are listed too (the bill is then a draft for the cashier to price)."""
    import json
    from datetime import timedelta
    if not branch_ids:
        return []
    marks = ",".join("?" * len(branch_ids))
    since = (today() - timedelta(days=BILL_WAIT_DAYS)).isoformat()
    extra, pargs = ("", []) if not patient_id else (" AND x.patient_id = ?", [patient_id])
    no_bill = _cannot_bill(conn)
    out = []
    for v in conn.all("SELECT x.*, p.first_name, p.last_name, b.name AS branch, u.name AS dentist, cu.name AS made_by FROM visit_notes x "
                      "JOIN patients p ON p.id = x.patient_id LEFT JOIN branches b ON b.id = x.branch_id LEFT JOIN users u ON u.id = x.dentist_id "
                      "LEFT JOIN users cu ON cu.id = x.created_by "
                      "WHERE x.status = 'saved' AND x.cancelled_at IS NULL AND x.invoice_id IS NULL AND x.bill_skipped_at IS NULL "
                      f"AND x.branch_id IN ({marks}) AND x.visit_date >= ?{extra} ORDER BY x.visit_date DESC, x.id DESC",
                      [*branch_ids, since, *pargs]):
        # left for the cashier: new notes are flagged; older ones count when saved by someone who couldn't bill
        if not (v["create_bill"] or v["created_by"] in no_bill):
            continue
        try:
            raw = [r for r in json.loads(v["lines_json"] or "[]") if not r.get("xray_id")]   # X-rays are paid in the X-ray section
        except ValueError:
            continue
        lines, err = visit_lines(conn, raw)
        if err or not lines:
            continue
        mark_set_prices(conn, v["id"], lines)
        for ln in lines:
            if unpriced_line(ln):
                ln["unit"] = fee_price(conn, ln["desc"], ln.get("service_id"))
                ln["sub"] = ln["qty"] * ln["unit"]
        total = sum(l["sub"] - l["disc_cents"] for l in lines)
        out.append({**dict(v), "kind": "note", "lines": lines, "unpriced": any(unpriced_line(l) for l in lines),
                    "estimate": total - bill_discount_cents(total, v["bill_discount_bp"], v["bill_discount_cents"]), "bill_discount_bp": v["bill_discount_bp"] or 0,
                    "bill_discount_cents": v["bill_discount_cents"] or 0,
                    "services": ", ".join(l["desc"] for l in lines)})
    groups: dict[tuple, dict] = {}
    for r in conn.all("SELECT x.*, p.first_name, p.last_name, b.name AS branch, u.name AS dentist FROM procedures x "
                      "JOIN patients p ON p.id = x.patient_id LEFT JOIN branches b ON b.id = x.branch_id LEFT JOIN users u ON u.id = x.performed_by "
                      "WHERE x.status = 'completed' AND x.visit_note_id IS NULL AND x.invoice_id IS NULL AND x.bill_skipped_at IS NULL "
                      "AND x.legacy_key IS NULL AND x.xray_id IS NULL "
                      f"AND x.branch_id IN ({marks}) AND substr(COALESCE(x.performed_at, x.created_at), 1, 10) >= ?{extra} "
                      "ORDER BY x.performed_at DESC, x.id", [*branch_ids, since, *pargs]):
        day = (r["performed_at"] or r["created_at"])[:10]
        g_ = groups.setdefault((r["patient_id"], day, r["performed_by"], r["branch_id"]), {
            "kind": "proc", "id": r["id"], "patient_id": r["patient_id"], "first_name": r["first_name"], "last_name": r["last_name"],
            "branch": r["branch"], "branch_id": r["branch_id"], "dentist": r["dentist"], "dentist_id": r["performed_by"], "visit_date": day,
            "bill_discount_bp": 0, "lines": [], "proc_ids": [], "made_by": r["dentist"]})
        unit = r["price_cents"] if r["price_cents"] is not None else fee_price(conn, r["description"], r["service_id"])
        g_["lines"].append({"service_id": r["service_id"], "desc": r["description"], "tooth": r["tooth"] or "", "qty": 1, "unit": unit,
                            "sub": unit, "disc_cents": 0, "price_set": r["price_cents"] is not None})
        g_["proc_ids"].append(r["id"])
    for g_ in groups.values():
        g_["estimate"] = sum(l["sub"] for l in g_["lines"])
        g_["unpriced"] = any(unpriced_line(l) for l in g_["lines"])
        g_["services"] = ", ".join(l["desc"] for l in g_["lines"])
        out.append(g_)
    out.sort(key=lambda x: (x["visit_date"] or "", x["id"]), reverse=True)
    return out


@bp.route("/<int:patient_id>/procedures/bill", methods=["POST"])
@require("billing.manage")
def procedures_bill(patient_id):
    """Cashier: bill procedures that were recorded without a progress note, or mark them as not needing a bill."""
    conn = get_db()
    _load(patient_id)
    back = request.form.get("next") or url_for("patients.detail", patient_id=patient_id, tab="billing")
    if not back.startswith("/") or back.startswith("//"):
        back = url_for("patients.detail", patient_id=patient_id, tab="billing")
    ids = [i for i in (to_int(x) for x in request.form.get("ids", "").split(",")) if i][:50]
    entry = next((e for e in notes_to_bill(conn, g.user.branch_ids, patient_id) if e["kind"] == "proc" and set(ids) == set(e["proc_ids"])), None)
    if not entry:
        flash("These procedures were already billed or aren't waiting for a bill.", "info")
        return redirect(back)
    if request.form.get("action") == "skip":
        conn.execute(f"UPDATE procedures SET bill_skipped_at = ?, bill_skipped_by = ? WHERE id IN ({','.join('?' * len(ids))})",
                     [now_str(), g.user.id, *ids])
        audit.record("procedures_bill_skipped", "patient", patient_id, f"Procedures of {entry['visit_date']}: no bill needed",
                     {"procedure_ids": ids}, entry["branch_id"])
        flash("Marked as not needing a bill.", "success")
        return redirect(back)
    with conn.transaction(immediate=True):
        inv = create_visit_bill(conn, None, patient_id, entry["branch_id"], entry["dentist_id"], entry["visit_date"], entry["lines"], 0, ids)
    flash("Bill created." + (" Set the price of the services that have none, then issue it." if entry["unpriced"] else " Add the payment now."),
          "success")
    return redirect(url_for("billing.invoice", invoice_id=inv))


@bp.route("/<int:patient_id>/visit-note/<int:vid>/bill", methods=["POST"])
@require("billing.manage")
def visit_note_bill(patient_id, vid):
    """Cashier: create the bill from a progress note, or mark that it doesn't need one."""
    import json
    conn = get_db()
    _load(patient_id)
    v = conn.one("SELECT * FROM visit_notes WHERE id = ? AND patient_id = ? AND status = 'saved' AND cancelled_at IS NULL", (vid, patient_id))
    back = request.form.get("next") or url_for("patients.detail", patient_id=patient_id, tab="billing")
    if not back.startswith("/") or back.startswith("//"):
        back = url_for("patients.detail", patient_id=patient_id, tab="billing")
    if not v or not v["branch_id"] or not g.user.in_branch(v["branch_id"]):
        abort(404)
    if v["invoice_id"]:
        flash("This progress note already has a bill.", "info")
        return redirect(back)
    if request.form.get("action") == "skip":
        conn.execute("UPDATE visit_notes SET bill_skipped_at = ?, bill_skipped_by = ? WHERE id = ?", (now_str(), g.user.id, vid))
        audit.record("visit_note_bill_skipped", "patient", patient_id, f"Progress note of {v['visit_date']}: no bill needed",
                     {"visit_note_id": vid}, v["branch_id"])
        flash("Marked as not needing a bill.", "success")
        return redirect(back)
    lines, err = visit_lines(conn, [r for r in json.loads(v["lines_json"] or "[]") if not r.get("xray_id")])
    if err or not lines:
        flash(err or "This progress note has no services to bill (X-rays are paid in the X-ray section).", "error")
        return redirect(back)
    mark_set_prices(conn, vid, lines)
    for ln in lines:
        if unpriced_line(ln):
            ln["unit"] = fee_price(conn, ln["desc"], ln.get("service_id"))
            ln["sub"] = ln["qty"] * ln["unit"]
    with conn.transaction(immediate=True):
        if conn.scalar("SELECT invoice_id FROM visit_notes WHERE id = ?", (vid,)):
            flash("This progress note already has a bill.", "info")
            return redirect(back)
        inv = create_visit_bill(conn, vid, patient_id, v["branch_id"], v["dentist_id"], v["visit_date"], lines, v["bill_discount_bp"] or 0,
                                bill_cents=v["bill_discount_cents"] or 0, cashier_note=v["cashier_note"] or "")
    unpriced = any(unpriced_line(ln) for ln in lines)
    flash("Bill created from the progress note." + (" Set the price of the services that have none, then issue it." if unpriced
                                                    else " Add the payment now."), "success")
    return redirect(url_for("billing.invoice", invoice_id=inv))


def _store_draft(conn, patient_id, v, draft_id=None):
    import json
    row = {"patient_id": patient_id, "branch_id": v["branch_id"], "dentist_id": v["dentist_id"],
           "visit_date": v["visit_date"] or today().isoformat(), "recall_date": v["recall_date"] or None,
           "recall_reason": v["recall_reason"], "recalls_json": json.dumps(v["recalls"]) if v["recalls"] else "",
           "body": v["body"], "lines_json": json.dumps(v["lines"]),
           "bill_discount_bp": (_bill_disc(v) or (0, 0))[0], "bill_discount_cents": (_bill_disc(v) or (0, 0))[1],
           "cashier_note": v["cashier_note"], "lab_json": json.dumps(v.get("lab")) if v.get("lab") else "",
           "create_bill": v["create_bill"], "status": "draft",
           "updated_at": now_str()}
    if draft_id:
        conn.update("visit_notes", draft_id, row)
        return draft_id
    return conn.insert("visit_notes", {**row, "created_by": g.user.id, "created_at": now_str()})


@bp.route("/<int:patient_id>/visit-note", methods=["POST"])
@require("progress.add")
def visit_note(patient_id):
    from ..billing import compute_totals, line_amount, next_invoice_number
    from ..uploads import save_signature
    conn = get_db()
    p = _load(patient_id)
    _require_clinical(patient_id, edit=True, perm="progress.add")
    v = _visit_form()
    draft_id = to_int(request.form.get("draft_id"))
    if draft_id and not conn.one("SELECT id FROM visit_notes WHERE id = ? AND patient_id = ? AND status = 'draft'", (draft_id, patient_id)):
        abort(404)

    def back_to_draft(msg, kind="error"):
        did = _store_draft(conn, patient_id, v, draft_id)
        flash(msg, kind)
        return redirect(url_for("patients.detail", patient_id=patient_id, tab="notes", draft=did) + "#dlg-pn")

    if request.form.get("action") == "draft":
        did = _store_draft(conn, patient_id, v, draft_id)
        audit.record("visit_note_draft", "patient", patient_id, "Saved a progress note draft", {"visit_note_id": did})
        flash("Draft saved. Open it from Progress Notes to continue.", "success")
        return redirect(url_for("patients.detail", patient_id=patient_id, tab="notes"))

    # ---- validate
    visit = parse_date(v["visit_date"])
    if not visit or visit > today():
        return back_to_draft("Enter the visit date (not in the future).")
    recalls = []
    for rc in v["recalls"]:
        if not rc["date"]:
            continue
        d = parse_date(rc["date"])
        if not d:
            return back_to_draft("Enter a valid recall date.")
        if d <= visit:
            return back_to_draft("Each recall date must be after the visit date.")
        recalls.append((d, rc["reason"]))
    recalls.sort()
    recall = recalls[0][0] if recalls else None
    dentist_id = g.user.id if g.user.role == "dentist" else v["dentist_id"]
    if not dentist_id or not conn.one("SELECT id FROM users WHERE id = ? AND role = 'dentist'", (dentist_id,)):
        return back_to_draft("Choose the dentist who did the work.")
    branch_id = v["branch_id"]
    if not branch_id or not g.user.in_branch(branch_id):
        return back_to_draft("Choose one of your branches.")
    lines, lerr = visit_lines(conn, v["lines"])
    if lerr:
        return back_to_draft(lerr)
    if not lines and not v["body"]:
        return back_to_draft("Add at least one service, or write the notes.")
    disc = _bill_disc(v)
    if disc is None:
        return back_to_draft("Enter the bill discount as a percent (e.g. 10) or a peso amount (e.g. 500).")
    bill_bp, bill_cents = disc
    lab_case, lab_err = _note_lab_case(conn, v, patient_id, branch_id, dentist_id, visit)
    if lab_err:
        return back_to_draft(lab_err)
    # X-rays (panoramic, cephalometric, CBCT...) stay in the progress note, but are paid in the X-ray section
    from .xray import type_for
    xtypes = [type_for(conn, ln["desc"]) for ln in lines]
    xray_lines = [(ln, t) for ln, t in zip(lines, xtypes) if t]
    all_lines, lines = lines, [ln for ln, t in zip(lines, xtypes) if not t]
    priced = any(l["unit"] > 0 for l in lines)
    make_bill = bool(v["create_bill"]) and g.user.can("billing.manage") and priced
    # Someone without billing rights (a dentist): the bill is left for the cashier, who is notified. Services saved
    # without a price by someone who can bill are left the same way (they wait in "To bill" until priced).
    needs_bill = bool(lines) and (not g.user.can("billing.manage") or (bool(v["create_bill"]) and not priced))
    files = [f for f in request.files.getlist("files") if f and f.filename]
    if files and not g.user.can("documents.upload"):
        abort(403)
    sig_name = ""
    if request.form.get("signature"):
        sig_name, err = save_signature(request.form["signature"])
        if err:
            return back_to_draft(err)
    saved_docs = []
    for f in files[:10]:
        stored, mime, size, original, err = save_document(f)
        if err:
            return back_to_draft(f"{f.filename}: {err}")
        saved_docs.append((stored, mime, size, original))

    # ---- save everything together
    import json
    with conn.transaction(immediate=True):
        xray = None
        if xray_lines:
            from .xray import create_from_visit
            xray = create_from_visit(conn, patient_id, branch_id, dentist_id, visit.isoformat(), xray_lines)
            for raw, t in zip(v["lines"], xtypes):
                if t:
                    raw["xray_id"] = xray[0]
        row = {"patient_id": patient_id, "branch_id": branch_id, "dentist_id": dentist_id, "visit_date": visit.isoformat(),
               "recall_date": recall.isoformat() if recall else None, "recall_reason": recalls[0][1] if recalls else "",
               "recalls_json": json.dumps([{"date": d.isoformat(), "reason": r} for d, r in recalls]) if len(recalls) > 1 else "",
               "body": v["body"],
               "lines_json": json.dumps(v["lines"]), "bill_discount_bp": bill_bp, "bill_discount_cents": bill_cents, "cashier_note": v["cashier_note"], "create_bill": 1 if (make_bill or needs_bill) else 0,
               "status": "saved", "signature_name": sig_name, "updated_at": now_str()}
        if draft_id:
            conn.update("visit_notes", draft_id, row)
            vid = draft_id
        else:
            vid = conn.insert("visit_notes", {**row, "created_by": g.user.id, "created_at": now_str()})
        for ln, t in zip(all_lines, xtypes):
            conn.insert("procedures", {"patient_id": patient_id, "service_id": ln["service_id"], "branch_id": branch_id,
                                       "tooth": ln["tooth"], "description": ln["desc"], "status": "completed", "performed_by": dentist_id,
                                       "performed_at": visit.isoformat(), "created_at": now_str(), "visit_note_id": vid,
                                       "xray_id": xray[0] if t else None})
        if xray:
            conn.execute("UPDATE xrays SET visit_note_id = ? WHERE id = ?", (vid, xray[0]))
            from ..approvals import approvers as _appr
            from ..notices import notify as _notify
            _notify(conn, _appr(conn, "xray.manage", branch_id), "to_bill",
                    f"X-ray to collect: {', '.join(t['name'] for _, t in xray_lines)} ({xray[1]})",
                    "Added in a progress note. Collect the payment in the X-ray section.",
                    url_for("xray.detail", xray_id=xray[0]), exclude=g.user.id)
        upd = {}
        if lab_case:
            upd["lab_case_id"] = _create_note_lab_case(conn, lab_case, p, branch_id, dentist_id, visit)
            upd["lab_json"] = json.dumps(v["lab"])
            conn.update("visit_notes", vid, upd)          # before the bill, so the bill links the case to its procedure
        if v["body"]:
            upd["note_id"] = conn.insert("clinical_notes", {"patient_id": patient_id, "author_id": g.user.id, "body": v["body"],
                                                            "created_at": now_str()})
        fu_ids = []
        for d, r in recalls:
            fu_ids.append(conn.insert("follow_ups", {
                "branch_id": branch_id, "patient_id": patient_id, "kind": "recall",
                "title": "Recall" + (f": {r}" if r else ""), "due_at": d.isoformat() + " 09:00",
                "status": "open", "notes": "From progress note", "created_at": now_str(), "created_by": g.user.id}))
        if fu_ids:
            upd["followup_id"] = fu_ids[0]
            upd["recall_followup_ids"] = ",".join(map(str, fu_ids))
        for stored, mime, size, original in saved_docs:
            conn.insert("patient_documents", {"patient_id": patient_id, "category": "clinical_photo", "clinical": 1, "original_name": original,
                                              "stored_name": stored, "mime": mime, "size_bytes": size, "uploaded_by": g.user.id,
                                              "uploaded_at": now_str(), "visit_note_id": vid})
        if make_bill:
            upd["invoice_id"] = create_visit_bill(conn, vid, patient_id, branch_id, dentist_id, visit.isoformat(), lines, bill_bp, bill_cents=bill_cents,
                                                  cashier_note=v["cashier_note"])
        elif needs_bill:
            from ..approvals import approvers
            from ..notices import notify
            dname = conn.scalar("SELECT name FROM users WHERE id = ?", (dentist_id,)) or "the dentist"
            n_svc = len(lines)
            notify(conn, approvers(conn, "billing.manage", branch_id), "to_bill",
                   f"Progress note to bill: {n_svc} service{'s' if n_svc != 1 else ''} by {dname}",
                   "Open the patient's Bills & Payment and press Create bill.",
                   url_for("patients.detail", patient_id=patient_id, tab="billing"), exclude=g.user.id)
        if upd:
            conn.update("visit_notes", vid, upd)
        audit.record("visit_note_saved", "patient", patient_id,
                     f"Progress note for {visit.isoformat()}: {len(lines)} service(s)" + (", bill created" if make_bill else "")
                     + (", signed by patient" if sig_name else ""), {"visit_note_id": vid}, branch_id)
    flash("Progress note saved" + (" and the bill was created. Add the payment from Bills & Payment." if make_bill
                                   else ". The cashier was notified to create the bill." if needs_bill else ".")
          + (f" X-ray {xray[1]} was added to the X-ray section for payment." if xray else "")
          + (f" Lab case #{upd['lab_case_id']} was sent to the laboratory." if lab_case else ""), "success")
    return redirect(url_for("patients.detail", patient_id=patient_id, tab="notes"))


@bp.route("/<int:patient_id>/visit-notes/<int:vid>/delete", methods=["POST"])
@require("progress.add")
def visit_note_delete(patient_id, vid):
    conn = get_db()
    _load(patient_id)
    _require_clinical(patient_id)
    d = conn.one("SELECT * FROM visit_notes WHERE id = ? AND patient_id = ? AND status = 'draft'", (vid, patient_id))
    if not d:
        abort(404)
    if d["created_by"] != g.user.id and not g.user.can("progress.actions"):
        abort(403)
    conn.execute("DELETE FROM visit_notes WHERE id = ?", (vid,))
    audit.record("visit_note_draft_deleted", "patient", patient_id, "Deleted a progress note draft", {"visit_note_id": vid})
    flash("Draft deleted.", "success")
    return redirect(url_for("patients.detail", patient_id=patient_id, tab="notes"))


@bp.route("/<int:patient_id>/visit-notes/<int:vid>/cancel", methods=["POST"])
@require("progress.actions")
def visit_note_cancel(patient_id, vid):
    """Cancel a saved visit: it leaves the progress notes and its open recall follow-up is cancelled.
    The record and the patient's signature are kept (not erased), for the clinic's records."""
    conn = get_db()
    _load(patient_id)
    _require_clinical(patient_id)
    v = conn.one("SELECT * FROM visit_notes WHERE id = ? AND patient_id = ? AND status = 'saved' AND cancelled_at IS NULL", (vid, patient_id))
    if not v:
        abort(404)
    reason = clean(request.form.get("reason"), 300)
    if len(reason) < 3:
        flash("Enter the reason for cancelling the visit.", "error")
        return redirect(url_for("patients.detail", patient_id=patient_id, tab="notes"))
    with conn.transaction():
        conn.execute("UPDATE visit_notes SET cancelled_at = ?, cancelled_by = ?, cancel_reason = ? WHERE id = ?", (now_str(), g.user.id, reason, vid))
        xr = conn.one("SELECT id, number FROM xrays WHERE visit_note_id = ? AND status = 'ok'", (vid,))
        xr_kept = None
        if xr:
            if conn.scalar("SELECT COUNT(*) FROM xray_payments WHERE xray_id = ? AND status = 'valid'", (xr["id"],)):
                xr_kept = xr["number"]
            else:
                conn.execute("UPDATE xrays SET status = 'void', void_reason = ?, voided_by = ?, voided_at = ? WHERE id = ?",
                             (f"Progress note cancelled: {reason}"[:300], g.user.id, now_str(), xr["id"]))
        n = 0
        fids = {int(x) for x in (v["recall_followup_ids"] or "").split(",") if x.strip().isdigit()} | ({v["followup_id"]} if v["followup_id"] else set())
        for fid in fids:
            n += conn.execute("UPDATE follow_ups SET status = 'cancelled' WHERE id = ? AND status = 'open'", (fid,)).rowcount
        audit.record("visit_note_cancelled", "patient", patient_id, "Cancelled a progress note visit" + (f" and its recall{'s' if n > 1 else ''}" if n else ""),
                     {"visit_note_id": vid, "reason": reason, "recall_cancelled": bool(n)}, branch_id=v["branch_id"])
    flash("Visit cancelled." + ((" Its recall reminders were cancelled too." if n > 1 else " Its recall reminder was cancelled too.") if n else "")
          + (f" X-ray {xr_kept} has payments, so it was kept: void it in the X-ray section if needed." if xr_kept else ""), "success")
    return redirect(url_for("patients.detail", patient_id=patient_id, tab="notes"))


@bp.route("/<int:patient_id>/visit-notes/<int:vid>/signature")
@require("patients.view")
def visit_note_signature(patient_id, vid):
    conn = get_db()
    _load(patient_id)
    _require_clinical(patient_id)
    d = conn.one("SELECT signature_name FROM visit_notes WHERE id = ? AND patient_id = ?", (vid, patient_id))
    if not d or not d["signature_name"]:
        abort(404)
    resp = send_file(document_path(d["signature_name"]), mimetype="image/png", max_age=0)
    resp.headers["Cache-Control"] = "private, no-store"
    return resp
