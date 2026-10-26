"""The "Seal of Trust" verification report (PDF, reportlab).

A formal index of every authority in a vetted brief: score, Table of Authorities with IndianKanoon links,
verdict-by-verdict comparison blocks, and an audit note that says exactly what was and was not checked.
"""
import io
from urllib.parse import urlparse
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

from src.diff_engine import anchor_label
from src.verifier import RATIO_UNCONFIRMED_NOTE

LOGO = Path(__file__).resolve().parent.parent / "assets" / "logo.png"
INK, MUTED, RULE = colors.HexColor("#0F0E0D"), colors.HexColor("#5C554E"), colors.HexColor("#D6D3D1")
VERDICT = {  # label, text colour, fill colour
    "VERIFIED_GOOD_LAW": ("Verified Good Law", colors.HexColor("#15803D"), colors.HexColor("#DCFCE7")),
    "MISQUOTED_JUDGMENT": ("Misquoted Judgment", colors.HexColor("#BE123C"), colors.HexColor("#FFE4E6")),   # a contrary ruling is rose
    "FABRICATED_PRECEDENT": ("Fabricated Precedent", colors.HexColor("#B91C1C"), colors.HexColor("#FEE2E2")),
    "EXISTENCE_CONFIRMED": ("Exists on IndianKanoon", colors.HexColor("#15803D"), colors.HexColor("#DCFCE7")),
    "UNVERIFIED_REFERENCE": ("Semi-Verified Record", colors.HexColor("#075985"), colors.HexColor("#E0F2FE")),
    "RATIO_UNCONFIRMED": ("Ratio Unconfirmed", colors.HexColor("#D97706"), colors.HexColor("#FFFBEB")),
}  # green, slate/sky (semi-verified), amber, red
SEVERITY = {"FABRICATED_PRECEDENT": 0, "MISQUOTED_JUDGMENT": 1, "RATIO_UNCONFIRMED": 1, "UNVERIFIED_REFERENCE": 1, "VERIFIED_GOOD_LAW": 2,
            "EXISTENCE_CONFIRMED": 2}
def _corroboration(v: Dict[str, Any]) -> Dict[str, Any]:
    return ((v.get("evidence") or {}).get("corroboration") or {}) if v.get("verdict") == "UNVERIFIED_REFERENCE" else {}


def _label(v: Dict[str, Any]) -> str:
    return VERDICT[v["verdict"]][0]


def _typo_corrected(v: Dict[str, Any]) -> bool:
    """Counsel accepted a court-record correction of this authority's citation or party names (the stored correction audit)."""
    return (v.get("discrepancy") or {}).get("kind") == "corrected" or bool(v.get("original_citation"))


def location_text(v: Dict[str, Any]) -> str:
    """'Mentioned in brief: Page 1, Para 2, Line 4 | Page 3, Para 7, Line 2' (older runs stored '[Brief: ...]' strings)."""
    raw = v.get("brief_locations") or ([v["brief_location"]] if v.get("brief_location") else [])
    parts: List[str] = []
    for r in raw:
        r = re.sub(r"^\s*(?:\[Brief:\s*|Mentioned\s+in\w*(?:\s+brief)?\s*:?\s*)|\]\s*$", "", str(r)).strip(" |")
        if r and r not in parts:
            parts.append(r)
    return "Mentioned in brief: " + " | ".join(parts) if parts else ""


SEMI_CAUTION = ("Found across multiple legal databases and judicial orders. As the full standalone judgment transcript could not be "
                "directly retrieved from public court records, verify the exact ratio before final submission.")

AUDIT_NOTE = (
    "CiteSafe checked each authority listed here against the text of the judgment retrieved from IndianKanoon "
    "(indiankanoon.org) at the time stated above. A citation found on no source (IndianKanoon, court portals or legal "
    "digests) is reported as a Fabricated Precedent; one whose existence is supported only by another court's order, an "
    "official portal or the web is a Semi-Verified Record (the judgment text itself was not available for a line-by-line check); where a judgment was found, an AI model compared the proposition stated in the brief "
    "with the retrieved judgment text to decide between Verified Good Law and Misquoted Judgment. Later treatment "
    "(overruled, doubted, superseded, reversed) was checked in a sample of later judgments citing each authority, as stated on each card; "
    "a clean result means no adverse treatment was found in the judgments checked, not that none exists. This report is a "
    "verification aid for the advocate on record. It is not legal advice, and it is not certified by any court or "
    "by IndianKanoon. Please read each judgment before citing it.")


_PLAIN = str.maketrans({"\u202f": " ", "\u00a0": " ", "\u2009": " ", "\u200a": " ", "\u2007": " ", "\u2011": "-", "\u2010": "-"})


def _t(value: Any) -> str:
    """XML-escaped text restricted to what the built-in PDF fonts can draw (Latin-1 / Windows-1252)."""
    s = "" if value is None else str(value).replace("\u20b9", "Rs.")
    s = s.translate(_PLAIN)   # narrow / non-breaking spaces and hyphens print as '?' in the built-in fonts ('Part?I')
    return escape(s.encode("cp1252", "replace").decode("cp1252"))


def _style(name: str, **kw) -> ParagraphStyle:
    base = dict(fontName="Helvetica", fontSize=9, leading=12, textColor=INK)
    base.update(kw)
    return ParagraphStyle(name, **base)


S = {
    "h1": _style("h1", fontName="Times-Bold", fontSize=20, leading=24),
    "h2": _style("h2", fontName="Times-Bold", fontSize=14, leading=18, spaceBefore=10, spaceAfter=4),
    "h3big": _style("h3big", fontName="Times-Bold", fontSize=14, leading=17, spaceAfter=3),
    "h3": _style("h3", fontName="Times-Bold", fontSize=11, leading=14, spaceAfter=6),
    "body": _style("body"),
    "small": _style("small", fontSize=8, leading=10, textColor=MUTED),
    "cell": _style("cell", fontSize=8.5, leading=11),
    "narr": _style("narr", fontSize=8.5, leading=13.2, spaceAfter=10),          # 1.55 line height, 10pt between blocks
    "indent_cell": _style("indent_cell", fontSize=8.5, leading=11, leftIndent=14),
    "indent_narr": _style("indent_narr", fontSize=8.5, leading=13.2, spaceAfter=4, leftIndent=14),
    "indent_small": _style("indent_small", fontSize=8, leading=10, textColor=MUTED, leftIndent=14),
    "toa": _style("toa", fontSize=8.5, leading=12.3),                           # 1.45 line height
    "toab": _style("toab", fontName="Helvetica-Bold", fontSize=8.5, leading=12.3),
    "legend": _style("legend", fontSize=8.5, leading=12.3),
    "legendb": _style("legendb", fontName="Helvetica-Bold", fontSize=8.5, leading=12.3),
    "airy": _style("airy", fontSize=8.5, leading=12.75),                        # 1.5 line height in comparison cells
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
    """The vector seal as a flowable (used beside the audit note)."""

    def __init__(self, size: float):
        super().__init__()
        self.size = size

    def wrap(self, *_):
        return self.size, self.size

    def draw(self):
        _draw_seal(self.canv, self.size / 2, self.size / 2, self.size / 2 - 1)


DISCLAIMER = ("This automated verification audit is generated by CiteSafe for legal research assistance by cross-referencing citations "
              "against public judicial records and recognized legal repositories. It does not constitute formal legal attestation or "
              "opinion. Counsel should confirm the binding ratio in the primary report prior to court filing.")


def _wrap(text: str, font: str, size: float, width: float) -> List[str]:
    from reportlab.pdfbase.pdfmetrics import stringWidth
    lines, cur = [], ""
    for word in text.split():
        trial = f"{cur} {word}".strip()
        if stringWidth(trial, font, size) <= width:
            cur = trial
        else:
            lines.append(cur)
            cur = word
    return lines + ([cur] if cur else [])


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
        self.line(18 * mm, 21 * mm, w - 18 * mm, 21 * mm)
        _draw_seal(self, 24 * mm, 11.5 * mm, 4.6 * mm)
        self.setFillColor(MUTED)
        self.setFont("Helvetica-Bold", 6.5)
        self.drawString(32 * mm, 17.2 * mm, "CiteSafe Verification Seal  |  Ground truth: IndianKanoon (indiankanoon.org)  |  Later treatment: sampled, see each card")
        self.setFont("Helvetica", 6.2)
        y = 14.0 * mm
        for line in _wrap(DISCLAIMER, "Helvetica", 6.2, w - 32 * mm - 18 * mm - 22 * mm):
            self.drawString(32 * mm, y, line)
            y -= 2.9 * mm
        self.setFont("Helvetica", 7)
        self.drawRightString(w - 18 * mm, 11.5 * mm, f"Page {self._pageNumber} of {total}")
        self.restoreState()


AUDIT_NOTE_EXISTENCE = (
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
    counts = {"good": n("VERIFIED_GOOD_LAW"), "unverified": n("UNVERIFIED_REFERENCE"), "misquoted": n("MISQUOTED_JUDGMENT"), "fabricated": n("FABRICATED_PRECEDENT"),
              "ratio": n("RATIO_UNCONFIRMED")}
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
    if not run.get("verdicts") and run.get("unresolved"):   # nothing was checked: no number (never 0 or 100 for an unchecked brief)
        badge = Table([[Paragraph('<font size="15" color="#5C554E"><b>Not scored</b></font>', _style("score", fontSize=15, leading=22, alignment=TA_CENTER))],
                       [Paragraph("No citation could be checked", _style("b", fontSize=7, alignment=TA_CENTER, textColor=MUTED))]],
                      colWidths=[40 * mm])
        badge.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 1, MUTED), ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
    else:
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
    # declining safety; Semi-Verified only when there is one, Fabricated always (0 is proof worth showing)
    cells = [("VERIFIED_GOOD_LAW", "Verified Good Law", counts["good"])]
    if counts["unverified"] >= 1:
        cells.append(("UNVERIFIED_REFERENCE", "Semi-Verified Record", counts["unverified"]))
    if counts["ratio"] >= 1:
        cells.append(("RATIO_UNCONFIRMED", "Ratio Unconfirmed", counts["ratio"]))
    cells += [("MISQUOTED_JUDGMENT", "Misquoted Judgment", counts["misquoted"]),
              ("FABRICATED_PRECEDENT", "Fabricated Precedent", counts["fabricated"])]
    chips = Table([[chip(k, label, n) for k, label, n in cells]], colWidths=[174 * mm / len(cells)] * len(cells))
    chips.setStyle(TableStyle([("BACKGROUND", (i_, 0), (i_, 0), VERDICT[k][2]) for i_, (k, _, _) in enumerate(cells)]
                              + [("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                                 ("LINEAFTER", (0, 0), (len(cells) - 2, 0), 2, colors.white)]))
    unresolved = len(run.get("unresolved", []))
    meta = Paragraph(f"<b>Total citations checked:</b> {len(run.get('verdicts', []))} of {total}"
                     + (f" &nbsp;|&nbsp; <b>Not checked:</b> {unresolved} (lookup failed; no verdict given)" if unresolved else ""),
                     S["body"])
    return [top, Spacer(1, 8), chips, Spacer(1, 6), meta, Spacer(1, 4)]


def _toa(verdicts: List[Dict[str, Any]], formal_order: bool = False) -> Table:
    head = [Paragraph(h, S["label"]) for h in ("NO.", "CITATION", "CASE NAME", "VERDICT", "SOURCE")]
    rows = [head]
    style = [("LINEBELOW", (0, 0), (-1, 0), 0.8, INK), ("VALIGN", (0, 0), (-1, -1), "TOP"),
             ("TOPPADDING", (0, 0), (-1, -1), 10), ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
             ("LEFTPADDING", (0, 0), (-1, -1), 12), ("RIGHTPADDING", (0, 0), (-1, -1), 12),
             ("LINEBELOW", (0, 1), (-1, -1), 0.5, colors.HexColor("#F1F5F9"))]
    for i, v in enumerate(verdicts, 1):
        _, fg, bg = VERDICT[v["verdict"]]
        label = _label(v)
        serial = v.get("serial_no") if formal_order else None
        name = _t(v.get("title") or v.get("case_name") or v.get("citation"))
        court = f'<br/><font color="#5C554E" size="7">{_t(v["court"])}</font>' if v.get("court") else ""
        link = (f'<link href="{escape(v["url"], {chr(34): "&quot;"})}" color="#0F0E0D"><u>'
                f'{"View citing order" if _corroboration(v) else "View source" if v["verdict"] == "UNVERIFIED_REFERENCE" else "View on IndianKanoon"}</u></link>'
                if v.get("url") else "No record found")
        rows.append([Paragraph(str(serial or i), S["toa"]), Paragraph(_t(v.get("citation")), S["toab"]),
                     Paragraph(name + court, S["toa"]),
                     Paragraph(f'<font color="{fg.hexval()}"><b>{label}</b></font>'
                               + ('<br/><font color="#D97706" size="7"><b>[Typo Corrected]</b></font>' if _typo_corrected(v) else ""), S["toa"]),
                     Paragraph(link, S["toa"])])
        style.append(("BACKGROUND", (3, i), (3, i), bg))
    t = Table(rows, colWidths=[16 * mm, 31 * mm, 55 * mm, 34 * mm, 38 * mm], repeatRows=1)
    t.setStyle(TableStyle(style))
    return t


ACCENT = {  # thin left rule per status: emerald verified, amber misquoted / unverified, rose fabricated
    "VERIFIED_GOOD_LAW": colors.HexColor("#10B981"),
    "EXISTENCE_CONFIRMED": colors.HexColor("#10B981"), "MISQUOTED_JUDGMENT": colors.HexColor("#F43F5E"),
    "UNVERIFIED_REFERENCE": colors.HexColor("#0EA5E9"), "FABRICATED_PRECEDENT": colors.HexColor("#E11D48"),
    "RATIO_UNCONFIRMED": colors.HexColor("#D97706"),
}
ACCURACY = {  # label, text, fill (paraphrased is a neutral slate: a secondary badge, not a status colour)
    "verbatim": ("Verbatim", colors.HexColor("#15803D"), colors.HexColor("#DCFCE7")),
    "paraphrased": ("Paraphrased", colors.HexColor("#334155"), colors.HexColor("#E2E8F0")),
    "altered": ("Altered", colors.HexColor("#B45309"), colors.HexColor("#FEF3C7")),
    "distorted": ("Distorted", colors.HexColor("#B45309"), colors.HexColor("#FEF3C7")),
    "unconfirmed": ("Citation Exists \u00b7 Holding Unverified", colors.HexColor("#D97706"), colors.HexColor("#FFFBEB")),
    "reference_only": ("Reference Only", colors.HexColor("#334155"), colors.HexColor("#E2E8F0")),
}


_BADGE_COLOURS = {   # text, fill
    "emerald": (colors.HexColor("#15803D"), colors.HexColor("#DCFCE7")),
    "amber": (colors.HexColor("#D97706"), colors.HexColor("#FFFBEB")),
    "rose": (colors.HexColor("#BE123C"), colors.HexColor("#FFE4E6")),
    "slate": (colors.HexColor("#475569"), colors.HexColor("#F1F5F9")),
}


def _pill(text: str, fg, bg, width_mm: float = 50) -> Table:
    t = Table([[Paragraph(f'<font color="{fg.hexval()}" size="7"><b>{text}</b></font>',
                          _style("pill", fontSize=7, leading=9, alignment=TA_CENTER))]], colWidths=[width_mm * mm])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), bg), ("TOPPADDING", (0, 0), (-1, -1), 2.5),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5), ("LEFTPADDING", (0, 0), (-1, -1), 2),
                           ("RIGHTPADDING", (0, 0), (-1, -1), 2)]))
    return t


def _case_meta(v: Dict[str, Any]) -> str:
    """' &bull; ITA No. 1234/2006 &bull; decided 11 September 2009': the case number and decision date the brief states, as metadata."""
    parts = [_t(v["docket"])] if v.get("docket") else []
    if v.get("decided_on"):
        try:
            d = datetime.strptime(v["decided_on"], "%Y-%m-%d")
            parts.append(f"decided {d.day} {d:%B %Y}")
        except ValueError:
            pass
    return "".join(f" &bull; {x}" for x in parts)


def _detail(i: int, v: Dict[str, Any], embedded: Optional[List[Dict[str, Any]]] = None) -> KeepTogether:
    _, fg, bg = VERDICT[v["verdict"]]
    label = _label(v)
    accent = ACCENT.get(v["verdict"], RULE)
    num = v.get("serial_no") or i
    # header: title + citation on the left; status pill with the Quotation Accuracy pill directly under it, top right
    an = v.get("analysis") if isinstance(v.get("analysis"), dict) else None
    marker = " [Typo Corrected]" if _typo_corrected(v) else ""
    if an:   # the two badges of the derived taxonomy: is the citation real, does the court's reasoning support the point
        cit, sub_ = an.get("citation_verification") or {}, an.get("substance_verification") or {}
        pills: List[List[Any]] = [[_pill(_t(cit.get("badge_text") or "Citation Verified"), *_BADGE_COLOURS.get(cit.get("badge_color"), _BADGE_COLOURS["slate"]), 56)],
                                  [_pill(_t(sub_.get("badge_text") or label) + marker, *_BADGE_COLOURS.get(sub_.get("badge_color"), _BADGE_COLOURS["slate"]), 56)]]
    else:
        pills = [[_pill(label + marker, fg, bg, 56)]]
    accuracy = ACCURACY.get(((v.get("evidence") or {}).get("quotation_accuracy") or ""))
    if accuracy:
        pills.append([_pill(accuracy[0] if v["verdict"] == "RATIO_UNCONFIRMED" else f"Quotation Accuracy: {accuracy[0]}", accuracy[1], accuracy[2], 56)])
    if _adverse(v):   # a third, solid red badge: the law has changed on this point
        pills.insert(0, [_pill(_t(v["authority_audit"].get("treatment_label") or "Not good law"), colors.white, colors.HexColor("#DC2626"), 56)])
        accent = colors.HexColor("#DC2626")
    right = Table(pills, colWidths=[56 * mm])
    right.setStyle(TableStyle([("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                               ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    name = v.get("case_name") or v.get("title") or v.get("citation")
    head = Table([[[Paragraph(_t(name), S["h3big"]),                                             # line 1: the case name, dominant
                    Paragraph(f"Sr. No. {num} &bull; {_t(v.get('citation'))}{_case_meta(v)}", S["small"])], right]],   # line 2: Sr. No. and citation
                 colWidths=[118 * mm, 56 * mm])
    head.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBEFORE", (0, 0), (0, -1), 2.2, accent),
                              ("LEFTPADDING", (0, 0), (0, -1), 7), ("RIGHTPADDING", (1, 0), (1, -1), 0),
                              ("TOPPADDING", (0, 0), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -1), 1)]))
    body: List[Any] = [head, Spacer(1, 8)]
    if location_text(v):
        body.append(Paragraph(_t(location_text(v)), S["loc"]))   # where in the document, directly above the claim
        body.append(Spacer(1, 12))
    if v["verdict"] == "MISQUOTED_JUDGMENT":
        where = _anchor_text(v.get("source_anchor"))   # linear blocks (claim, then ratio), never two cramped columns
        t = Table([[Paragraph("CLAIMED IN BRIEF", S["label"])],
                   [Paragraph(f'&ldquo;{_t(v.get("claim"))}&rdquo;', S["airy"])],
                   [Paragraph("COURT RATIO / HOLDING" + (f" ({_t(where).upper()})" if where else ""), S["label"])],
                   [Paragraph(_t(v.get("actual_holding") or v.get("reason")), S["airy"])]],
                  colWidths=[174 * mm])
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 1), bg), ("BOX", (0, 0), (-1, -1), 0.5, RULE),
                               ("LINEBEFORE", (0, 0), (0, -1), 2.2, accent), ("LINEBELOW", (0, 1), (-1, 1), 0.3, RULE),
                               ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 16),
                               ("RIGHTPADDING", (0, 0), (-1, -1), 16),
                               ("TOPPADDING", (0, 0), (-1, -1), 8), ("BOTTOMPADDING", (0, 0), (-1, -1), 8)]))
        body.append(t)
    elif v["verdict"] == "RATIO_UNCONFIRMED":
        body.append(Paragraph(f'<b>Claimed in brief:</b> {_t(v.get("claim"))}', S["narr"]))
        body.append(Spacer(1, 4))
        t = Table([[Paragraph('<font color="#D97706">Ratio Unconfirmed</font>', S["cellb"])], [Paragraph(_t(RATIO_UNCONFIRMED_NOTE), S["cell"])]], colWidths=[174 * mm])
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#FFFBEB")), ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#D97706")),
                               ("LEFTPADDING", (0, 0), (-1, -1), 10), ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                               ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
        body.append(t)
        body += _audit_block(v)
    elif v["verdict"] == "FABRICATED_PRECEDENT":
        t = Table([[Paragraph("<b>No record of this citation was found</b> on IndianKanoon, court portals or legal digests. "
                              "Do not cite it until you have the judgment in hand." + (f"<br/><b>Why:</b> {_t(v.get('reason'))}" if v.get("reason") else ""), S["cell"])]],
                  colWidths=[174 * mm])
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), bg), ("LINEBEFORE", (0, 0), (0, -1), 2.2, accent),
                               ("LEFTPADDING", (0, 0), (-1, -1), 7), ("TOPPADDING", (0, 0), (-1, -1), 5),
                               ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
        body.append(t)
    elif v["verdict"] == "EXISTENCE_CONFIRMED":
        body.append(Paragraph(f'<b>Finding:</b> {_t(v.get("reason"))}', S["cell"]))
    else:
        body.append(Paragraph(f'<b>Claimed in brief:</b> {_t(v.get("claim"))}', S["narr"]))
        if _adverse(v):   # dead on the user's point: the reader sees it before anything that reads as support
            body += _authority_audit(v) + [Spacer(1, 8)]
        held = ("Note:" if (v.get("evidence") or {}).get("quotation_accuracy") == "reference_only" else "Court Held:") \
            if v["verdict"] == "VERIFIED_GOOD_LAW" else "Finding:"   # only a Verified card states what the court held
        body.append(Paragraph(f'<b>{held}</b> {_t(v.get("reason"))}', S["narr"]))
        body += _quote_grounding(v)   # the uniform order: claimed, court held, the judgment's excerpt, then why it passed
        if v["verdict"] == "VERIFIED_GOOD_LAW" and held == "Court Held:":
            body += _audit_block(v, passage=False)
    if v["verdict"] == "MISQUOTED_JUDGMENT":
        body += _quote_grounding(v)
    if not (_adverse(v) and v["verdict"] not in ("MISQUOTED_JUDGMENT", "RATIO_UNCONFIRMED", "FABRICATED_PRECEDENT", "EXISTENCE_CONFIRMED")):
        body += _authority_audit(v)
    body += _propositions(v)
    body += _case_assist(v)
    body += _commentary(v)
    cor = _corroboration(v)
    if cor:
        meta = ", ".join(x for x in (cor.get("court"), cor.get("decision_date")) if x)
        para = cor.get("para")
        body.append(Paragraph(f'<b>Cited in order:</b> {_t(cor.get("order_title") or "an order")}' + (f" ({_t(meta)})" if meta else ""), S["cell"]))
        if para:
            body.append(Paragraph(f"<b>Location:</b> Para {para}", S["cell"]))
        if cor.get("quote"):
            body.append(Paragraph(f'<b>Context:</b> &ldquo;{_t(cor["quote"])}&rdquo;', S["narr"]))
        if cor.get("url"):
            label = "Read Judgment Excerpt on IndianKanoon" + (f" (Para {para})" if para else "")
            body.append(Paragraph(f'<link href="{escape(cor.get("link") or cor["url"], {chr(34): "&quot;"})}" color="#0F0E0D"><u>{label}</u></link>', S["narr"]))
    elif v["verdict"] == "UNVERIFIED_REFERENCE" and v.get("url"):
        host = _t(v.get("court") or "a web source")
        body.append(Paragraph(f'<b>Seen only on:</b> {host} <link href="{escape(v["url"], {chr(34): "&quot;"})}" color="#0F0E0D">'
                              f'<u>View source</u></link>', S["narr"]))
    if v["verdict"] == "UNVERIFIED_REFERENCE":
        srcs = v.get("sources") or []
        if srcs:
            body.append(Paragraph(f"<b>Also found in other legal sources ({len(srcs)})</b>", S["cell"]))
            for x in srcs:
                body.append(Paragraph(f'&bull; <b>{_t(x.get("publisher"))}</b> &mdash; <link href="{escape(x.get("url") or "", {chr(34): "&quot;"})}" '
                                      f'color="#0F0E0D"><u>{_t(x.get("title") or x.get("domain"))}</u></link>', S["cell"]))
            body.append(Spacer(1, 6))
        body.append(Paragraph(f"<i>{_t(SEMI_CAUTION)}</i>", S["small"]))
    body += _discrepancy(v.get("discrepancy"))
    if v.get("match_note"):
        body.append(Paragraph(f'<font color="#B45309"><i>{_t(v["match_note"])}</i></font>', S["cell"]))
    if embedded:
        body.append(Spacer(1, 3))
        body.append(Paragraph(f"<b>Authorities cited within this judgment ({len(embedded)})</b> "
                              "&mdash; recorded, not independently verified", S["small"]))
        for e in embedded:
            body.append(Paragraph(f"&bull; {_t(e.get('cited_as'))} &mdash; {_t(e.get('citation'))} "
                                  f"(p. {_t(e.get('page_number'))}; {_t(e.get('role'))})", S["small"]))
    body.append(Spacer(1, 12))
    body.append(HRFlowable(width="100%", thickness=0.4, color=RULE, spaceAfter=16))   # 28pt between consecutive cards
    return KeepTogether(body)


DEL_MARK = ('<font backColor="#fee2e2" color="#b91c1c"><strike>', "</strike></font>")        # same colours as .diff-del on the web
INS_MARK = ('<font backColor="#d1fae5" color="#065f46"><b>', "</b></font>")          # and .diff-ins


def _anchor_text(a: Optional[Dict[str, Any]]) -> str:
    return anchor_label(a)   # 'Para 3, Line 1' | 'Heading: [ORDER], Line 4' | 'Unnumbered (Near Conclusion), Line 212'


def _redline_markup(ops: List[Dict[str, str]]) -> str:
    out = []
    for o in ops:
        text = _t(o["text"])
        if o["op"] == "del":
            out.append(f"{DEL_MARK[0]}{text}{DEL_MARK[1]}")
        elif o["op"] == "ins":
            out.append(f"{INS_MARK[0]}{text}{INS_MARK[1]}")
        else:
            out.append(text)
    return " ".join(out)


def _quote_grounding(v: Dict[str, Any]) -> List[Any]:
    """Where the quoted or summarised words sit in the judgment: a redline for an altered quote, a side-by-side for a paraphrase, a
    one-line confirmation for a verbatim match. Never a redline for a summary."""
    if v.get("verdict") not in ("VERIFIED_GOOD_LAW", "MISQUOTED_JUDGMENT"):
        return []
    where = _anchor_text(v.get("source_anchor"))
    accuracy = (v.get("evidence") or {}).get("quotation_accuracy")
    ops = v.get("diff_ops") or []
    if ops:
        from src.diff_engine import change_summary
        legend = (f'{DEL_MARK[0]}Red strikethrough{DEL_MARK[1]} = in the judgment, missing from your quote &nbsp;|&nbsp; '
                  f'{INS_MARK[0]}Green{INS_MARK[1]} = in your quote, not in the judgment')
        title = "Closest passage in the judgment" if (v.get("quote_ratio") is not None and v["quote_ratio"] < 0.40) else "Quote compared with the judgment"
        rows = [[Paragraph(f"<b>{title}</b>{(' | ' + _t(where)) if where else ''}", S["cell"])]]
        if change_summary(ops):
            rows.append([Paragraph(f"<b>{_t(change_summary(ops))}</b>", S["cell"])])
        rows += [[Paragraph(_redline_markup(ops), S["airy"])], [Paragraph(legend, S["small"])]]
        callout = Table(rows, colWidths=[174 * mm])
        callout.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F8FAFC")), ("BOX", (0, 0), (-1, -1), 0.6, RULE),
                                     ("LINEBELOW", (0, -2), (-1, -2), 0.3, RULE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                                     ("LEFTPADDING", (0, 0), (-1, -1), 12), ("RIGHTPADDING", (0, 0), (-1, -1), 12),
                                     ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
        return [Spacer(1, 10), KeepTogether([callout]), Spacer(1, 6)]
    if accuracy == "paraphrased" and v.get("judgment_holding_snippet"):
        # ONE highlight box with the court's own words; 'Claimed in brief' is already printed once above (no COUNSEL'S SUMMARY column)
        from src.report_labels import EXCERPT
        rows = [[Paragraph(f"<b>{_t(EXCERPT).upper()}{(' (' + _t(where) + ')') if where else ''}</b>", S["label"])],
                [Paragraph(f"&ldquo;{_t(v['judgment_holding_snippet'])}&rdquo;", S["airy"])]]
        if v.get("quote_note"):
            rows.append([Paragraph(_t(v["quote_note"]), S["small"])])
        t = Table(rows, colWidths=[174 * mm])
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F0FDF4")), ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#86EFAC")),
                               ("LINEBEFORE", (0, 0), (0, -1), 2.2, colors.HexColor("#15803D")), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                               ("LEFTPADDING", (0, 0), (-1, -1), 10), ("RIGHTPADDING", (0, 0), (-1, -1), 10), ("TOPPADDING", (0, 0), (-1, -1), 5),
                               ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
        return [Spacer(1, 4), t]
    if accuracy == "verbatim" and where:
        return [Spacer(1, 3), Paragraph(f'<font color="#065F46"><b>Verified Verbatim Match ({_t(where)})</b></font>', S["cell"])]
    return []


def _target_line(t: Dict[str, Any]) -> str:
    line = _t(" | ".join(x for x in (t.get("case_name"), t.get("reporter"), t.get("court"), t.get("bench_strength"),
                                     f"para {t['pinpoint_paragraph']}" if t.get("pinpoint_paragraph") else "") if x))
    url = t.get("url")
    if isinstance(url, str) and url.startswith("https://indiankanoon.org/doc/"):
        line += f' &nbsp;<link href="{_t(url)}" color="#1D4ED8"><u>View on IndianKanoon</u></link>'
    return line


def _paragraphs_markup(text: str) -> str:
    """A drafted block as real paragraphs (a ReportLab Paragraph ignores newlines; a model may send literal '\\n')."""
    from src.textfmt import paragraphs
    return "<br/><br/>".join(_t(x) for x in paragraphs(text))


def _draft_box(text: str, title: str = "Ready to insert") -> Table:
    t = Table([[Paragraph(f"<b>{_t(title)}</b>", S["cell"])], [Paragraph(_paragraphs_markup(text), S["narr"])]], colWidths=[174 * mm])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#FFFFFF")), ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#D97706")),
                           ("LINEBELOW", (0, 0), (-1, 0), 0.3, RULE), ("LEFTPADDING", (0, 0), (-1, -1), 10), ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                           ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    return t


def _audit_block(v: Dict[str, Any], passage: bool = True) -> List[Any]:
    """BLOCK 2, the Verification Audit: WHY the citation passed or failed, with the paragraph and passage it rests on (older runs: derived)."""
    from src.taxonomy import audit_for
    a = audit_for(v)
    if not a:
        return []
    near = a.get("passage")
    out: List[Any] = [Spacer(1, 5), Paragraph("<b>VERIFICATION AUDIT</b>", S["cell"]), Paragraph(f"<b>{_t(a.get('title'))}</b>", S["cell"]),
                      Paragraph(_t(a.get("explanation")) + (f" ({_t(a['paragraph'])})" if a.get("outcome") == "VERIFIED" and a.get("paragraph") else ""), S["narr"])]
    if passage and near and not any(c.get("operative_ratio_excerpt") == near for c in v.get("case_assist") or []):   # a pinpoint card prints it once
        label = "Court's reasoning" if a.get("outcome") == "VERIFIED" else "Closest passage in the judgment"
        out += [Spacer(1, 3), Paragraph(f"<b>{label}</b>{(' | ' + _t(a['paragraph'])) if a.get('paragraph') else ''}", S["indent_cell"]),
                Paragraph(_t(near), S["indent_narr"])]
    return out


LATER_TREATMENT_NOT_CHECKED = "Later treatment not checked for this citation (time or service limit). Check before citing."
_TREATMENT_COLOURS = {"NO_ADVERSE_TREATMENT_FOUND": "#15803D", "CAUTION_DISTINGUISHED": "#57534E", "NOT_BINDING": "#57534E",
                      "PARTIALLY_OVERRULED": "#B45309", "BENCH_CONFLICT": "#B45309", "SUPERSEDED_BY_STATUTE": "#BE123C", "OVERRULED": "#BE123C",
                      "REVERSED": "#BE123C"}


def _link(url: Optional[str], label: str = "View on IndianKanoon") -> str:
    if isinstance(url, str) and url.startswith("https://indiankanoon.org/doc/"):
        return f' &nbsp;<link href="{_t(url)}" color="#1D4ED8"><u>{label}</u></link>'
    return ""


def _propositions(v: Dict[str, Any]) -> List[Any]:
    """Each further proposition the brief cites this authority for, with its own verdict and good-law status (one authority, one credit)."""
    out: List[Any] = []
    for p in v.get("propositions") or []:
        if not isinstance(p, dict) or not p.get("claim"):
            continue
        label = (VERDICT.get(p.get("verdict") or "") or ("Not compared",))[0]
        where = " | ".join(x.replace("Mentioned in brief: ", "") for x in p.get("brief_locations") or [])
        out += [Spacer(1, 6), Paragraph(f"<b>ALSO RELIED ON FOR</b>{(' | ' + _t(where)) if where else ''}", S["cell"]),
                Paragraph(_t(p["claim"]), S["narr"]),
                Paragraph(f"<b>Verdict:</b> {_t(label)}" + (f" &nbsp;|&nbsp; {_t(p.get('reason'))}" if p.get("reason") else ""), S["cell"])]
        out += _authority_audit({**p, "authority_audit": p.get("authority_audit"), "authority_audit_status": p.get("authority_audit_status")})
    return out


DEAD_ON_POINT = ("OVERRULED", "SUPERSEDED_BY_STATUTE", "REVERSED")


def _adverse(v: Dict[str, Any]) -> bool:
    b = v.get("authority_audit")
    return isinstance(b, dict) and b.get("treatment_status") in DEAD_ON_POINT


def _section_head(text: str) -> Table:
    """A block heading inside a card: small caps label with a hairline rule above (the same weight as VERIFICATION AUDIT)."""
    t = Table([[Paragraph(f"<b>{text}</b>", S["label"])]], colWidths=[174 * mm])
    t.setStyle(TableStyle([("LINEABOVE", (0, 0), (-1, 0), 0.4, RULE), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 6),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]))
    return t


def _status_badge(status: str, label: str) -> Table:
    """The good-law label as a padded badge: solid red for a holding that is dead on the user's point, outlined otherwise."""
    dead = status in DEAD_ON_POINT
    colour = colors.HexColor("#DC2626") if dead else colors.HexColor(_TREATMENT_COLOURS.get(status, "#57534E"))
    text = f'<font color="{"#FFFFFF" if dead else colour.hexval()}"><b>{_t(label.upper() if dead else label)}</b></font>'
    from reportlab.pdfbase.pdfmetrics import stringWidth
    width = stringWidth(label.upper() if dead else label, "Helvetica-Bold", 8) + 14   # the badge hugs its label
    t = Table([[Paragraph(text, _style("badge", fontSize=8, leading=10))]], colWidths=[width], hAlign="LEFT")
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colour if dead else colors.white), ("BOX", (0, 0), (-1, -1), 0.6, colour),
                           ("LEFTPADDING", (0, 0), (-1, -1), 6), ("RIGHTPADDING", (0, 0), (-1, -1), 6), ("TOPPADDING", (0, 0), (-1, -1), 3),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
    return t


def _not_checked() -> Paragraph:
    """The amber line under a suggested authority whose own later-treatment check could not run."""
    from src.report_labels import NOT_CHECKED
    return Paragraph(f'<font color="#92400E">{_t(NOT_CHECKED)}</font>', S["small"])


def _alternative_box(alt: Dict[str, Any], dead: bool) -> Table:
    """The nested alternative: indented, boxed, with a coloured rule on its left (red: current law; green: a better authority)."""
    rule = colors.HexColor("#DC2626") if dead else colors.HexColor("#15803D")
    t = Table([[Paragraph(f"<b>{'CURRENT LAW ON THIS POINT' if dead else 'BETTER ALTERNATIVE'}</b>", S["label"])],
               [Paragraph(f"{_t(alt['case_name'])}{', ' + _t(alt['citation']) if alt.get('citation') else ''} | {_t(alt.get('bench_metric'))}"
                          f"{_link(alt.get('url'))}", S["cell"])],
               [Paragraph(_t(alt.get("reason_to_substitute")), S["small"])]]
              + ([[_not_checked()]] if alt.get("audit_status") == "not_checked" else []), colWidths=[166 * mm], hAlign="RIGHT")
    t.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.5, RULE), ("LINEBEFORE", (0, 0), (0, -1), 3, rule), ("BACKGROUND", (0, 0), (-1, -1), colors.white),
                           ("LEFTPADDING", (0, 0), (-1, -1), 9), ("RIGHTPADDING", (0, 0), (-1, -1), 9), ("TOPPADDING", (0, 0), (-1, -1), 3),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
    return t


def _override_table(o: Dict[str, Any], alt: Optional[Dict[str, Any]]) -> Table:
    """A statutory supersession as a two-column record instead of one long paragraph."""
    rows = [("Amending Act", f"{o.get('act') or ''}{' (' + o['act_number'] + ')' if o.get('act_number') else ''}"),
            ("In force", o.get("commencement_text") or o.get("commencement") or ""), ("Provisions", o.get("sections") or ""),
            ("What changed", o.get("what_changed") or ""), ("Applies to", o.get("applies_to") or "")]
    data = [[Paragraph(f"<b>{k}</b>", S["small"]), Paragraph(_t(v), S["cell"])] for k, v in rows if v]
    if isinstance(alt, dict) and alt.get("case_name"):
        data.append([Paragraph("<b>Current law</b>", S["small"]),
                     Paragraph(f"{_t(alt['case_name'])}{', ' + _t(alt['citation']) if alt.get('citation') else ''}{_link(alt.get('url'))}", S["cell"])])
    t = Table(data, colWidths=[30 * mm, 144 * mm])
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBELOW", (0, 0), (-1, -2), 0.3, RULE), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                           ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
    return t


def _authority_audit(v: Dict[str, Any]) -> List[Any]:
    """GOOD LAW STATUS: the later treatment of the proposition the draft relies on, with the alternative nested inside the block."""
    b = v.get("authority_audit")
    if not isinstance(b, dict) or not b.get("treatment_status"):
        if v.get("authority_audit_status") in ("unavailable", "pending"):   # never silent: an unchecked card must not read as clean law
            return [Spacer(1, 5), _section_head("GOOD LAW STATUS"), Paragraph(_t(LATER_TREATMENT_NOT_CHECKED), S["narr"])]
        return []
    status = b["treatment_status"]
    rows: List[Any] = [Spacer(1, 5), _section_head("GOOD LAW STATUS"), _status_badge(status, b.get("treatment_label") or status), Spacer(1, 4)]
    o = b.get("statutory_override")
    alt = b.get("better_alternative")
    if isinstance(o, dict) and o.get("act"):
        rows.append(_override_table(o, alt))
    else:
        rows.append(Paragraph(_t(b.get("status_analysis")), S["narr"]))
    if b.get("statutory_note"):
        rows.append(Paragraph(f"<b>Statutory note:</b> {_t(b['statutory_note'])}", S["small"]))
    cj = b.get("citing_judgment")
    if isinstance(cj, dict) and status != "NO_ADVERSE_TREATMENT_FOUND":
        rows.append(Paragraph(f"{'Recorded in' if cj.get('recorded_only') else 'Later judgment'}: {_t(cj.get('case_name'))}{', ' + _t(cj['citation']) if cj.get('citation') else ''} "
                              f"({_t(cj.get('bench_metric'))}){_link(cj.get('url'), 'open')}", S["small"]))
    lt = b.get("later_treatment")
    if isinstance(lt, dict) and lt.get("held"):   # what the later court did, and what it means for the reader, in plain English
        rows.append(Paragraph(f"<b>What the later court held:</b> {_t(lt['held'])}", S["cell"]))
        if lt.get("effect"):
            rows.append(Paragraph(f"<b>What it means for you:</b> {_t(lt['effect'])}", S["cell"]))
    if b.get("safe_to_cite_for"):
        rows.append(Paragraph(f"<b>Safe to cite for:</b> {_t(b['safe_to_cite_for'])}", S["cell"]))
    if b.get("do_not_cite_for"):
        rows.append(Paragraph(f"<b>Do not cite for:</b> {_t(b['do_not_cite_for'])}", S["cell"]))
    if isinstance(alt, dict) and alt.get("case_name") and not (isinstance(o, dict) and o.get("act")):
        rows += [Spacer(1, 4), _alternative_box(alt, status in DEAD_ON_POINT)]
    if b.get("coverage"):
        rows += [Spacer(1, 3), Paragraph(_t(b["coverage"]), S["small"])]
    return [KeepTogether(rows)]


def _fortifier(result: Optional[Dict[str, Any]]) -> List[Any]:
    """Fortify Your Brief, the last section: one recommended additional ground in four parts a busy lawyer reads in seconds (what can be
    strengthened, why it helps, the supporting authority and its ratio, the ready-to-insert pleading)."""
    from src.report_labels import FORTIFIER
    if not isinstance(result, dict):
        return []
    out: List[Any] = [Spacer(1, 8), Paragraph(FORTIFIER, S["h2"])]
    b = result.get("block")
    if result.get("status") != "found" or not isinstance(b, dict):
        return out + [Paragraph(_t(result.get("note") or "No additional ground was identified for this draft."), S["body"])]
    out.append(Paragraph(f"<b>{_t(b.get('identified_missing_gap'))}</b>", S["narr"]))
    meta = [x for x in (b.get("forum"), b.get("proceeding"), b.get("legal_basis")) if x]   # a forum the draft does not state is omitted, never 'not stated'
    if meta:
        out.append(Paragraph(_t(" | ".join(meta)), S["small"]))
    if b.get("legal_basis_note"):
        out.append(Paragraph(f'<font color="#92400E">{_t(b["legal_basis_note"])}</font>', S["small"]))
    out += [Spacer(1, 4), Paragraph("<b>1. What can be strengthened</b>", S["cell"]), Paragraph(_t(b.get("gap") or b.get("identified_missing_gap")), S["narr"]),
            Paragraph("<b>2. Why this helps your case</b>", S["cell"]), Paragraph(_t(b.get("strategic_impact") or b.get("proposition")), S["narr"])]
    if b.get("factual_anchor"):
        out.append(Paragraph(f"<i>From your draft:</i> &ldquo;{_t(b['factual_anchor'])}&rdquo;", S["small"]))
    out += [Spacer(1, 4), Paragraph("<b>3. Supporting authority</b>", S["cell"]),
            Paragraph(f"{_t(b.get('recommended_authority_name'))}"
                      f"{', ' + _t(b['recommended_authority_citation']) if b.get('recommended_authority_citation') else ''}"
                      f"{' (' + _t(b['bench_metric']) + ')' if b.get('bench_metric') else ''}{_link(b.get('recommended_authority_url'))}", S["cell"])]
    ratio = b.get("authority_ratio") or b.get("authority_excerpt")
    if ratio:
        out.append(Paragraph(f"<b>Ratio:</b> &ldquo;{_t(ratio)}&rdquo;", S["narr"]))
    if b.get("audit_status") == "not_checked":
        out.append(_not_checked())
    out += [Spacer(1, 4), Paragraph("<b>4. Ready-to-insert pleading</b>", S["cell"]), Paragraph(f"<i>Insert:</i> {_t(b.get('insertion_point_in_draft'))}", S["small"]),
            Spacer(1, 3), _draft_box(b.get("mogha_drafted_block") or "", "Copy-ready text")]
    if b.get("disclaimer"):
        out.append(Paragraph(_t(b["disclaimer"]), S["small"]))
    return [KeepTogether(out)]


def _resolution_banner(notice: str) -> Table:
    t = Table([[Paragraph(_t(notice), S["cell"])]], colWidths=[174 * mm])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#FFFBEB")), ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#D97706")),
                           ("LEFTPADDING", (0, 0), (-1, -1), 10), ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                           ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    return t


from src.report_labels import CASE_ASSIST as _CASE_ASSIST  # noqa: E402
CASE_ASSIST_HEAD = _CASE_ASSIST.upper()


def _case_assist(v: Dict) -> List:
    """The whole Case Assist card under the callout: badge, framing, advocate-style formulation, the authority and its pinpoint, the verbatim
    excerpt, the ready-to-insert draft box, the disclaimer and the alternate authority. Each card stays on one page when it fits."""
    out: List = []
    cards = v.get("case_assist") or []
    if v.get("case_assist_status") in ("none", "pending") and not cards:   # an unconfirmed card ALWAYS carries its resolution
        from src.case_assist import NO_AUTHORITY_NOTICE
        out.append(KeepTogether([Spacer(1, 6), Paragraph(f"<b>{CASE_ASSIST_HEAD}</b>", S["cell"]), Spacer(1, 2),
                                 _resolution_banner(v.get("case_assist_notice") or NO_AUTHORITY_NOTICE)]))
    for c in cards:
        t = c.get("target_citation") or {}
        label = "Closest operative passage" if c.get("type") == "SCENARIO_A_PINPOINT" else "Suggested replacement authority"
        card: List = [Spacer(1, 6), Paragraph(f"<b>{CASE_ASSIST_HEAD}</b>", S["cell"]), Paragraph(f"<b>{label}</b>", S["cell"])]
        if c.get("framing_reason"):
            card.append(Paragraph(_t(c["framing_reason"]), S["small"]))
        if c.get("advocate_style_formulation"):
            card += [Spacer(1, 2), Paragraph(f"<b>Advocate-style formulation:</b> {_t(c['advocate_style_formulation'])}", S["narr"])]
        card += [Paragraph(_target_line(t), S["cell"]), Paragraph(f'"{_t(c.get("operative_ratio_excerpt"))}"', S["narr"]), Spacer(1, 3)]
        if c.get("audit_status") == "not_checked":
            card.append(_not_checked())
        if c.get("ready_to_insert_draft_text"):
            card.append(_draft_box(c["ready_to_insert_draft_text"]))
        if c.get("disclaimer"):
            card.append(Paragraph(_t(c["disclaimer"]), S["small"]))
        for a in c.get("alternates") or []:
            card += [Spacer(1, 4), Paragraph("<b>Another authority</b>", S["cell"]),
                     Paragraph(_target_line(a.get("target_citation") or {}), S["cell"]),
                     Paragraph(f'"{_t(a.get("operative_ratio_excerpt"))}"', S["narr"])]
            if a.get("ready_to_insert_draft_text"):
                card += [Spacer(1, 2), _draft_box(a["ready_to_insert_draft_text"])]
        out.append(KeepTogether(card))
    return out


def _commentary(v: Dict[str, Any]) -> List[Any]:
    """The commentary links fetched during verification, listed under the card (nothing when none were found)."""
    ext = ((v.get("analysis") or {}).get("external_resources") or {}) if isinstance(v.get("analysis"), dict) else {}
    links = [x for x in ext.get("commentary_and_analysis") or [] if isinstance(x, dict) and x.get("url") and x.get("title")]
    if not links:
        return []
    out: List[Any] = [Spacer(1, 4), Paragraph(f"<b>Practice Notes &amp; Articles ({len(links)})</b>", S["cell"])]
    for x in links[:4]:
        url = escape(x["url"], {chr(34): "&quot;"})
        label = _t(x.get("badge_label") or "Commentary").replace(" ", "&nbsp;")   # the bracketed label never breaks across lines: '[Doctrinal Analysis]' stays whole
        domain = _t(urlparse(x["url"]).netloc.lower().removeprefix("www.") or x.get("source_name") or "")
        out.append(Paragraph(f'{x.get("rank", "")}.&nbsp;[{label}]&nbsp;<link href="{url}" color="#0F0E0D"><u>{_t(x["title"])}</u></link>'
                             f'<font color="#5C554E" size="7"> &middot; {domain}</font>', S["narr"]))
    return out


def _at(locs: List[str]) -> str:
    return " in the brief at " + " | ".join(locs) if locs else " in the brief"


def _amber_callout(paras: List[Any]) -> Table:
    """Amber callout: #FFFBEB fill, #D97706 border and left rule."""
    t = Table([[paras]], colWidths=[174 * mm])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#FFFBEB")), ("BOX", (0, 0), (-1, -1), 0.8, colors.HexColor("#D97706")),
                           ("LINEBEFORE", (0, 0), (0, -1), 3, colors.HexColor("#D97706")), ("LEFTPADDING", (0, 0), (-1, -1), 10),
                           ("RIGHTPADDING", (0, 0), (-1, -1), 10), ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    return t


def _discrepancy(d: Optional[Dict[str, Any]]) -> List[Any]:
    """The reconciliation notice of an authority the brief cites under more than one citation string."""
    if not d:
        return []
    out: List[Any] = [Spacer(1, 4)]
    if d.get("kind") == "internal":
        v = d["valid"]
        out.append(Paragraph("<b>Internal Discrepancy Detected:</b>", S["cell"]))
        for t in d["typos"]:
            out.append(Paragraph(f"&bull; Cited as {_t(t['citation'])}{_t(_at(t.get('locations') or []))}.", S["cell"]))
        out.append(Paragraph(f"&bull; Also cited as {_t(v['citation'])}{_t(_at(v.get('locations') or []))}.", S["cell"]))
        out.append(Paragraph(f"CiteSafe verified the authority using the authentic record ({_t(v['citation'])}). "
                             "Please correct the typo in your brief before filing.", S["narr"]))
    elif d.get("kind") == "corrected":
        court = f" ({_t(d['court'])})" if d.get("court") else ""
        where = f" at {_t(' | '.join(d['locations']))}" if d.get("locations") else ""
        out += [_amber_callout([Paragraph('<font color="#D97706">Citation Corrected During Audit:</font>', S["cellb"]),
                                Paragraph(f"&bull; Originally cited in brief as: {_t(d['original_citation'])}{where}.", S["cell"]),
                                Paragraph(f"&bull; Verified against authentic court record: {_t(d['verified_citation'])}{court}.", S["cell"]),
                                Paragraph("Please update this citation in your brief prior to court filing.", S["narr"])])]
    elif d.get("kind") == "name":
        out += [_amber_callout([Paragraph(f'<font color="#D97706">Did you mean:</font> {_t(d["suggested_citation"])}?', S["cellb"]),
                                Paragraph(f"The brief names this case &ldquo;{_t(d['cited_name'])}&rdquo;; the citation is right and the authority was audited "
                                          "under the court's spelling. Please correct the party names in your brief.", S["narr"])])]
    elif d.get("kind") == "declined":   # a pending external typo never reaches a report (build_pdf refuses it)
        court = f" ({_t(d['court'])})" if d.get("court") else ""
        out.append(Paragraph(f"<b>Counsel kept the original citation</b> ({_t(d['cited'])}). Court records locate this case as "
                             f"{_t(d.get('court_records') or 'another citation')}{court}.", S["cell"]))
    return out


LEGEND_VERDICTS = [
    ("Verified Good Law", "Primary judgment retrieved from official records; asserted legal test or proposition accurately "
                          "reflects the court's holding."),
    ("Semi-Verified Record", "Standalone judgment unindexed, but the authority is cited within reported "
                             "High Court / Supreme Court decisions."),
    ("Ratio Unconfirmed", "The citation exists in official records, but the asserted legal proposition could not be located in the "
                          "court's holding. Pinpoint verification required (half credit)."),
    ("Misquoted Judgment", "Precedent exists, but the asserted proposition or holding directly contradicts, reverses, or "
                           "misrepresents the court's ratio."),
    ("Fabricated Precedent", "No record found across court portals, law reports, or digital registries. Indicative of LLM "
                             "citation hallucination."),
]
LEGEND_BADGES = [
    ("Citation Verified", "The citation exists in court records with matching parties and reporter details."),
    ("Citation Corrected", "The brief's citation had a clerical or reporter typo; it resolves to a court record, and the correction is logged."),
    ("Fabricated Precedent", "No record of the citation was found; it may be a mistake or a hallucination."),
    ("Legal Principle Matches", "The court's reasoning supports the legal point counsel asserted."),
    ("Principle Matches \u00b7 Pinpoint Not Confirmed", "The judgment carries the terms of the proposition together, but the paragraph stating the "
                                                       "rule was not located. Confirm the pinpoint before relying on it."),
    ("Principle Not Found in Judgment", "The judgment is genuine, but the specific rule claimed was not laid down in the text checked."),
    ("Contrary Ruling by Court", "The court held the opposite of what counsel asserted."),
    ("Not Assessed", "The judgment text was not read, so the point was not compared."),
]
LEGEND_TREATMENT = [
    ("No adverse treatment found", "No later judgment read, and no amendment in the Static Legislative Registry, struck down the proposition. It "
                                   "states how many later judgments were checked and when; it is a sample, not proof that none exists."),
    ("Distinguished / confined to facts", "A later court distinguished the case or confined it to its facts. The proposition stands; check your facts."),
    ("Disagreed with (not binding)", "A different High Court disagreed. That view is persuasive only."),
    ("Partially overruled", "A larger bench disapproved the case on a different point; the proposition relied on is not affected."),
    ("Doubted / referred to a larger bench", "A coordinate bench doubted the case or referred the question; the point is unsettled."),
    ("Superseded by statute", "An amending Act took away the basis of the holding for this proposition (Static Legislative Registry: Arbitration "
                              "Amendment 2015, Specific Relief Amendment 2018). Cite the post-amendment governing law."),
    ("Overruled on your point", "A court competent to do so overruled the case on the proposition relied on. Cite the overruling judgment."),
    ("Reversed in appeal", "The judgment was set aside in appeal or review of the same dispute. It cannot be cited."),
]
LEGEND_ACCURACY = [
    ("Verbatim", "Quoted words match the official reported judgment text (word-level similarity of 95% or more)."),
    ("Paraphrased", "Legal proposition and ratio decidendi are substantively sound, phrased in counsel's own words or condensed."),
    ("Altered", "Quoted words differ from the judgment (similarity under 95%); the redline shows what was omitted or added. The verdict rests on the substance."),
    ("Distorted", "Asserted holding or quote misstates or reverses the actual legal rule laid down by the court."),
    ("Citation Exists \u00b7 Holding Unverified", "Shown with Ratio Unconfirmed: the authority is genuine, but the asserted rule was not located in its holding."),
    ("Reference Only", "Authority was cited as a general reference without quoting an explicit proposition or excerpt."),
]
_LEGEND_BORDER = colors.HexColor("#E2E8F0")
_H = colors.HexColor
LEGEND_PILLS = {  # border, fill, text
    "Verified Good Law": (_H("#10b981"), _H("#ecfdf5"), _H("#065f46")),
    "Semi-Verified Record": (_H("#0284c7"), _H("#f0f9ff"), _H("#0369a1")),
    "Misquoted Judgment": (_H("#f43f5e"), _H("#fff1f2"), _H("#9f1239")),
    "Citation Verified": (_H("#10b981"), _H("#ecfdf5"), _H("#065f46")),
    "Citation Corrected": (_H("#d97706"), _H("#fffbeb"), _H("#d97706")),
    "Legal Principle Matches": (_H("#10b981"), _H("#ecfdf5"), _H("#065f46")),
    "Principle Matches \u00b7 Pinpoint Not Confirmed": (_H("#d97706"), _H("#fffbeb"), _H("#d97706")),
    "No adverse treatment found": (_H("#10b981"), _H("#ecfdf5"), _H("#065f46")),
    "Distinguished / confined to facts": (_H("#94a3b8"), _H("#f1f5f9"), _H("#475569")),
    "Disagreed with (not binding)": (_H("#94a3b8"), _H("#f1f5f9"), _H("#475569")),
    "Partially overruled": (_H("#d97706"), _H("#fffbeb"), _H("#92400e")),
    "Doubted / referred to a larger bench": (_H("#d97706"), _H("#fffbeb"), _H("#92400e")),
    "Superseded by statute": (_H("#dc2626"), _H("#dc2626"), _H("#ffffff")),
    "Overruled on your point": (_H("#dc2626"), _H("#dc2626"), _H("#ffffff")),
    "Reversed in appeal": (_H("#dc2626"), _H("#dc2626"), _H("#ffffff")),
    "Principle Not Found in Judgment": (_H("#d97706"), _H("#fffbeb"), _H("#d97706")),
    "Contrary Ruling by Court": (_H("#f43f5e"), _H("#fff1f2"), _H("#9f1239")),
    "Not Assessed": (_H("#94a3b8"), _H("#f1f5f9"), _H("#475569")),
    "Ratio Unconfirmed": (_H("#d97706"), _H("#fffbeb"), _H("#d97706")),
    "Citation Exists \u00b7 Holding Unverified": (_H("#d97706"), _H("#fffbeb"), _H("#d97706")),
    "Fabricated Precedent": (_H("#f43f5e"), _H("#fff1f2"), _H("#9f1239")),
    "Verbatim": (_H("#10b981"), _H("#ecfdf5"), _H("#065f46")),
    "Paraphrased": (_H("#64748b"), _H("#f1f5f9"), _H("#334155")),
    "Altered": (_H("#f59e0b"), _H("#fffbeb"), _H("#92400e")),
    "Distorted": (_H("#f59e0b"), _H("#fffbeb"), _H("#92400e")),
    "Reference Only": (_H("#9ca3af"), _H("#f3f4f6"), _H("#4b5563")),
}


def _legend_pill(text: str) -> Table:
    border, fill, ink = LEGEND_PILLS[text]
    t = Table([[Paragraph(f'<font color="{ink.hexval()}" size="7.5"><b>{_t(text)}</b></font>',
                          _style("lp", fontSize=7.5, leading=10, alignment=TA_CENTER))]], colWidths=[34 * mm])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), fill), ("BOX", (0, 0), (-1, -1), 0.9, border),
                           ("ROUNDEDCORNERS", [6, 6, 6, 6]), ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                           ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4)]))
    return t


def _legend_table(head: str, rows: List[Any]) -> Table:
    data = [[Paragraph(head, S["legendb"]), Paragraph("Definition", S["legendb"])]]
    data += [[_legend_pill(k), Paragraph(_t(d), S["legend"])] for k, d in rows]
    t = Table(data, colWidths=[40 * mm, 134 * mm])
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.75, _LEGEND_BORDER), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F8FAFC")),
                           ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 8), ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                           ("LEFTPADDING", (0, 0), (-1, -1), 10), ("RIGHTPADDING", (0, 0), (-1, -1), 10)]))
    return t


_KIND_LABEL = {"ai_artifact": "Drafting-tool leftover", "placeholder": "Placeholder", "nomenclature": "Nomenclature", "statute_format": "Statutory format"}


def _hygiene_notes(findings: Optional[List[Dict[str, Any]]]) -> List[Any]:
    """The read-only hygiene findings about the brief (nothing when there are none)."""
    rows = [f for f in findings or [] if isinstance(f, dict) and f.get("text")]
    if not rows:
        return []
    from src.report_labels import HYGIENE
    out: List[Any] = [Spacer(1, 8), Paragraph(HYGIENE, S["h2"]),
                      Paragraph("Suggestions about the brief itself. Your brief is never changed by CiteSafe.", S["small"]), Spacer(1, 3)]
    data = [[Paragraph(h, S["legendb"]) for h in ("Type", "Where", "Text", "Suggestion")]]
    data += [[Paragraph(_t(_KIND_LABEL.get(f.get("kind"), "Note")), S["cell"]), Paragraph(_t(f.get("location") or ""), S["small"]),
              Paragraph(_t(f["text"]), S["cell"]), Paragraph(_t(f.get("suggestion")), S["small"])] for f in rows]
    t = Table(data, colWidths=[32 * mm, 26 * mm, 62 * mm, 54 * mm], repeatRows=1)
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, _LEGEND_BORDER), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F8FAFC")),
                           ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                           ("LEFTPADDING", (0, 0), (-1, -1), 6), ("RIGHTPADDING", (0, 0), (-1, -1), 6)]))
    return out + [t]


def _legend() -> KeepTogether:
    """The auditing taxonomy: what every status and every quotation-accuracy marker means. Never split across pages."""
    return KeepTogether([Paragraph("Auditing Taxonomy &amp; Legend", S["h2"]),
                         Paragraph("Part 1: Primary Verdicts", S["h3"]), _legend_table("Status", LEGEND_VERDICTS), Spacer(1, 12),
                         Paragraph("Part 2: Quotation Accuracy Scale", S["h3"]), _legend_table("Marker", LEGEND_ACCURACY), Spacer(1, 12),
                         Paragraph("Part 3: The Two Badges on Each Card", S["h3"]), _legend_table("Badge", LEGEND_BADGES), Spacer(1, 12),
                         Paragraph("Part 4: Good Law Status", S["h3"]), _legend_table("Status", LEGEND_TREATMENT)])


def build_pdf(run: Dict[str, Any]) -> bytes:
    """Render a run (as returned by userdb.get_run) to PDF bytes. Refuses a run with a typo card awaiting counsel."""
    from src.vetstream import is_pending
    if any(is_pending(v) for v in run.get("verdicts", [])):
        raise ValueError("A citation awaits the advocate's decision; no report is issued until it is resolved.")
    when = _parse_time(run.get("completed_at") or run.get("created_at"))
    run = {**run, "verdicts": [{**v, "verdict": "UNVERIFIED_REFERENCE"} if v.get("verdict") == "AUTHENTIC_RECORD" else v
                              for v in run.get("verdicts", [])]}   # older runs: Authentic Record is a Semi-Verified Record now
    def _seq(v):   # Sr. No. when the brief numbers its authorities, else document order (c1, c2, ... c10)
        m = re.search(r"\d+", str(v.get("id", "")))
        return (v.get("serial_no") or 10 ** 6, int(m.group()) if m else 10 ** 6)
    verdicts = sorted(run.get("verdicts", []), key=_seq)
    formal = bool(verdicts) and all(v.get("serial_no") for v in verdicts)
    by_serial = {a["serial_no"]: a["secondary_citations_embedded"]
                 for a in ((run.get("authorities") or {}).get("authorities") or [])}
    toa_order = verdicts
    buf = io.BytesIO()
    w, h = A4
    doc = BaseDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm,
                          bottomMargin=26 * mm, title="CiteSafe Citation Verification Report", author="CiteSafe")
    doc.addPageTemplates([PageTemplate(id="p", frames=[Frame(18 * mm, 26 * mm, w - 36 * mm, h - 42 * mm, id="f",
                                                           leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)],
                                       )])
    story: List[Any] = _header(run, when)
    story += [Paragraph("Table of Authorities", S["h2"])]
    story.append(_toa(toa_order, formal) if verdicts else Paragraph("No citations received a verdict.", S["body"]))
    if run.get("unresolved"):
        story += [Spacer(1, 6), Paragraph("Could not confirm / not checked" if run.get("mode") == "existence_only"
                                          else "Not checked (no verdict given)", S["h3"])]
        for u in run["unresolved"]:   # a diagnostic card per authority: where the brief cites it, what was tried, why it failed
            tried = u.get("citations_tried") or ([u["citation"]] if u.get("citation") else [])
            locs = location_text(u)
            lines = [Paragraph(f"<b>{_t(u.get('name'))}</b>" + (f" &bull; Sr. No. {u['serial_no']}" if u.get("serial_no") else ""), S["cell"])]
            if locs:
                lines.append(Paragraph(_t(locs), S["loc"]))
            if tried:
                lines.append(Paragraph(f"<b>Citations tried:</b> {_t(' ; '.join(tried))}", S["cell"]))
            lines.append(Paragraph(f"<b>Reason:</b> {_t(u.get('reason'))}. No verdict was given; retry once the source is reachable.", S["cell"]))
            story.append(KeepTogether(lines + [Spacer(1, 6)]))
    story += [Paragraph("Verification Details", S["h2"])]
    story += [_detail(i, v, by_serial.get(v.get("serial_no"))) for i, v in enumerate(verdicts, 1)]
    story += _hygiene_notes(run.get("hygiene"))
    story += _fortifier(run.get("fortifier"))
    att = Table([[[Paragraph(_t(AUDIT_NOTE_EXISTENCE if run.get("mode") == "existence_only" else AUDIT_NOTE), S["body"]),
                   Spacer(1, 4),
                   Paragraph(f"Report generated {when:%d %B %Y, %H:%M} UTC. Run reference: {_t(run.get('run_id'))}",
                             S["small"])], _Seal(30 * mm)]], colWidths=[140 * mm, 34 * mm])
    att.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    story += [Spacer(1, 4), _legend(), Spacer(1, 8), KeepTogether([Paragraph("Automated Verification Audit", S["h2"]), att])]
    doc.build(story, canvasmaker=_NumberedCanvas)
    return buf.getvalue()
