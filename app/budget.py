"""Budget allocation: monthly budget lines vs. actual spending (posted clinic expenses and lab expenses).

A line is for a place ('all', 'b:<branch id>' or 'lab'), and optionally one department and one expense category; empty
means "any". Its actual = the expenses of that month that match all of its filters. An expense's department is the one
chosen on it, otherwise taken from its category (DEPT_FOR_CATEGORY); lab expenses default to Laboratory."""
from __future__ import annotations

DEPARTMENTS = ["Operations", "Dental (clinic)", "Front desk", "Laboratory", "Logistics", "Marketing", "Engineering / Maintenance",
               "Finance", "HR", "Administration"]
DEPT_FOR_CATEGORY = {
    "Dental supplies": "Logistics", "Office supplies": "Logistics", "Pantry & cleaning supplies": "Logistics",
    "Transportation & delivery": "Logistics", "Laboratory fees": "Dental (clinic)", "Marketing & advertising": "Marketing",
    "Equipment & maintenance": "Engineering / Maintenance", "Repairs": "Engineering / Maintenance",
    "Professional fees": "Finance", "Taxes, permits & licenses": "Finance", "Salaries & wages": "HR",
    "Rent": "Operations", "Electricity": "Operations", "Water": "Operations", "Internet & phone": "Operations",
    "Food & meals": "Operations", "Miscellaneous": "Operations",
}


def dept_of(category: str, department: str, lab: bool = False) -> str:
    if department:
        return department
    return "Laboratory" if lab else DEPT_FOR_CATEGORY.get(category, "Operations")


def categories() -> list[str]:
    from .views.expenses import CATEGORIES as C
    from .views.lab_expenses import CATEGORIES as L
    return list(dict.fromkeys(C + L))


def spending(conn, month: str) -> list[dict]:
    """Every expense of the month that counts: posted clinic expenses and lab expenses not voided."""
    out = []
    for e in conn.all("SELECT e.id, e.branch_id, b.name AS branch, e.category, e.department, e.amount_cents, e.expense_date, e.item, e.payee "
                      "FROM expenses e JOIN branches b ON b.id = e.branch_id WHERE e.status = 'posted' AND substr(e.expense_date, 1, 7) = ?",
                      (month,)):
        out.append({"kind": "clinic", "id": e["id"], "place": f"b:{e['branch_id']}", "place_name": e["branch"], "category": e["category"],
                    "department": dept_of(e["category"], e["department"]), "amount": e["amount_cents"], "date": e["expense_date"],
                    "what": e["item"] or e["payee"] or ""})
    for e in conn.all("SELECT id, category, department, amount_cents, expense_date, item, payee FROM lab_expenses "
                      "WHERE status != 'void' AND substr(expense_date, 1, 7) = ?", (month,)):
        out.append({"kind": "lab", "id": e["id"], "place": "lab", "place_name": "Laboratory", "category": e["category"],
                    "department": dept_of(e["category"], e["department"], lab=True), "amount": e["amount_cents"], "date": e["expense_date"],
                    "what": e["item"] or e["payee"] or ""})
    return out


def matches(line, e) -> bool:
    if line["place"] != "all" and line["place"] != e["place"]:
        return False
    if line["department"] and line["department"] != e["department"]:
        return False
    if line["category"] and line["category"] != e["category"]:
        return False
    return True


def place_names(conn) -> dict[str, str]:
    out = {"all": "All (clinic and lab)"}
    out.update({f"b:{b['id']}": b["name"] for b in conn.all("SELECT id, name FROM branches WHERE active = 1 ORDER BY sort_order, id")})
    out["lab"] = "Laboratory"
    return out


def report(conn, month: str) -> dict:
    names = place_names(conn)
    lines = [dict(r) for r in conn.all("SELECT * FROM budget_lines WHERE month = ? ORDER BY place, department, category, id", (month,))]
    spend = spending(conn, month)
    covered = set()
    for l in lines:
        hits = [e for e in spend if matches(l, e)]
        l["actual"] = sum(e["amount"] for e in hits)
        l["left"] = l["amount_cents"] - l["actual"]
        l["pct"] = round(l["actual"] * 100 / l["amount_cents"]) if l["amount_cents"] else (100 if l["actual"] else 0)
        covered |= {(e["kind"], e["id"]) for e in hits}
    unbudgeted = [e for e in spend if (e["kind"], e["id"]) not in covered]
    def group(key):
        out: dict[str, dict] = {}
        for e in spend:
            g = out.setdefault(e[key], {"name": e["place_name"] if key == "place" else e[key], "actual": 0, "budget": 0})
            g["actual"] += e["amount"]
        for l in lines:
            k = l[key]
            if k and k != "all":
                g = out.setdefault(k, {"name": names.get(k, k) if key == "place" else k, "actual": 0, "budget": 0})
                g["budget"] += l["amount_cents"]
        return sorted(out.values(), key=lambda g: -max(g["actual"], g["budget"]))
    for l in lines:
        l["place_name"] = names.get(l["place"], l["place"])
    return {"names": names, "lines": lines, "budget": sum(l["amount_cents"] for l in lines), "spent": sum(e["amount"] for e in spend),
            "covered_spent": sum(e["amount"] for e in spend if (e["kind"], e["id"]) in covered),
            "unbudgeted": unbudgeted, "unbudgeted_total": sum(e["amount"] for e in unbudgeted),
            "by_place": group("place"), "by_department": group("department"), "by_category": group("category")}
