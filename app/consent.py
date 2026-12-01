"""Patient consent forms: starting drafts and filling in the patient's details.

The drafts below are plain starting points only. They are NOT approved clinic or legal wording: an admin edits each form under
Administration → Consent forms, and a dentist approves it before patients can sign it. Editing a form clears its approval.
Blanks the staff fill in when the patient signs: {procedure} and {teeth}. Filled in automatically: {patient}, {age}, {date},
{branch}, {dentist}, {address}.
The orthodontic form uses the clinic's own wording (consent_ortho.py).
"""
from __future__ import annotations

from .consent_clinic import FORMS as CLINIC_FORMS, PREVIOUS as CLINIC_PREVIOUS
from .consent_ortho import BODY as ORTHO_BODY, PREVIOUS as ORTHO_PREVIOUS, TITLE as ORTHO_TITLE

# How my first braces draft began (replaced by the clinic's own wording, Nov 2026).
OLD_ORTHO_START = "I, {patient}, {age}, consent to orthodontic treatment (braces)"
# Titles of my first drafts: a form still carrying one of them is replaced even if its text was edited.
OLD_TITLES = ("Consent for orthodontic treatment (braces)", "Consent for tooth extraction / oral surgery",
              "Consent for root canal, crown, bridge or denture")

# Filled in from the patient's record and the signing screen's dentist.
AUTO = ("patient", "age", "sex", "address", "date", "branch", "dentist")
# Typed by the staff on the signing screen (only the ones a form uses are asked): name → label.
STAFF_FIELDS = {"procedure": "Treatment / procedure", "teeth": "Tooth / teeth", "site": "Surgical site", "material": "Restorative material",
                "anesthesia": "Anesthesia chosen", "other_risks": "Other risks", "fee": "Remake / re-fabrication fee (₱)",
                "lab": "Dental laboratory",
                # refusal form: tick boxes (x_) and details (d_)
                "x_xray": "Refused: Diagnostic radiographs / records", "d_xray": "Details",
                "x_resto": "Refused: Restorative / endodontic treatment", "d_resto": "Tooth/teeth #(s) & details",
                "x_perio": "Refused: Periodontal treatment", "d_perio": "Details",
                "x_surgery": "Refused: Oral surgery / extraction", "d_surgery": "Tooth/teeth #(s) & details",
                "x_prostho": "Refused: Prosthodontic treatment", "d_prostho": "Details",
                "x_ortho": "Refused: Orthodontic / adjunctive appliance", "d_ortho": "Details",
                "x_referral": "Refused: Referral to a dental / medical specialist", "d_referral": "Details",
                "x_r_money": "Reason: Financial / budgetary constraints", "x_r_delay": "Reason: Personal preference / desire to delay",
                "x_r_fear": "Reason: Fear, anxiety or discomfort", "x_r_second": "Reason: Wants a second opinion",
                "x_r_limited": "Reason: Prefers a limited / compromise option", "x_r_other": "Reason: Other", "d_r_other": "Other reason",
                "x_nosign": "Patient refused to sign this form (the dentist and a witness sign instead)"}
PLACEHOLDERS = AUTO + tuple(STAFF_FIELDS)

_COMMON_END = (
    "\n\nI was given the chance to ask questions, and my questions were answered to my satisfaction. I understand that no result "
    "can be guaranteed. I understand that I may refuse or stop this treatment, and that the dentist will explain what may happen "
    "if I do.\n\n"
    "I confirm that I gave the dentist true and complete information about my medical history, medicines and allergies, and that "
    "I will tell the clinic of any change.\n\n"
    "I have read this form, or it was read and explained to me, and I understand it. I give my consent to the treatment described above."
)

DRAFTS = [
    ("general", "Consent for dental examination and treatment",
     "I, {patient}, {age}, consent to dental examination and treatment by {dentist} and the staff of Dental Haven {branch}.\n\n"
     "Treatment to be done: {procedure}\nTooth / teeth: {teeth}\n\n"
     "The dentist explained to me in words I understand:\n"
     "• what the treatment is and why it is recommended;\n"
     "• other options, including not treating;\n"
     "• the usual risks, such as soreness, swelling, sensitivity, bleeding, or a reaction to the anesthesia or medicines;\n"
     "• the expected cost, and that it may change if the treatment plan changes.\n\n"
     "I understand that X-rays, photos and impressions may be taken as part of my treatment and kept in my clinic record."
     + _COMMON_END),
    ("ortho", ORTHO_TITLE, ORTHO_BODY),
] + [(code, title, body) for code, title, body, _old in CLINIC_FORMS]


def staff_fields(body: str) -> list[tuple[str, str]]:
    """The blanks of a form the staff fill in on the signing screen, in the order they appear."""
    found = [(body.index("{" + k + "}"), k) for k in STAFF_FIELDS if "{" + k + "}" in body]
    return [(k, STAFF_FIELDS[k]) for _i, k in sorted(found)]


def fill(body: str, values: dict) -> str:
    """Put the patient's details into the form text. Unknown {words} are left as they are."""
    out = body
    for k in PLACEHOLDERS:
        val = ("☑" if values.get(k) else "☐") if k.startswith("x_") else (values.get(k) or "—")
        out = out.replace("{" + k + "}", val)
    return out


def seed_drafts(conn, now: str) -> None:
    """Add the starting drafts once (not approved, so they can't be used until a dentist approves them). The braces form
    is switched to the clinic's own wording if it is still the untouched first draft."""
    if conn.scalar("SELECT COUNT(*) FROM consent_templates"):
        # The clinic's own forms (Nov 2026), braces included, and their later versions: they replace my first drafts or an
        # earlier clinic version (approved or not; approval is cleared
        # so a dentist approves the clinic's wording), and missing ones are added. A draft that has signed copies (even voided
        # ones) is hidden instead, so those copies stay exactly as signed, and the clinic's form is added next to it.
        top = conn.scalar("SELECT MAX(sort_order) FROM consent_templates") or 0
        for code, title, body, old_start in [("ortho", ORTHO_TITLE, ORTHO_BODY, OLD_ORTHO_START), *CLINIC_FORMS]:
            t = conn.one("SELECT * FROM consent_templates WHERE code = ? AND active = 1", (code,))
            if t is None and conn.scalar("SELECT COUNT(*) FROM consent_templates WHERE code = ?", (code,)):
                continue                      # hidden on purpose by the clinic
            if t is None:
                top += 1
                conn.insert("consent_templates", {"code": code, "title": title, "body": body, "sort_order": top, "active": 1, "created_at": now})
            elif t["body"] != body and ((old_start and (t["body"].startswith(old_start) or t["title"] in OLD_TITLES))
                                        or t["body"] in ({"ortho": ORTHO_PREVIOUS, **CLINIC_PREVIOUS}.get(code) or ())):
                if conn.scalar("SELECT COUNT(*) FROM patient_consents WHERE template_id = ?", (t["id"],)):
                    conn.execute("UPDATE consent_templates SET active = 0, code = ? WHERE id = ?", (f"{code}-old-{t['id']}", t["id"]))
                    conn.insert("consent_templates", {"code": code, "title": title, "body": body, "sort_order": t["sort_order"],
                                                      "active": 1, "created_at": now})
                else:
                    conn.execute("UPDATE consent_templates SET title = ?, body = ?, approved_by = NULL, approved_at = NULL, updated_at = ? "
                                 "WHERE id = ?", (title, body, now, t["id"]))
        return
    for i, (code, title, body) in enumerate(DRAFTS):
        conn.insert("consent_templates", {"code": code, "title": title, "body": body, "sort_order": i, "active": 1, "created_at": now})
