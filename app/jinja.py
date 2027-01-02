"""Template helpers."""
from __future__ import annotations

from datetime import datetime

from markupsafe import Markup, escape

from .auth import csrf_token
from .permissions import POSITIONS, ROLES
from .scheduling import SOURCES, STATUSES
from .util import WEEKDAYS, peso


def _nl2br(value):
    if not value:
        return ""
    return Markup("<br>").join(escape(value).split("\n"))


def _dt(value, fmt="%b %d, %Y %I:%M %p"):
    if not value:
        return "—"
    if isinstance(value, str):
        for f in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
            try:
                value = datetime.strptime(value, f)
                if f == "%Y-%m-%d" and "%I" in fmt:
                    fmt = "%b %d, %Y"
                break
            except ValueError:
                continue
        else:
            return value
    return value.strftime(fmt).replace(" 0", " ")


def _time(value):
    return _dt(value, "%I:%M %p").lstrip("0") if value else "—"


def _eval_who(value):
    from .evaluation_roles import who_label
    return who_label(value)


def _hm12(value):
    """'08:05' -> '8:05 AM' (a time without a date, e.g. a time record's time in)."""
    try:
        return datetime.strptime(str(value)[:5], "%H:%M").strftime("%I:%M %p").lstrip("0")
    except (ValueError, TypeError):
        return value or "—"


def _date(value):
    return _dt(value, "%b %d, %Y") if value else "—"


def _label(value):
    return (value or "").replace("_", " ").capitalize()


def _phones(value):
    """'+63 927 277 7833 / +63 942 381 1106' -> [(display, 'tel:+639272777833'), ...]; ignores placeholders."""
    if not value or value.strip().startswith("["):
        return []
    out = []
    for part in value.split("/"):
        part = part.strip()
        digits = "".join(c for c in part if c.isdigit() or c == "+")
        if len(digits.replace("+", "")) >= 7:
            out.append((part, "tel:" + digits))
    return out


def _contact(value):
    """Show a patient's phone number or email only to users with 'View patient contact number and email address'.
    Others see nothing at all (not "Hidden"), so the record doesn't look like it is keeping something from them."""
    from flask import g
    user = g.get("user")
    if user is not None and not user.can("patients.contact"):
        return ""
    return value or "—"


def _opts(rows, key="id", label="name"):
    return [(r[key], r[label]) for r in rows]


def _paras(text):
    """Text typed in a box → paragraphs (split on blank lines, Windows or Unix line breaks)."""
    import re
    return [p.strip() for p in re.split(r"\r?\n\s*\r?\n", text or "") if p.strip()]


def _late_total(m):
    m = int(m or 0)
    h, mm = divmod(m, 60)
    return f"{h} h {mm} min" if h else f"{mm} min"


def register_jinja(app):
    from . import lab_status
    from .views.about import KINDS as ABOUT_KINDS
    def supplier_list():
        from .db import get_db
        try:
            return [r["name"] for r in get_db().all("SELECT name FROM suppliers WHERE active = 1 ORDER BY sort_order, name")]
        except Exception:
            return []

    app.jinja_env.globals.update(supplier_list=supplier_list, ABOUT_KINDS=ABOUT_KINDS, LAB_LATE=lab_status.LATE, LAB_HELP=lab_status.HELP, lab_badge=lab_status.badge,
        csrf_token=csrf_token, ROLES=ROLES, POSITIONS=POSITIONS, APPT_STATUSES=STATUSES, SOURCES=SOURCES, WEEKDAYS=WEEKDAYS,
    )
    app.jinja_env.filters.update(contact=_contact, phones=_phones, opts=_opts, peso=peso, nl2br=_nl2br, dt=_dt, time=_time, hm12=_hm12, late_total=_late_total, eval_who=_eval_who, date=_date, label=_label, paras=_paras,
                               lab_status=lab_status.label)
