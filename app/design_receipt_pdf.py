"""Payment receipt PDF for an outsourced designer: what was paid, for which designs, how and when.

Sent to the designer after paying a voucher. Patients are shown by first name and last initial only; the proof of
payment picture (GCash or bank screenshot), if uploaded, is added at the end so one file can be sent."""
from __future__ import annotations

import io
from xml.sax.saxutils import escape as E

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .quote_pdf import GOLD, LINE, NAVY, _fonts, _money, _nice

GREEN = colors.HexColor("#15803d")


def render_receipt(v, jobs, lab, pay_label, short_name, proof_path=None) -> bytes:
    reg, bold, sign = _fonts()
    ss = getSampleStyleSheet()
    st = {
        "h": ParagraphStyle("h", parent=ss["Normal"], fontName=bold, fontSize=15, leading=18, textColor=NAVY),
        "n": ParagraphStyle("n", parent=ss["Normal"], fontName=reg, fontSize=9.5, leading=13),
        "s": ParagraphStyle("s", parent=ss["Normal"], fontName=reg, fontSize=8.5, leading=11, textColor=colors.HexColor("#555555")),
        "r": ParagraphStyle("r", parent=ss["Normal"], fontName=reg, fontSize=9.5, leading=13, alignment=TA_RIGHT),
        "title": ParagraphStyle("t", parent=ss["Normal"], fontName=bold, fontSize=17, leading=20, alignment=TA_RIGHT, textColor=NAVY),
        "paid": ParagraphStyle("p", parent=ss["Normal"], fontName=bold, fontSize=13, leading=16, alignment=TA_RIGHT, textColor=GREEN),
        "th": ParagraphStyle("th", parent=ss["Normal"], fontName=bold, fontSize=8.5, leading=11, textColor=colors.white),
        "td": ParagraphStyle("td", parent=ss["Normal"], fontName=reg, fontSize=8.5, leading=11),
        "tdr": ParagraphStyle("tdr", parent=ss["Normal"], fontName=reg, fontSize=8.5, leading=11, alignment=TA_RIGHT),
        "tot": ParagraphStyle("tot", parent=ss["Normal"], fontName=bold, fontSize=10, leading=13, alignment=TA_RIGHT),
    }
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=14 * mm, bottomMargin=14 * mm,
                            title=f"Payment receipt {v['number']}")
    W = doc.width
    head_left = [Paragraph(E(lab["name"]), st["h"])]
    if lab.get("address"):
        head_left.append(Paragraph(E(lab["address"]), st["s"]))
    if lab.get("phone"):
        head_left.append(Paragraph(E(lab["phone"]), st["s"]))
    head_right = [Paragraph("PAYMENT RECEIPT", st["title"]), Paragraph("✓ PAID" if sign == "₱" else "PAID", st["paid"]),
                  Paragraph(f"No. <b>{E(v['number'])}</b><br/>Date paid: {E(_nice(v['issued_on']))}", st["r"])]
    story = [Table([[head_left, head_right]], colWidths=[W * 0.58, W * 0.42],
                   style=TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)])),
             Spacer(1, 4 * mm),
             Table([[""]], colWidths=[W], rowHeights=[1.2], style=TableStyle([("BACKGROUND", (0, 0), (-1, -1), GOLD)])),
             Spacer(1, 4 * mm)]
    ref = f" (ref. {E(v['reference'])})" if v["reference"] else ""
    period = f", delivered {E(_nice(v['period_from']))} – {E(_nice(v['period_to']))}" if v["period_from"] else ""
    story.append(Paragraph(f"Paid to <b>{E(v['vendor'])}</b> the amount of <b>{_money(v['total_cents'], sign)}</b> by {E(pay_label)}{ref}, "
                           f"for the design of {v['units']} unit{'s' if v['units'] != 1 else ''}{period}.", st["n"]))
    story.append(Spacer(1, 4 * mm))
    rows = [[Paragraph(x, st["th"]) for x in ("#", "Patient", "Clinic · dentist", "Case", "Units", "Per unit", "Rush", "Amount")]]
    for i, j in enumerate(jobs, 1):
        case = E(j["case_type"]) + (f" #{E(j['teeth'])}" if j["teeth"] else "") + (f"<br/><font size=7.5>{E(j['service'])}</font>" if j["service"] else "")
        who = E(j["clinic_name"] or "—") + (f"<br/><font size=7.5>{E(j['dentist_name'])}</font>" if j["dentist_name"] else "")
        rows.append([Paragraph(str(i), st["td"]), Paragraph(E(short_name(j["patient_name"])), st["td"]), Paragraph(who, st["td"]),
                     Paragraph(case + f"<br/><font size=7.5>Delivered {E(_nice(j['delivered_on']))}</font>", st["td"]),
                     Paragraph(str(j["units"]), st["tdr"]), Paragraph(_money(j["rate_cents"], sign), st["tdr"]),
                     Paragraph(_money(j["rush_cents"], sign) if j["rush"] else "—", st["tdr"]), Paragraph(_money(j["amount_cents"], sign), st["tdr"])])
    rows.append(["", "", "", Paragraph("<b>Total</b>", st["td"]), Paragraph(f"<b>{v['units']}</b>", st["tdr"]), "", "",
                 Paragraph(_money(v["total_cents"], sign), st["tot"])])
    cw = [7 * mm, 26 * mm, 34 * mm, None, 15 * mm, 21 * mm, 22 * mm, 28 * mm]
    fixed = sum(c for c in cw if c)
    cw[3] = W - fixed
    t = Table(rows, colWidths=cw, repeatRows=1)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), NAVY), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                           ("LINEBELOW", (0, 1), (-1, -2), 0.4, LINE), ("LINEABOVE", (0, -1), (-1, -1), 1, NAVY),
                           ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
    story.append(t)
    if v["notes"]:
        story += [Spacer(1, 3 * mm), Paragraph(f"Notes: {E(v['notes'])}", st["n"])]
    story += [Spacer(1, 6 * mm),
              Paragraph(f"Paid by {E(lab['name'])}{(' · prepared by ' + E(v['by_name'])) if v['by_name'] else ''}.", st["n"]),
              Paragraph("Please keep this receipt for your records. This is a payment receipt, not a BIR official receipt.", st["s"])]
    if proof_path:
        try:
            from PIL import Image as PILImage
            with PILImage.open(proof_path) as im:
                w, h = im.size
            maxw, maxh = W * 0.6, 120 * mm
            scale = min(maxw / w, maxh / h)
            story += [Spacer(1, 6 * mm), KeepTogether([Paragraph("<b>Proof of payment</b>", st["n"]), Spacer(1, 2 * mm),
                                                       Image(str(proof_path), width=w * scale, height=h * scale, hAlign="LEFT")])]
        except Exception:      # a PDF proof or an unreadable picture: the receipt still goes out without it
            pass
    doc.build(story)
    return buf.getvalue()
