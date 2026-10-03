"""Builds a realistic arbitral/court compilation PDF for tests: an index grid whose row 12 breaks across a page,
then one section per case with quoted excerpts that cite OTHER cases inside them."""
import io

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

ROWS = [  # serial, title, citation, date, proposition
    (1, "National Highways Authority of India v. Ashoka Buildcon Ltd.", "2023 SCC OnLine Del 5658", "13.09.2023",
     "Quantification of compensation for non-commencement due to delayed Right of Way."),
    (2, "K.S. Puttaswamy v. Union of India", "(2017) 10 SCC 1", "24.08.2017", "Privacy is a fundamental right."),
    (3, "Maneka Gandhi v. Union of India", "(1978) 1 SCC 248", "25.01.1978", "Procedure under Article 21 must be fair."),
    (4, "Shayara Bano v. Union of India", "(2017) 9 SCC 1", "22.08.2017", "Instant triple talaq is unconstitutional."),
    (5, "Anuradha Bhasin v. Union of India", "(2020) 3 SCC 637", "10.01.2020", "Internet shutdowns need proportionality."),
    (6, "Lalita Kumari v. Govt. of U.P.", "(2014) 2 SCC 1", "12.11.2013", "FIR registration is mandatory."),
    (7, "Navtej Singh Johar v. Union of India", "(2018) 10 SCC 1", "06.09.2018", "Section 377 read down."),
    (8, "Vishaka v. State of Rajasthan", "(1997) 6 SCC 241", "13.08.1997", "Workplace harassment guidelines."),
    (9, "Kesavananda Bharati v. State of Kerala", "(1973) 4 SCC 225", "24.04.1973", "Basic structure doctrine."),
    (10, "Sumitomo Heavy Industries Limited v. Oil & Natural Gas Commission of India", "(2010) 11 SCC 296", "20.10.2010",
     "Limited scope of interference with arbitral awards."),
    (11, "Associate Builders v. Delhi Development Authority", "(2015) 3 SCC 49", "25.11.2014", "Public policy ground."),
    (12, "National Highways Authority of India v. PNC-BEL (JV)", "2019 SCC OnLine Del 9461", "26.07.2019",
     "Scope of judicial review under Section 37 of the A&amp;C Act."),
]
BODY = {
    1: "The Court held that compensation for non-commencement caused by delayed Right of Way must be quantified on proof.",
    12: ("The focus of the scrutiny at this stage is to examine whether the decision of the Arbitral Tribunal is based on a "
         "legitimate process. The Bench referred to Sumitomo Heavy Industries Limited v. Oil & Natural Gas Commission of "
         "India, (2010) 11 SCC 296 / MANU/SC/0540/2010, and followed the same with approval. The Bench distinguished "
         "Associate Builders v. Delhi Development Authority, (2015) 3 SCC 49, as it was not applicable to the present claim."),
    3: "Article 21 requires that the procedure be fair, just and reasonable, not arbitrary, as held in A.K. Gopalan reconsidered.",
}


def build_compilation_pdf(with_toa: bool = True, filler_rows: int = 0) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=30, rightMargin=30, topMargin=40, bottomMargin=40)
    st = getSampleStyleSheet()
    story = []
    if with_toa:
        story.append(Paragraph("TABLE OF AUTHORITIES", st["Title"]))
        data = [["Sr. No.", "Case Title", "Citation", "Decided On", "Relevant Proposition"]]
        small = st["BodyText"].clone("s", fontSize=8, leading=10)
        rows = list(ROWS)
        for k in range(filler_rows):  # enough rows to push the table onto a second page
            n = 13 + k
            rows.append((n, f"Filler{n} Traders v. State of Filler{n}", f"({2000 + k}) {n} SCC {n}", "01.01.2001",
                         "A proposition long enough to occupy space on the grid."))
        for sno, title, cite, date, prop in rows:
            data.append([str(sno), Paragraph(title, small), Paragraph(cite, small), date, Paragraph(prop, small)])
        t = Table(data, colWidths=[40, 150, 100, 60, 190], repeatRows=1)
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, "#999999"), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                               ("FONTSIZE", (0, 0), (-1, -1), 8)]))
        story += [t, PageBreak()]
    for sno, title, cite, date, prop in ROWS:
        story.append(Paragraph(f"Sr. No. {sno} - {title}, {cite}", st["Heading3"]))
        story.append(Paragraph(BODY.get(sno, f"Excerpt for {title}: " + prop), st["BodyText"]))
        story.append(Spacer(1, 40 if sno != 11 else 700))  # push Sr. No. 12 onto a later page
    doc.build(story)
    return buf.getvalue()
