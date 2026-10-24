"""Regression corpus. Every wrong result ever seen becomes one row here BEFORE it is fixed."""

# (id, text, expected [(case_name, reporter)]) : parsing must produce exactly these names, never a sentence.
PARSE_CASES = [
    ("numbered-submissions-header-and-versus",  # the brief that was mis-read as a Table of Authorities
     "BEFORE THE HON'BLE HIGH COURT OF DELHI AT NEW DELHI\nWRIT PETITION (CIVIL) NO. 1420 OF 2026\n\nIN THE MATTER OF:\n"
     "MODERN LOGISTICS LTD.      ...PETITIONER\nVERSUS\nUNION OF INDIA & ANR.      ...RESPONDENTS\n\n"
     "WRITTEN SUBMISSIONS ON BEHALF OF THE PETITIONER\n\n"
     "1. The supervisory jurisdiction under Section 34 of the Arbitration and Conciliation Act is narrowly circumscribed. "
     "The Supreme Court laid down the contours of public policy and patent illegality in Associate Builders v. Delhi "
     "Development Authority, (2015) 3 SCC 49.\n\n"
     "2. Furthermore, in CIT v. Sunbeam Auto Ltd., (2011) 332 ITR 167 (Del), the Hon'ble Delhi High Court recognized that an "
     "inadequate enquiry does not justify setting aside an assessment order under Section 263 of the Income Tax Act.\n\n"
     "3. Finally, the Respondents cannot place reliance on the purported decision in National Freight Corridors Ltd. v. "
     "Union of India, 2024 SCC OnLine Del 9911, as that citation does not exist in any judicial record.\n",
     [("Associate Builders v. Delhi Development Authority", "(2015) 3 SCC 49"),
      ("CIT v. Sunbeam Auto Ltd.", "(2011) 332 ITR 167 (Del)"),
      ("National Freight Corridors Ltd. v. Union of India", "2024 SCC OnLine Del 9911")]),
    ("consecutive-numbered-paragraphs-no-header",
     "1. It is settled that arbitral awards are reviewed narrowly. See Associate Builders v. Delhi Development Authority, (2015) 3 SCC 49.\n"
     "2. The test of perversity was explained in Kuldeep Singh v. Commissioner of Police, (1999) 2 SCC 10 at length.\n"
     "3. Reliance is placed on Maneka Gandhi v. Union of India, (1978) 1 SCC 248 for the principle of fairness.\n",
     [("Associate Builders v. Delhi Development Authority", "(2015) 3 SCC 49"),
      ("Kuldeep Singh v. Commissioner of Police", "(1999) 2 SCC 10"),
      ("Maneka Gandhi v. Union of India", "(1978) 1 SCC 248")]),
    ("lead-in-words",
     "However Maneka Gandhi v. Union of India, (1978) 1 SCC 248 is distinguishable. Moreover, Shayara Bano v. Union of India, "
     "(2017) 9 SCC 1 is binding. Accordingly, as held in Anuradha Bhasin v. Union of India, (2020) 3 SCC 637, shutdowns need proportionality.",
     [("Maneka Gandhi v. Union of India", "(1978) 1 SCC 248"), ("Shayara Bano v. Union of India", "(2017) 9 SCC 1"),
      ("Anuradha Bhasin v. Union of India", "(2020) 3 SCC 637")]),
    ("two-citations-one-sentence",
     "The Court relied on K.S. Puttaswamy v. Union of India, (2017) 10 SCC 1 and Maneka Gandhi v. Union of India, (1978) 1 SCC 248.",
     [("K.S. Puttaswamy v. Union of India", "(2017) 10 SCC 1"), ("Maneka Gandhi v. Union of India", "(1978) 1 SCC 248")]),
    ("list-of-authorities-with-heading",
     "LIST OF AUTHORITIES\n1. Maneka Gandhi v. Union of India (1978) 1 SCC 248\n2. Shayara Bano v. Union of India (2017) 9 SCC 1\n",
     [("Maneka Gandhi v. Union of India", "(1978) 1 SCC 248"), ("Shayara Bano v. Union of India", "(2017) 9 SCC 1")]),
]

# (id, citation fields, world, expected status or ("unresolved", reason))
# world: ik = [(docsource, title, doc_id)] served for ANY IndianKanoon query; web = [(url, title, snippet)] for the web check.
E2E_CASES = [
    ("genuine-judgment", dict(name="Associate Builders v. Delhi Development Authority", rep="(2015) 3 SCC 49", year=2015, court="Supreme Court",
                              claim="The Court held that patent illegality is a ground under Section 34."),
     dict(ik=[("Supreme Court of India", "Associate Builders vs Delhi Development Authority on 25 November, 2014", 1)], web=[]),
     "VERIFIED_GOOD_LAW"),
    ("tribunal-order-for-a-high-court-citation-web-empty", dict(name="CIT v. Sunbeam Auto Ltd.", rep="(2011) 332 ITR 167 (Del)", year=2011,
                                                               court="Delhi High Court", claim="The Court held that the deduction is allowed."),
     dict(ik=[("Income Tax Appellate Tribunal - Delhi", "Commissioner Of Income Tax vs Sunbeam Auto Ltd on 3 March, 2009", 2)], web=[]),
     "FABRICATED_PRECEDENT"),
    ("tribunal-order-mentioning-the-case-is-only-a-lead", dict(name="CIT v. Sunbeam Auto Ltd.", rep="(2011) 332 ITR 167 (Del)", year=2011,
                                                              court="Delhi High Court", claim="The Court held that the deduction is allowed."),
     dict(ik=[("Income Tax Appellate Tribunal - Delhi", "Commissioner Of Income Tax vs Sunbeam Auto Ltd on 3 March, 2009", 2)],
          web=[("https://indiankanoon.org/doc/9/", "Income Tax Appellate Tribunal - Delhi", "relying on CIT v. Sunbeam Auto Ltd (2011) 332 ITR 167 (Delhi)")]),
     "UNVERIFIED_REFERENCE"),
    ("later-order-between-the-same-parties", dict(name="CIT v. Sunbeam Auto Ltd.", rep="(2011) 332 ITR 167 (Del)", year=2011,
                                                  court="Delhi High Court", claim="The Court held that the deduction is allowed."),
     dict(ik=[("Delhi High Court", "Commissioner Of Income Tax vs Sunbeam Auto Ltd on 30 May, 2012", 3)], web=[]),
     "FABRICATED_PRECEDENT"),
    ("supreme-court-citation-must-not-resolve-to-the-high-court-order", dict(name="Foo Ltd. v. Union of India", rep="(2015) 3 SCC 77", year=2015,
                                                                           court="Supreme Court", claim="The Court held that the levy is invalid."),
     dict(ik=[("Delhi High Court", "Foo Ltd vs Union Of India on 4 March, 2013", 4)], web=[]), "FABRICATED_PRECEDENT"),
    ("other-high-court-same-parties", dict(name="Foo Ltd. v. CIT", rep="(2011) 332 ITR 167 (Del)", year=2011, court="Delhi High Court",
                                           claim="The Court held that the levy is invalid."),
     dict(ik=[("Bombay High Court", "Foo Ltd vs Commissioner Of Income Tax on 4 March, 2010", 5)], web=[]), "FABRICATED_PRECEDENT"),
    ("official-portal-title-only", dict(name="Foo Ltd. v. Union of India", rep="(2019) 7 SCC 77", year=2019, court="Supreme Court",
                                        claim="The Court held that the levy is invalid."),
     dict(ik=[], web=[("https://main.sci.gov.in/j/1.pdf", "Foo Ltd. v. Union of India - Supreme Court of India", "(2019) 7 SCC 77")]),
     "UNVERIFIED_REFERENCE"),
    ("snippet-only-mention", dict(name="Foo Ltd. v. Union of India", rep="(2019) 7 SCC 77", year=2019, court="Supreme Court",
                                  claim="The Court held that the levy is invalid."),
     dict(ik=[], web=[("https://main.sci.gov.in/j/2.pdf", "Bar Ltd. v. State of Kerala - Supreme Court of India",
                       "relying on Foo Ltd. v. Union of India (2019) 7 SCC 77 the Court")]), "UNVERIFIED_REFERENCE"),
    ("fake-open-citation", dict(name="Quasar Traders v. Union of India", rep="(2021) 14 SCC 982", year=2021, court="Supreme Court",
                                claim="The Court held that the levy is invalid."), dict(ik=[], web=[]), "FABRICATED_PRECEDENT"),
    ("fake-vendor-citation", dict(name="National Freight Corridors Ltd. v. Union of India", rep="2024 SCC OnLine Del 9911", year=2024,
                                  court="Delhi High Court", claim="The Court held that the levy is invalid."), dict(ik=[], web=[]),
     "FABRICATED_PRECEDENT"),
    ("impossible-year", dict(name="Foo v. Bar", rep="(2090) 3 SCC 5", year=2090, court="Supreme Court", claim="The Court held x."),
     dict(ik=[], web=[]), "FABRICATED_PRECEDENT"),
    ("name-only-reference", dict(name="Foo v. Bar", rep="", year=None, court=None, claim="The Court held x."), dict(ik=[], web=[]),
     ("unresolved", "not_confirmed")),
]

# (id, judgment paragraphs, brief claim, expected status, expected raw quote status): a verbatim quotation is the court's holding only when the
# court ADOPTS the words. Live golden run 2026-10-24 (CS-B06): Puttaswamy quoted for the view it overruled ("the right to privacy is not
# protected by the Constitution", which stands only in the sentence overruling M P Sharma) came back Verified.
_PUTTASWAMY_ORDER = [
    "1. The reference before this Bench is whether the Constitution protects a right to privacy, and the earlier decisions in M P Sharma and "
    "Kharak Singh were placed before us. " + "The Bench has heard learned counsel at length on the history of the right and on comparative law. " * 14,
    "2. We accordingly answer the reference in the following terms. (i) The decision in M P Sharma which holds that the right to privacy is not "
    "protected by the Constitution stands over-ruled; (ii) The decision in Kharak Singh to the extent that it holds that the right to privacy is "
    "not protected by the Constitution stands over-ruled; (iii) The right to privacy is protected as an intrinsic part of the right to life and "
    "personal liberty under Article 21 and as a part of the freedoms guaranteed by Part III of the Constitution.",
]
QUOTE_CONTEXT_CASES = [
    ("quote-of-the-overruled-view",   # CS-B06
     _PUTTASWAMY_ORDER, 'The Court recorded that "the right to privacy is not protected by the Constitution".', "MISQUOTED_JUDGMENT", "verbatim"),
    ("quote-of-the-adopted-holding",  # CS-A05: the same judgment, the court's own words
     _PUTTASWAMY_ORDER, 'The Court declared: "The right to privacy is protected as an intrinsic part of the right to life and personal liberty '
                        'under Article 21".', "VERIFIED_GOOD_LAW", "verbatim"),
]
