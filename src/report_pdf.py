"""The "Seal of Trust" verification report (PDF, reportlab).

A formal index of every authority in a vetted brief: score, Table of Authorities with IndianKanoon links,
verdict-by-verdict comparison blocks, and an attestation that says exactly what was and was not checked.
"""
import io
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas
from reportlab.platypus import (BaseDocTemplate, Flowable, Frame, HRFlowable, Image, KeepTogether, PageTemplate, Paragraph,
                                Spacer, Table, TableStyle)

LOGO = Path(__file__).resolve().parent.parent / "assets" / "logo.png"
INK, MUTED, RULE = colors.HexColor("#0F0E0D"), colors.HexColor("#5C554E"), colors.HexColor("#D6D3D1")
VERDICT = {  # label, text colour, fill colour
    "VERIFIED_GOOD_LAW": ("Verified Good Law", colors.HexColor("#15803D"), colors.HexColor("#DCFCE7")),
    "MISQUOTED_JUDGMENT": ("Misquoted Judgment", colors.HexColor("#B45309"), colors.HexColor("#FEF3C7")),
    "FABRICATED_PRECEDENT": ("Fabricated Precedent", colors.HexColor("#B91C1C"), colors.HexColor("#FEE2E2")),
    "EXISTENCE_CONFIRMED": ("Exists on IndianKanoon", colors.HexColor("#15803D"), colors.HexColor("#DCFCE7")),
    "AUTHENTIC_RECORD": ("Authentic Record", colors.HexColor("#15803D"), colors.HexColor("#DCFCE7")),
    "UNVERIFIED_REFERENCE": ("Unverified Reference", colors.HexColor("#B45309"), colors.HexColor("#FEF3C7")),
}  # three colour classes only: green, amber, red
SEVERITY = {"FABRICATED_PRECEDENT": 0, "MISQUOTED_JUDGMENT": 1, "UNVERIFIED_REFERENCE": 1, "VERIFIED_GOOD_LAW": 2,
            "AUTHENTIC_RECORD": 2, "EXISTENCE_CONFIRMED": 2}
JUDICIAL_MENTION = "Judicial Mention / Semi-Verified Record"


def _corroboration(v: Dict[str, Any]) -> Dict[str, Any]:
    return ((v.get("evidence") or {}).get("corroboration") or {}) if v.get("verdict") == "UNVERIFIED_REFERENCE" else {}


def _label(v: Dict[str, Any]) -> str:
    return JUDICIAL_MENTION if _corroboration(v) else VERDICT[v["verdict"]][0]


def location_text(v: Dict[str, Any]) -> str:
    """'Mentioned in: Page 1, Para 2, Line 4 | Page 3, Para 7, Line 2' (older runs stored '[Brief: ...]' strings)."""
    raw = v.get("brief_locations") or ([v["brief_location"]] if v.get("brief_location") else [])
    parts: List[str] = []
    for r in raw:
        r = re.sub(r"^\[Brief:\s*|\]$|^Mentioned in:\s*", "", str(r)).strip()
        if r and r not in parts:
            parts.append(r)
    return "Mentioned in: " + " | ".join(parts) if parts else ""


ATTESTATION = (
    "CiteSafe checked each authority listed here against the text of the judgment retrieved from IndianKanoon "
    "(indiankanoon.org) at the time stated above. A citation found on no source (IndianKanoon, court portals or legal "
    "digests) is reported as a Fabricated Precedent; one found only on a court portal or trusted reporter is an Authentic "
    "Record (its text was not available for a line-by-line check); where a judgment was found, an AI model compared the proposition stated in the brief "
    "with the retrieved judgment text to decide between Verified Good Law and Misquoted Judgment. Later judicial "
    "history (for example, whether a judgment was overruled or reversed) was not assessed. This report is a "
    "verification aid for the advocate on record. It is not legal advice, and it is not certified by any court or "
    "by IndianKanoon. Please read each judgment before citing it.")


def _t(value: Any) -> str:
    """XML-escaped text restricted to what the built-in PDF fonts can draw (Latin-1 / Windows-1252)."""
    s = "" if value is None else str(value).replace("\u20b9", "Rs.")
    return escape(s.encode("cp1252", "replace").decode("cp1252"))


def _style(name: str, **kw) -> ParagraphStyle:
    base = dict(fontName="Helvetica", fontSize=9, leading=12, textColor=INK)
    base.update(kw)
    return ParagraphStyle(name, **base)


S = {
    "h1": _style("h1", fontName="Times-Bold", fontSize=20, leading=24),
    "h2": _style("h2", fontName="Times-Bold", fontSize=14, leading=18, spaceBefore=10, spaceAfter=4),
    "h3": _style("h3", fontName="Times-Bold", fontSize=11, leading=14),
    "body": _style("body"),
    "small": _style("small", fontSize=8, leading=10, textColor=MUTED),
    "cell": _style("cell", fontSize=8.5, leading=11),
    "airy": _style("airy", fontSize=8.5, leading=13.5),
    "loc": _style("loc", fontName="Courier", fontSize=7.5, leading=10, textColor=MUTED),
    "cellb": _style("cellb", fontName="Helvetica-Bold", fontSize=8.5, leading=11),
    "label": _style("label", fontName="Helvetica-Bold", fontSize=7, leading=9, textColor=MUTED),
    "center": _style("center", alignment=TA_CENTER),
}


def _parse_time(value: Optional[str]) -> datetime:
    try:
        return datetime.strptime(value or "", "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return datetime.now(timezone.utc)


def _draw_seal(c: canvas.Canvas, cx: float, cy: float, r: float) -> None:
    """A vector seal: double ring, check mark, 'CITESAFE' / 'SEAL OF TRUST'."""
    c.saveState()
    c.setStrokeColor(INK)
    c.setFillColor(INK)
    c.setLineWidth(1.6)
    c.circle(cx, cy, r, stroke=1, fill=0)
    c.setLineWidth(0.6)
    c.circle(cx, cy, r * 0.86, stroke=1, fill=0)
    c.setLineWidth(2)
    c.line(cx - r * 0.3, cy - r * 0.02, cx - r * 0.08, cy - r * 0.26)
    c.line(cx - r * 0.08, cy - r * 0.26, cx + r * 0.34, cy + r * 0.24)
    c.setFont("Helvetica-Bold", r * 0.2)
    c.drawCentredString(cx, cy + r * 0.52, "CITESAFE")
    c.setFont("Helvetica-Bold", r * 0.15)
    c.drawCentredString(cx, cy - r * 0.62, "SEAL OF TRUST")
    c.restoreState()


class _Seal(Flowable):
    """The vector seal as a flowable (used beside the attestation)."""

    def __init__(self, size: float):
        super().__init__()
        self.size = size

    def wrap(self, *_):
        return self.size, self.size

    def draw(self):
        _draw_seal(self.canv, self.size / 2, self.size / 2, self.size / 2 - 1)


class _NumberedCanvas(canvas.Canvas):
    """Draws the footer with 'Page x of y' once the page count is known."""

    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        self._saved: List[dict] = []

    def showPage(self):
        self._saved.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self._saved)
        for state in self._saved:
            self.__dict__.update(state)
            self._footer(total)
            super().showPage()
        super().save()

    def _footer(self, total: int) -> None:
        w, _ = A4
        self.saveState()
        self.setStrokeColor(RULE)
        self.line(18 * mm, 17 * mm, w - 18 * mm, 17 * mm)
        _draw_seal(self, 24 * mm, 11.5 * mm, 4.6 * mm)
        self.setFillColor(MUTED)
        self.setFont("Helvetica", 7)
        self.drawString(32 * mm, 12.5 * mm, "CiteSafe Verification Seal  |  Ground truth: IndianKanoon (indiankanoon.org)")
        self.drawString(32 * mm, 8.5 * mm, "AI-assisted verification aid. Not legal advice. Later judicial history is not assessed.")
        self.drawRightString(w - 18 * mm, 10.5 * mm, f"Page {self._pageNumber} of {total}")
        self.restoreState()


ATTESTATION_EXISTENCE = (
    "CiteSafe checked whether each authority listed here exists as a judgment on IndianKanoon (indiankanoon.org) at "
    "the time stated above. It did NOT evaluate whether any proposition attributed to an authority is correctly "
    "stated, because this document was checked without the brief that applies the authorities. Authorities marked "
    "'Could not confirm' were not found, which is not proof that they do not exist: check them against another "
    "source. Later judicial history was not assessed. This report is a verification aid, not legal advice, and it "
    "is not certified by any court or by IndianKanoon.")


def _score_colour(score: int):
    return colors.HexColor("#15803D") if score >= 80 else colors.HexColor("#B45309") if score >= 50 else colors.HexColor("#B91C1C")


def _header(run: Dict[str, Any], when: datetime) -> List[Any]:
    existence = run.get("mode") == "existence_only"
    score = int(run.get("score") if run.get("score") is not None else ((run.get("summary") or {}).get("score") or 0))
    ist = when.astimezone(timezone(timedelta(hours=5, minutes=30)))
    vs = [v["verdict"] for v in run.get("verdicts", [])]   # counted from the verdicts themselves: always consistent with the cards
    n = vs.count
    counts = {"good": n("VERIFIED_GOOD_LAW") + n("AUTHENTIC_RECORD"), "authentic": n("AUTHENTIC_RECORD"),
              "unverified": n("UNVERIFIED_REFERENCE"), "misquoted": n("MISQUOTED_JUDGMENT"), "fabricated": n("FABRICATED_PRECEDENT")}
    total = len(run.get("verdicts", [])) + len(run.get("unresolved", []))

    left: List[Any] = []
    if LOGO.exists():
        left.append(Image(str(LOGO), width=46 * mm, height=46 * mm * 306 / 1424))
    else:
        left.append(Paragraph("<b>CiteSafe</b>", S["h1"]))
    left += [Spacer(1, 4), Paragraph("Citation Existence Report" if existence else "Citation Verification Report", S["h1"]),
             Paragraph(f"Verified {when:%d %B %Y, %H:%M} UTC ({ist:%H:%M} IST)", S["small"])]
    confirmed = len(run.get("verdicts", []))
    if existence:
        colour = _score_colour(100 if confirmed == total and total else 60 if confirmed else 0)
        badge = Table([[Paragraph(f'<font size="22" color="{colour.hexval()}"><b>{confirmed}</b></font>'
                                  f'<font size="11" color="#5C554E"> of {total}</font>',
                                  _style("score", fontSize=22, leading=28, alignment=TA_CENTER))],
                       [Paragraph("Authorities confirmed", _style("b", fontSize=7, alignment=TA_CENTER, textColor=MUTED))]],
                      colWidths=[40 * mm])
        badge.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 1, colour), ("TOPPADDING", (0, 0), (-1, -1), 4),
                                   ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
        top = Table([[left, badge]], colWidths=[None, 44 * mm])
        top.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
        unresolved_n = len(run.get("unresolved", []))
        meta = Paragraph(f"<b>Authorities listed:</b> {total} &nbsp;|&nbsp; <b>Exist on IndianKanoon:</b> {confirmed}"
                         f" &nbsp;|&nbsp; <b>Could not confirm:</b> {unresolved_n} &nbsp;|&nbsp; "
                         "<i>propositions were not evaluated (no brief supplied)</i>", S["body"])
        return [top, Spacer(1, 8), meta, Spacer(1, 6)]
    badge = Table([[Paragraph(f'<font size="26" color="{_score_colour(score).hexval()}"><b>{score}</b></font>'
                              f'<font size="11" color="#5C554E">/100</font>', _style("score", fontSize=26, leading=32, alignment=TA_CENTER))],
                   [Paragraph("Citation Integrity Score", _style("b", fontSize=7, alignment=TA_CENTER, textColor=MUTED))]],
                  colWidths=[40 * mm])
    badge.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 1, _score_colour(score)), ("TOPPADDING", (0, 0), (-1, -1), 4),
                               ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
    top = Table([[left, badge]], colWidths=[None, 44 * mm])
    top.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))

    def chip(key, label, n):
        _, fg, bg = VERDICT[key]
        return Paragraph(f'<font color="{fg.hexval()}"><b>{n}</b> {label}</font>', _style("chip", fontSize=9, alignment=TA_CENTER))
    authentic = counts.get("authentic", 0)
    unverified = counts.get("unverified", 0)
    cells = [("VERIFIED_GOOD_LAW", "Verified Good Law", counts.get("good", 0) - authentic),
             ("AUTHENTIC_RECORD", "Authentic Record", authentic),
             ("MISQUOTED_JUDGMENT", "Misquoted", counts.get("misquoted", 0)),
             ("UNVERIFIED_REFERENCE", "Unverified Ref.", unverified),
             ("FABRICATED_PRECEDENT", "Fabricated", counts.get("fabricated", 0))]
    chips = Table([[chip(k, label, n) for k, label, n in cells]], colWidths=[34.8 * mm] * 5)
    chips.setStyle(TableStyle([("BACKGROUND", (i_, 0), (i_, 0), VERDICT[k][2]) for i_, (k, _, _) in enumerate(cells)]
                              + [("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                                 ("LINEAFTER", (0, 0), (3, 0), 2, colors.white)]))
    unresolved = len(run.get("unresolved", []))
    meta = Paragraph(f"<b>Total citations checked:</b> {len(run.get('verdicts', []))} of {total}"
                     + (f" &nbsp;|&nbsp; <b>Not checked:</b> {unresolved} (lookup failed; no verdict given)" if unresolved else ""),
                     S["body"])
    return [top, Spacer(1, 8), chips, Spacer(1, 6), meta, Spacer(1, 4)]


def _toa(verdicts: List[Dict[str, Any]], formal_order: bool = False) -> Table:
    head = [Paragraph(h, S["label"]) for h in ("NO.", "CITATION", "CASE NAME", "VERDICT", "SOURCE")]
    rows = [head]
    style = [("LINEBELOW", (0, 0), (-1, 0), 0.8, INK), ("VALIGN", (0, 0), (-1, -1), "TOP"),
             ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
             ("LINEBELOW", (0, 1), (-1, -1), 0.3, RULE)]
    for i, v in enumerate(verdicts, 1):
        _, fg, bg = VERDICT[v["verdict"]]
        label = _label(v)
        serial = v.get("serial_no") if formal_order else None
        name = _t(v.get("title") or v.get("case_name") or v.get("citation"))
        court = f'<br/><font color="#5C554E" size="7">{_t(v["court"])}</font>' if v.get("court") else ""
        official = v["verdict"] == "AUTHENTIC_RECORD"
        link = (f'<link href="{escape(v["url"], {chr(34): "&quot;"})}" color="#0F0E0D"><u>'
                f'{"View official record" if official else "View citing order" if _corroboration(v) else "View source" if v["verdict"] == "UNVERIFIED_REFERENCE" else "View on IndianKanoon"}</u></link>'
                if v.get("url") else "No record found")
        rows.append([Paragraph(str(serial or i), S["cell"]), Paragraph(_t(v.get("citation")), S["cellb"]),
                     Paragraph(name + court, S["cell"]),
                     Paragraph(f'<font color="{fg.hexval()}"><b>{label}</b></font>', S["cell"]),
                     Paragraph(link, S["cell"])])
        style.append(("BACKGROUND", (3, i), (3, i), bg))
    t = Table(rows, colWidths=[10 * mm, 33 * mm, 62 * mm, 31 * mm, 38 * mm], repeatRows=1)
    t.setStyle(TableStyle(style))
    return t


ACCENT = {  # thin left rule per status: emerald verified, amber misquoted / unverified, rose fabricated
    "VERIFIED_GOOD_LAW": colors.HexColor("#10B981"), "AUTHENTIC_RECORD": colors.HexColor("#10B981"),
    "EXISTENCE_CONFIRMED": colors.HexColor("#10B981"), "MISQUOTED_JUDGMENT": colors.HexColor("#F59E0B"),
    "UNVERIFIED_REFERENCE": colors.HexColor("#F59E0B"), "FABRICATED_PRECEDENT": colors.HexColor("#E11D48"),
}
ACCURACY = {  # label, text, fill (paraphrased is a neutral slate: a secondary badge, not a status colour)
    "verbatim": ("Verbatim", colors.HexColor("#15803D"), colors.HexColor("#DCFCE7")),
    "paraphrased": ("Paraphrased", colors.HexColor("#334155"), colors.HexColor("#E2E8F0")),
    "distorted": ("Distorted", colors.HexColor("#B45309"), colors.HexColor("#FEF3C7")),
    "reference_only": ("Reference Only", colors.HexColor("#334155"), colors.HexColor("#E2E8F0")),
}


def _pill(text: str, fg, bg, width_mm: float = 50) -> Table:
    t = Table([[Paragraph(f'<font color="{fg.hexval()}" size="7"><b>{text}</b></font>',
                          _style("pill", fontSize=7, leading=9, alignment=TA_CENTER))]], colWidths=[width_mm * mm])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), bg), ("TOPPADDING", (0, 0), (-1, -1), 2.5),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5), ("LEFTPADDING", (0, 0), (-1, -1), 2),
                           ("RIGHTPADDING", (0, 0), (-1, -1), 2)]))
    return t


def _detail(i: int, v: Dict[str, Any], embedded: Optional[List[Dict[str, Any]]] = None) -> KeepTogether:
    _, fg, bg = VERDICT[v["verdict"]]
    label = _label(v)
    accent = ACCENT.get(v["verdict"], RULE)
    num = v.get("serial_no") or i
    # header: title + citation on the left; status pill with the Quotation Accuracy pill directly under it, top right
    pills: List[List[Any]] = [[_pill(label, fg, bg, 56)]]
    accuracy = ACCURACY.get(((v.get("evidence") or {}).get("quotation_accuracy") or ""))
    if accuracy:
        pills.append([_pill(f"Quotation Accuracy: {accuracy[0]}", accuracy[1], accuracy[2], 56)])
    right = Table(pills, colWidths=[56 * mm])
    right.setStyle(TableStyle([("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                               ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    head = Table([[[Paragraph(f'{num}. {_t(v.get("title") or v.get("case_name") or v.get("citation"))}', S["h3"]),
                    Paragraph(_t(v.get("citation")), S["small"])], right]], colWidths=[118 * mm, 56 * mm])
    head.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBEFORE", (0, 0), (0, -1), 2.2, accent),
                              ("LEFTPADDING", (0, 0), (0, -1), 7), ("RIGHTPADDING", (1, 0), (1, -1), 0),
                              ("TOPPADDING", (0, 0), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -1), 1)]))
    body: List[Any] = [head, Spacer(1, 6)]
    if location_text(v) and v["verdict"] != "FABRICATED_PRECEDENT":
        body.append(Paragraph(_t(location_text(v)), S["loc"]))   # where in the document, directly above the claim
        body.append(Spacer(1, 4))
    if v["verdict"] == "MISQUOTED_JUDGMENT":
        t = Table([[Paragraph("CLAIMED IN BRIEF", S["label"]), Paragraph("ACTUAL RATIO DECIDENDI", S["label"])],
                   [Paragraph(f'&ldquo;{_t(v.get("claim"))}&rdquo;', S["airy"]),
                    Paragraph(_t(v.get("actual_holding") or v.get("reason")), S["airy"])]],
                  colWidths=[87 * mm, 87 * mm])
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (0, -1), bg), ("BOX", (0, 0), (-1, -1), 0.5, RULE),
                               ("LINEAFTER", (0, 0), (0, -1), 0.5, RULE), ("LINEBEFORE", (0, 0), (0, -1), 2.2, accent),
                               ("LINEBELOW", (0, 0), (-1, 0), 0.3, RULE),
                               ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 9),
                               ("RIGHTPADDING", (0, 0), (-1, -1), 9),
                               ("TOPPADDING", (0, 0), (-1, -1), 7), ("BOTTOMPADDING", (0, 0), (-1, -1), 8)]))
        body.append(t)
    elif v["verdict"] == "FABRICATED_PRECEDENT":
        t = Table([[Paragraph("<b>No record of this citation was found</b> on IndianKanoon, court portals or legal digests. "
                              "Do not cite it until you have the judgment in hand.", S["cell"])]],
                  colWidths=[174 * mm])
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), bg), ("LINEBEFORE", (0, 0), (0, -1), 2.2, accent),
                               ("LEFTPADDING", (0, 0), (-1, -1), 7), ("TOPPADDING", (0, 0), (-1, -1), 5),
                               ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
        body.append(t)
    elif v["verdict"] == "EXISTENCE_CONFIRMED":
        body.append(Paragraph(f'<b>Finding:</b> {_t(v.get("reason"))}', S["cell"]))
    else:
        body.append(Paragraph(f'<b>Claimed in brief:</b> {_t(v.get("claim"))}', S["cell"]))
        body.append(Paragraph(f'<b>Finding:</b> {_t(v.get("reason"))}', S["cell"]))
    cor = _corroboration(v)
    if cor:
        where = ", ".join([x for x in (cor.get("court"), f"Para {cor['para']}" if cor.get("para") else "",
                                      f"Line {cor['line']}" if cor.get("line") else "") if x])
        quote = f': &ldquo;{_t(cor["quote"])}&rdquo;' if cor.get("quote") else ""
        link = (f' <link href="{escape(cor["url"], {chr(34): "&quot;"})}" color="#0F0E0D"><u>View citing order</u></link>'
                if cor.get("url") else "")
        body.append(Paragraph(f'<b>Corroborated in:</b> {_t(where)}{quote}{link}', S["cell"]))
    if v.get("match_note"):
        body.append(Paragraph(f'<font color="#B45309"><i>{_t(v["match_note"])}</i></font>', S["cell"]))
    if embedded:
        body.append(Spacer(1, 3))
        body.append(Paragraph(f"<b>Authorities cited within this judgment ({len(embedded)})</b> "
                              "&mdash; recorded, not independently verified", S["small"]))
        for e in embedded:
            body.append(Paragraph(f"&bull; {_t(e.get('cited_as'))} &mdash; {_t(e.get('citation'))} "
                                  f"(p. {_t(e.get('page_number'))}; {_t(e.get('role'))})", S["small"]))
    body.append(Spacer(1, 6))
    body.append(HRFlowable(width="100%", thickness=0.3, color=RULE, spaceAfter=7))
    return KeepTogether(body)


def build_pdf(run: Dict[str, Any]) -> bytes:
    """Render a run (as returned by userdb.get_run) to PDF bytes."""
    when = _parse_time(run.get("completed_at") or run.get("created_at"))
    verdicts = sorted(run.get("verdicts", []), key=lambda v: (SEVERITY[v["verdict"]], v.get("id", "")))
    formal = bool(verdicts) and all(v.get("serial_no") for v in verdicts)
    by_serial = {a["serial_no"]: a["secondary_citations_embedded"]
                 for a in ((run.get("authorities") or {}).get("authorities") or [])}
    toa_order = sorted(verdicts, key=lambda v: v["serial_no"]) if formal else verdicts
    buf = io.BytesIO()
    w, h = A4
    doc = BaseDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm,
                          bottomMargin=24 * mm, title="CiteSafe Citation Verification Report", author="CiteSafe")
    doc.addPageTemplates([PageTemplate(id="p", frames=[Frame(18 * mm, 24 * mm, w - 36 * mm, h - 40 * mm, id="f",
                                                           leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)],
                                       )])
    story: List[Any] = _header(run, when)
    story += [Paragraph("Table of Authorities", S["h2"])]
    story.append(_toa(toa_order, formal) if verdicts else Paragraph("No citations received a verdict.", S["body"]))
    if run.get("unresolved"):
        story += [Spacer(1, 6), Paragraph("Could not confirm / not checked" if run.get("mode") == "existence_only"
                                          else "Not checked (no verdict given)", S["h3"])]
        for u in run["unresolved"]:
            story.append(Paragraph(f"&bull; {_t(u.get('name'))} &mdash; {_t(u.get('reason'))}", S["cell"]))
    story += [Paragraph("Verification Details", S["h2"])]
    story += [_detail(i, v, by_serial.get(v.get("serial_no"))) for i, v in enumerate(verdicts, 1)]
    att = Table([[[Paragraph(_t(ATTESTATION_EXISTENCE if run.get("mode") == "existence_only" else ATTESTATION), S["body"]),
                   Spacer(1, 4),
                   Paragraph(f"Report generated {when:%d %B %Y, %H:%M} UTC. Run reference: {_t(run.get('run_id'))}",
                             S["small"])], _Seal(30 * mm)]], colWidths=[140 * mm, 34 * mm])
    att.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    story += [Spacer(1, 4), KeepTogether([Paragraph("Attestation", S["h2"]), att])]
    doc.build(story, canvasmaker=_NumberedCanvas)
    return buf.getvalue()
