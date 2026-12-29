"""Dentist performance report: production, volume, growth and conversion per dentist for a period.

Definitions (all for the chosen period and branches):
- Production: bill lines with the dentist and a "done" date in the period (bills not voided or draft), after line discounts.
  Net production takes off the lab fees on those lines.
- Visit: a patient-day where the dentist did a billed procedure or had a completed appointment.
- Revenue per visit: production ÷ visits.  Production per day: production ÷ days the dentist had visits.
- Most improved: production growth vs. the previous period of the same length (only when that had production).
- Case acceptance: treatment plans (made in the period, not draft) and quotations (given in the period) by the dentist;
  accepted = accepted / in progress / completed plans and accepted or billed quotations.
- New patients: patients whose first visit ever (any dentist) was in the period with this dentist; converted = they had
  a billed treatment by this dentist (not only a consultation or X-ray) by the end of the period.
- Return rate: patients seen in the period who had seen this dentist before the period ÷ patients seen.
- No-show rate: the dentist's appointments in the period marked no-show ÷ (completed + no-show).
"""
from __future__ import annotations

from datetime import date, timedelta

CONSULT_WORDS = ("consult", "check-up", "checkup", "x-ray", "xray", "panoramic", "periapical", "cephalometric")


def _marks(ids):
    return ",".join("?" * len(ids)) or "NULL"


def previous_period(start: date, end: date) -> tuple[date, date]:
    days = (end - start).days + 1
    return start - timedelta(days=days), start - timedelta(days=1)


def _production(conn, start, end, bids):
    rows = conn.all(
        "SELECT ii.dentist_id AS d, SUM(ii.amount_cents) AS gross, SUM(COALESCE(ii.lab_fee_cents, 0)) AS lab, COUNT(*) AS n, "
        "COUNT(DISTINCT i.patient_id || '|' || ii.done_on) AS visits FROM invoice_items ii JOIN invoices i ON i.id = ii.invoice_id "
        f"WHERE i.status = 'issued' AND ii.dentist_id IS NOT NULL AND ii.amount_cents > 0 AND ii.done_on BETWEEN ? AND ? AND i.branch_id IN ({_marks(bids)}) "
        "GROUP BY ii.dentist_id", [start.isoformat(), end.isoformat(), *bids])
    return {r["d"]: r for r in rows}


def _visits(conn, start, end, bids) -> dict[int, set]:
    """{dentist: {(patient, day), ...}} from billed procedures and completed appointments."""
    out: dict[int, set] = {}
    for r in conn.all(
            "SELECT ii.dentist_id AS d, i.patient_id AS p, ii.done_on AS day FROM invoice_items ii JOIN invoices i ON i.id = ii.invoice_id "
            f"WHERE i.status = 'issued' AND ii.dentist_id IS NOT NULL AND ii.done_on BETWEEN ? AND ? AND i.branch_id IN ({_marks(bids)})",
            [start.isoformat(), end.isoformat(), *bids]):
        out.setdefault(r["d"], set()).add((r["p"], r["day"]))
    for r in conn.all(
            "SELECT dentist_id AS d, patient_id AS p, substr(start_at, 1, 10) AS day FROM appointments "
            f"WHERE status = 'completed' AND dentist_id IS NOT NULL AND substr(start_at, 1, 10) BETWEEN ? AND ? AND branch_id IN ({_marks(bids)})",
            [start.isoformat(), end.isoformat(), *bids]):
        out.setdefault(r["d"], set()).add((r["p"], r["day"]))
    return out


def compute(conn, start: date, end: date, bids: list[int]) -> list[dict]:
    s, e = start.isoformat(), end.isoformat()
    ps, pe = previous_period(start, end)
    prod, prev = _production(conn, start, end, bids), _production(conn, ps, pe, bids)
    visits = _visits(conn, start, end, bids)
    dentists = set(prod) | set(visits)

    # case acceptance: treatment plans + quotations
    cases: dict[int, list] = {}
    for r in conn.all(
            "SELECT t.dentist_id AS d, t.status FROM treatment_plans t JOIN patients p ON p.id = t.patient_id "
            "WHERE t.dentist_id IS NOT NULL AND t.status != 'draft' AND substr(t.created_at, 1, 10) BETWEEN ? AND ? "
            f"AND (p.preferred_branch_id IS NULL OR p.preferred_branch_id IN ({_marks(bids)}))", [s, e, *bids]):
        cases.setdefault(r["d"], [0, 0, 0])
        cases[r["d"]][0] += 1
        cases[r["d"]][1] += r["status"] in ("accepted", "in_progress", "completed")
    for r in conn.all(
            "SELECT dentist_id AS d, status, invoice_id, total_cents FROM quotations WHERE dentist_id IS NOT NULL AND status != 'draft' "
            f"AND substr(COALESCE(issued_at, created_at), 1, 10) BETWEEN ? AND ? AND branch_id IN ({_marks(bids)})", [s, e, *bids]):
        c = cases.setdefault(r["d"], [0, 0, 0])
        c[0] += 1
        if r["status"] == "accepted" or r["invoice_id"]:
            c[1] += 1
            c[2] += r["total_cents"] or 0
    dentists |= set(cases)

    # first visit ever per patient (any dentist): billed procedure or completed appointment
    first: dict[int, tuple] = {}
    for r in conn.all(
            "SELECT i.patient_id AS p, ii.done_on AS day, ii.dentist_id AS d FROM invoice_items ii JOIN invoices i ON i.id = ii.invoice_id "
            "WHERE i.status = 'issued' AND ii.done_on IS NOT NULL AND ii.dentist_id IS NOT NULL "
            "UNION ALL SELECT patient_id, substr(start_at, 1, 10), dentist_id FROM appointments WHERE status = 'completed' AND dentist_id IS NOT NULL "
            "ORDER BY 2"):
        if r["p"] not in first:
            first[r["p"]] = (r["day"], r["d"])
    treated = {(r["p"], r["d"]) for r in conn.all(
        "SELECT DISTINCT i.patient_id AS p, ii.dentist_id AS d, ii.description FROM invoice_items ii JOIN invoices i ON i.id = ii.invoice_id "
        "WHERE i.status = 'issued' AND ii.amount_cents > 0 AND COALESCE(ii.xray, 0) != 1 AND ii.dentist_id IS NOT NULL AND ii.done_on <= ?", (e,))
        if not any(w in (r["description"] or "").lower() for w in CONSULT_WORDS)}
    seen_here = {p for d in visits for (p, _day) in visits[d]}
    newp: dict[int, list] = {}
    for p, (day, d) in first.items():
        if s <= day <= e and p in seen_here and (p, day) in visits.get(d, set()):
            c = newp.setdefault(d, [0, 0])
            c[0] += 1
            c[1] += (p, d) in treated

    # returning patients: seen this dentist before the period
    before = {}
    for r in conn.all(
            "SELECT DISTINCT ii.dentist_id AS d, i.patient_id AS p FROM invoice_items ii JOIN invoices i ON i.id = ii.invoice_id "
            "WHERE i.status = 'issued' AND ii.dentist_id IS NOT NULL AND ii.done_on < ? "
            "UNION SELECT dentist_id, patient_id FROM appointments WHERE status = 'completed' AND dentist_id IS NOT NULL AND substr(start_at, 1, 10) < ?",
            (s, s)):
        before.setdefault(r["d"], set()).add(r["p"])

    # appointments: no-shows
    appts = {r["d"]: r for r in conn.all(
        "SELECT dentist_id AS d, SUM(status = 'completed') AS done, SUM(status = 'no_show') AS noshow, SUM(status = 'cancelled') AS cancelled "
        f"FROM appointments WHERE dentist_id IS NOT NULL AND substr(start_at, 1, 10) BETWEEN ? AND ? AND branch_id IN ({_marks(bids)}) "
        "GROUP BY dentist_id", [s, e, *bids])}

    # top procedure
    top = {}
    for r in conn.all(
            "SELECT ii.dentist_id AS d, ii.description AS x, COUNT(*) AS n FROM invoice_items ii JOIN invoices i ON i.id = ii.invoice_id "
            f"WHERE i.status = 'issued' AND ii.dentist_id IS NOT NULL AND ii.amount_cents > 0 AND ii.done_on BETWEEN ? AND ? AND i.branch_id IN ({_marks(bids)}) "
            "GROUP BY ii.dentist_id, ii.description ORDER BY n DESC", [s, e, *bids]):
        top.setdefault(r["d"], ((r["x"] or "").split(" · ")[0], r["n"]))

    names = {u["id"]: u["name"] for u in conn.all(f"SELECT id, name FROM users WHERE id IN ({_marks(list(dentists))})", list(dentists))} if dentists else {}
    out = []
    for d in dentists:
        p, q = prod.get(d), prev.get(d)
        gross = p["gross"] if p else 0
        lab = p["lab"] if p else 0
        v = visits.get(d, set())
        patients = {x for (x, _day) in v}
        days = {day for (_p, day) in v}
        pg = q["gross"] if q else 0
        c = cases.get(d, [0, 0, 0])
        n = newp.get(d, [0, 0])
        a = appts.get(d)
        ret = len(patients & before.get(d, set()))
        attended = (a["done"] or 0) + (a["noshow"] or 0) if a else 0
        out.append({
            "dentist_id": d, "name": names.get(d, "—"),
            "production": gross, "net": gross - lab, "lab": lab, "procedures": p["n"] if p else 0,
            "visits": len(v), "patients": len(patients), "days": len(days),
            "per_visit": round(gross / len(v)) if v else 0, "per_day": round(gross / len(days)) if days else 0,
            "prev_production": pg, "growth": round((gross - pg) * 100 / pg, 1) if pg > 0 else None,
            "presented": c[0], "accepted": c[1], "accepted_value": c[2],
            "acceptance": round(c[1] * 100 / c[0], 1) if c[0] else None,
            "new_patients": n[0], "converted": n[1], "conversion": round(n[1] * 100 / n[0], 1) if n[0] else None,
            "returning": ret, "return_rate": round(ret * 100 / len(patients), 1) if patients else None,
            "no_shows": a["noshow"] or 0 if a else 0, "cancelled": a["cancelled"] or 0 if a else 0,
            "no_show_rate": round((a["noshow"] or 0) * 100 / attended, 1) if attended else None,
            "top": top.get(d),
        })
    out.sort(key=lambda r: (-r["production"], r["name"]))
    return out


# (key, title, value field, how it's shown, higher is better, minimum to qualify)
AWARDS = [
    ("production", "Production & volume", "🏆 Highest earner", "production", "peso", True, None, "Total production from completed treatments"),
    ("visits", "Production & volume", "👥 Most patients seen", "visits", "num", True, None, "Completed patient visits"),
    ("per_visit", "Production & volume", "💎 Highest revenue per patient", "per_visit", "peso", True, ("visits", 5), "Average production per visit (5+ visits)"),
    ("growth", "Production & volume", "📈 Most improved", "growth", "pct", True, None, "Production growth vs. the previous period"),
    ("acceptance", "Growth & conversion", "✅ Highest case acceptance", "acceptance", "pct", True, ("presented", 3), "Treatment plans / quotations accepted (3+ presented)"),
    ("converted", "Growth & conversion", "🌱 Most new patients converted", "converted", "num", True, None, "First-time patients who went on to treatment"),
    ("return_rate", "Growth & conversion", "🔁 Best return rate", "return_rate", "pct", True, ("patients", 5), "Patients who had seen the dentist before (5+ patients)"),
    ("per_day", "More", "⚡ Most productive day", "per_day", "peso", True, ("days", 3), "Average production per day worked (3+ days)"),
    ("procedures", "More", "🦷 Most procedures done", "procedures", "num", True, None, "Billed procedures"),
    ("no_show_rate", "More", "📅 Lowest no-show rate", "no_show_rate", "pct", False, ("visits", 10), "Missed appointments (10+ visits)"),
]


def awards(rows: list[dict]) -> list[dict]:
    out = []
    for key, group, title, field, kind, higher, minimum, hint in AWARDS:
        cands = [r for r in rows if r.get(field) is not None and (not minimum or (r.get(minimum[0]) or 0) >= minimum[1])]
        cands = [r for r in cands if (r[field] > 0 if higher else True)]
        if not cands:
            out.append({"key": key, "group": group, "title": title, "hint": hint, "kind": kind, "winner": None})
            continue
        best = max(cands, key=lambda r: r[field]) if higher else min(cands, key=lambda r: r[field])
        ties = [r["name"] for r in cands if r[field] == best[field]]
        out.append({"key": key, "group": group, "title": title, "hint": hint, "kind": kind, "winner": ", ".join(ties), "value": best[field]})
    return out
