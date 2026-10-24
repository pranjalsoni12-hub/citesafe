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

# Statutory registry gaps found while building the golden set (2026-10-24; every fact confirmed on IndianKanoon that day).
_SC = "Supreme Court of India"
ASSOCIATE_BUILDERS = dict(case_name="Associate Builders v. Delhi Development Authority", citation="(2015) 3 SCC 49", reporter="(2015) 3 SCC 49",
                          court=_SC, title="Associate Builders vs Delhi Development Authority on 25 November, 2014",
                          url="https://indiankanoon.org/doc/31621011/")
# (id, cited card, claim, expected registry screen): Ssangyong (AIR 2019 SC 5041) did away with parts of Associate Builders (para 28: its
# para 42.1 'is no longer a ground'; para 30: perversity no longer 'public policy') and KEPT others (justice or morality 'as would shock the
# conscience of the Court as understood in Associate Builders'; s.28(3) 'amended to bring it in line with' it). CS-D05.
REGISTRY_CASES = [
    ("associate-builders-public-policy-and-patent-illegality", ASSOCIATE_BUILDERS,
     "The Supreme Court laid down the contours of public policy and patent illegality in Associate Builders v. Delhi Development Authority.", "trigger"),
    ("associate-builders-by-its-air-citation", dict(ASSOCIATE_BUILDERS, citation="AIR 2015 SC 620", reporter="AIR 2015 SC 620",
                                                    url="https://indiankanoon.org/doc/1/"),
     "An award contrary to the substantive law of India is patently illegal and opposed to the public policy of India under Section 34.", "trigger"),
    ("associate-builders-shock-the-conscience-survives", ASSOCIATE_BUILDERS,
     "An award that shocks the conscience of the court conflicts with justice or morality and is opposed to the public policy of India under "
     "Section 34.", "bypass"),
    ("associate-builders-possible-view-survives", ASSOCIATE_BUILDERS,
     "Under Section 28(3) the construction of the terms of the contract is for the arbitrator, and the court will not interfere with a possible "
     "view on public policy grounds under Section 34.", "bypass"),
]
# Katta Sujatha Reddy (SC, 25 August 2022, doc 64833870) was recalled on review: Siddamsetty Infra Projects v. Katta Sujatha Reddy, 2024 INSC
# 861 (doc 35702503), para 52. The registry named the recalled judgment as the governing authority for the Specific Relief 2018 entry, and
# the auditor could not see a recall on review as a reversal. CS-C06.
KATTA_DOC_ID = "64833870"
KATTA = dict(case_name="Katta Sujatha Reddy v. Siddamsetty Infra Projects Pvt. Ltd.", citation="Civil Appeal No. 5822 of 2022",
             reporter="Civil Appeal No. 5822 of 2022", court=_SC, title="Katta Sujatha Reddy vs M/S Siddamsetty Infra Projects Pvt. ... on 25 August, 2022",
             url="https://indiankanoon.org/doc/64833870/")
KATTA_CLAIM = ("The Supreme Court held that the 2018 amendment to the Specific Relief Act is prospective and cannot apply to transactions that "
               "took place before it came into force.")
KATTA_TEXT = ("Katta Sujatha Reddy vs M/S Siddamsetty Infra Projects Pvt. ... on 25 August, 2022\nBench: Hima Kohli, Krishna Murari, N. V. Ramana\n\n"
              "CIVIL APPEAL NO. 5822 OF 2022\n\n56. In view of the above discussion, we do not have any hesitation in holding that the 2018 amendment "
              "to the Specific Relief Act is prospective and cannot apply to those transactions that took place prior to its coming into force.")
KATTA_REVIEW_TITLE = "M/S Siddamsetty Infra Projects Pvt. Ltd vs Katta Sujatha Reddy on 8 November, 2024"
KATTA_REVIEW_TEXT = (KATTA_REVIEW_TITLE + "\nBench: Dhananjaya Y Chandrachud\n\nReportable 2024 INSC 861 IN THE SUPREME COURT OF INDIA INHERENT "
                     "JURISDICTION Review Petition (C) No. 1565 of 2022 in C.A. No. 5822 of 2022 M/s Siddamsetty Infra Projects Pvt. Ltd. "
                     "...Petitioner Versus Katta Sujatha Reddy & Ors. ...Respondents\n\n"
                     "27. To recall, Clause 21 stipulates that the parties of the \"first part\" are not concerned with the sale consideration as "
                     "they have already received the agreed sale consideration.\n\n"
                     "52. Having concluded that the errors apparent on the face of the record identified above go to the root of the reasoning "
                     "on both the issues of limitation and specific performance, we recall the judgment of this Court dated 25 August 2022. The "
                     "judgment of the High Court dated 23 April 2021 is restored.\n\n53. The review petitions are allowed in the above terms.")

# First full golden baseline (2026-10-25). (id, quoted words, judgment sentence, expected raw quote status): a changed NUMBER written as a word
# is a change of the rule (CS-B11: Arnesh Kumar's 'within two weeks' quoted as 'within four weeks' grounded as Verbatim at 0.96).
QUOTE_NUMBER_CASES = [
    ("number-word-changed",
     "Notice of appearance in terms of Section 41A of Cr.PC be served on the accused within four weeks from the date of institution of the case",
     "Notice of appearance in terms of Section 41A of Cr.PC be served on the accused within two weeks from the date of institution of the case, "
     "which may be extended by the Superintendent of Police of the District for the reasons to be recorded in writing;", "altered"),
    ("digits-for-the-same-number-word",
     "Notice of appearance in terms of Section 41A of Cr.PC be served on the accused within 2 weeks from the date of institution of the case",
     "Notice of appearance in terms of Section 41A of Cr.PC be served on the accused within two weeks from the date of institution of the case, "
     "which may be extended by the Superintendent of Police of the District for the reasons to be recorded in writing;", "verbatim"),
    ("tens-word-changed",
     "the application for condonation must be filed within ninety days of the date on which the order was communicated to the party",
     "the application for condonation must be filed within thirty days of the date on which the order was communicated to the party.", "altered"),
]
# (id, claim, expected status when the model finds the claim's subject absent from the judgment): Misquoted is judged ONLY on quoted or
# attributed text; a proposition followed by a bare 'See' citation is Ratio Unconfirmed (CS-B09: Vishaka cited 'See' for a tax point came
# back Misquoted).
BARE_CITATION_CASES = [
    ("bare-see-citation", "Expenditure on the welfare of employees is a deductible business expense under Section 37 of the Income-tax Act, "
                          "1961. See Vishaka v. State of Rajasthan, (1997) 6 SCC 241.", "RATIO_UNCONFIRMED"),
    ("held-that-attribution", "In Vishaka v. State of Rajasthan, (1997) 6 SCC 241, the Supreme Court held that expenditure on the welfare of "
                              "employees is a deductible business expense under Section 37 of the Income-tax Act, 1961.", "MISQUOTED_JUDGMENT"),
    ("direct-citation-no-signal", "Expenditure on the welfare of employees is a deductible business expense under Section 37 of the Income-tax "
                                  "Act, 1961. Vishaka v. State of Rajasthan, (1997) 6 SCC 241.", "MISQUOTED_JUDGMENT"),   # a citation with no signal asserts the point
    ("court-as-subject", "In Vishaka v. State of Rajasthan, (1997) 6 SCC 241, the Supreme Court treated expenditure on the welfare of employees "
                         "as a deductible business expense under Section 37 of the Income-tax Act, 1961.", "MISQUOTED_JUDGMENT"),
]

# Root-cause pass on the clean baseline (2026-10-25). (id, brief sentence, expected case name): a comma inside an official party's name
# ('Additional District Magistrate, Jabalpur') is part of the name (CS-B15: extracted as 'Jabalpur v. Shivkant Shukla', so the right
# judgment was refused as 'does not match the cited parties').
PARTY_COMMA_CASES = [
    ("designation-comma-place", "In Additional District Magistrate, Jabalpur v. Shivkant Shukla, (1976) 2 SCC 521, the Supreme Court held that x.",
     "Additional District Magistrate, Jabalpur v. Shivkant Shukla"),
    ("collector-comma-place", "See Collector, Bombay v. Foo Ltd., (1990) 1 SCC 1.", "Collector, Bombay v. Foo Ltd."),
    ("commissioner-of-tax-comma-city", "In Commissioner of Income Tax, Delhi v. Foo Ltd., (1990) 1 SCC 1, the Court held that x.",
     "Commissioner of Income Tax, Delhi v. Foo Ltd."),
    ("respondent-office-comma-place", "In Foo Ltd. v. Collector of Customs, Bombay, (1990) 1 SCC 1, the Court held that x.",
     "Foo Ltd. v. Collector of Customs, Bombay"),
    ("lead-in-comma-is-not-a-party", "Before the Tribunal, Foo v. Bar, (1990) 1 SCC 1, was relied upon.", "Foo v. Bar"),
    ("plain-pair-unchanged", "In Foo v. Bar, (1990) 1 SCC 1, the Court held that x.", "Foo v. Bar"),
]
