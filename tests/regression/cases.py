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

# Cross-search rank (2026-10-25, live CS-C01 trace). Production resolved AIR 1967 SC 1643 to IndianKanoon doc 21266288, a second copy of Golak
# Nath (the golden record points at 120358). On that copy Kesavananda is 3rd / 1st / 2nd in the three cited-by searches, so query 0's top two
# kept Indra Sawhney and Karunakar, Kesavananda was never read and the audit said 'No adverse treatment found'. The exact live hit lists, per
# query (`authority_auditor._queries` then the title search): (doc id, title, docsource, publishdate, 1 when the search headline carried
# treatment wording; the headline text itself is not kept).
_GOLAK_NATH_21266288_HITS = [
    [
        ('1363234', 'Indra Sawhney Etc. Etc vs Union Of India And Others, Etc. Etc. on 16 November, 1992', 'Supreme Court of India', '1992-11-16', 0),
        ('1246653', 'Managing Director Ecil Hyderabad Etc. ... vs B. Karunakar Etc. Etc on 1 October, 1993', 'Supreme Court of India', '1993-10-01', 1),
        ('257876', 'Kesavananda Bharati Sripadagalvaru ... vs State Of Kerala And Anr on 24 April, 1973', 'Supreme Court of India', '1973-04-24', 0),
        ('936707', 'Indira Nehru Gandhi vs Shri Raj Narain & Anr on 7 November, 1975', 'Supreme Court of India', '1975-11-07', 0),
        ('63489929', 'Ashoka Kumar Thakur vs Union Of India & Ors on 10 April, 2008', 'Supreme Court of India', '2008-04-10', 1),
        ('66970168', 'Supreme Court Advocates-On-Record ... vs Union Of India on 16 October, 2015', 'Supreme Court of India', '2015-10-16', 0),
        ('91938676', 'Justice K.S.Puttaswamy(Retd) And Anr. vs Union Of India And Ors. on 24 August, 2017', 'Supreme Court of India', '2017-08-24', 1),
        ('753224', 'Supreme Court Advocates-On-Record ... vs Union Of India on 6 October, 1993', 'Supreme Court of India', '1993-10-06', 1),
        ('496236', 'Madhu Limaye vs Sub-Divisional Magistrate, Monghyr & ... on 28 October, 1970', 'Supreme Court of India', '1970-10-28', 0),
        ('1515136', 'Sh. Jilubhai Nanbhai Khachar Etc Etc vs State Of Gujarat And Anr. Etc. Etc on 20 July, 1994', 'Supreme Court of India', '1994-07-20', 0),
    ],
    [
        ('257876', 'Kesavananda Bharati Sripadagalvaru ... vs State Of Kerala And Anr on 24 April, 1973', 'Supreme Court of India', '1973-04-24', 0),
        ('66970168', 'Supreme Court Advocates-On-Record ... vs Union Of India on 16 October, 2015', 'Supreme Court of India', '2015-10-16', 1),
        ('91938676', 'Justice K.S.Puttaswamy(Retd) And Anr. vs Union Of India And Ors. on 24 August, 2017', 'Supreme Court of India', '2017-08-24', 1),
        ('753224', 'Supreme Court Advocates-On-Record ... vs Union Of India on 6 October, 1993', 'Supreme Court of India', '1993-10-06', 1),
        ('496236', 'Madhu Limaye vs Sub-Divisional Magistrate, Monghyr & ... on 28 October, 1970', 'Supreme Court of India', '1970-10-28', 0),
        ('101278772', 'State Of Gujarat vs Mirzapur Moti Kureshi Kassab Jamat & Ors on 26 October, 2005', 'Supreme Court of India', '2005-10-26', 1),
        ('165099707', 'Additional District Magistrate, ... vs Shivakant Shukla on 28 April, 1976', 'Supreme Court of India', '1976-04-28', 0),
        ('1903935', 'Kuldip Nayar vs Union Of India & Ors on 22 August, 2006', 'Supreme Court of India', '2006-08-22', 0),
        ('1281413', 'Kuldip Nayar vs Union Of India & Ors on 22 August, 2006', 'Supreme Court of India', '2006-08-22', 0),
        ('572205', 'Anil Sabharwal vs State Of Haryana And Ors. on 21 March, 1997', 'Punjab-Haryana High Court', '1997-03-21', 1),
    ],
    [
        ('1246653', 'Managing Director Ecil Hyderabad Etc. ... vs B. Karunakar Etc. Etc on 1 October, 1993', 'Supreme Court of India', '1993-10-01', 1),
        ('257876', 'Kesavananda Bharati Sripadagalvaru ... vs State Of Kerala And Anr on 24 April, 1973', 'Supreme Court of India', '1973-04-24', 0),
        ('1130169', 'State Of Kerala & Anr vs N. M. Thomas & Ors on 19 September, 1975', 'Supreme Court of India', '1975-09-19', 0),
        ('312106', 'Kailash Chand Sharma vs State Of Rajasthan & Ors on 30 July, 2002', 'Supreme Court of India', '2002-07-30', 0),
        ('66970168', 'Supreme Court Advocates-On-Record ... vs Union Of India on 16 October, 2015', 'Supreme Court of India', '2015-10-16', 1),
        ('91938676', 'Justice K.S.Puttaswamy(Retd) And Anr. vs Union Of India And Ors. on 24 August, 2017', 'Supreme Court of India', '2017-08-24', 1),
        ('753224', 'Supreme Court Advocates-On-Record ... vs Union Of India on 6 October, 1993', 'Supreme Court of India', '1993-10-06', 1),
        ('496236', 'Madhu Limaye vs Sub-Divisional Magistrate, Monghyr & ... on 28 October, 1970', 'Supreme Court of India', '1970-10-28', 0),
        ('133983619', 'Ramesh Kumar Soni vs State Of Madhya Pradesh on 26 February, 2013', 'Supreme Court of India', '2013-02-26', 1),
        ('101278772', 'State Of Gujarat vs Mirzapur Moti Kureshi Kassab Jamat & Ors on 26 October, 2005', 'Supreme Court of India', '2005-10-26', 0),
    ],
    [
        ('21266288', 'I.C. Golak Nath And Ors. vs State Of Punjab And Anr. on 27 February, 1967', 'Supreme Court of India', '1967-02-27', 0),
    ],
]
_GOLAK_NATH_120358_HITS = [
    [
        ('43475503', 'Mrs. Maneka Gandhi vs Union Of India (Uoi) And Anr. on 25 January, 1978', 'Supreme Court of India', '1978-01-25', 0),
        ('257876', 'Kesavananda Bharati Sripadagalvaru ... vs State Of Kerala And Anr on 24 April, 1973', 'Supreme Court of India', '1973-04-24', 0),
        ('897981', 'Ashok Kumar Gupta , Vidya Sagar Gupta & ... vs State Of U.P. & Ors on 21 March, 1997', 'Supreme Court of India', '1997-03-21', 0),
        ('63489929', 'Ashoka Kumar Thakur vs Union Of India & Ors on 10 April, 2008', 'Supreme Court of India', '2008-04-10', 1),
        ('1939993', 'Minerva Mills Ltd. & Ors vs Union Of India & Ors on 31 July, 1980', 'Supreme Court of India', '1980-07-31', 0),
        ('165099707', 'Additional District Magistrate, ... vs Shivakant Shukla on 28 April, 1976', 'Supreme Court of India', '1976-04-28', 0),
        ('1398781', 'R. S. Nayak vs A. R. Antulay on 16 February, 1984', 'Supreme Court of India', '1984-02-16', 0),
        ('1524072', 'K.T. Plantation Pvt. Ltd. & Anr vs State Of Karnataka on 9 August, 2011', 'Supreme Court of India', '2011-08-09', 0),
        ('1215719', 'Minerva Mills Ltd. And Ors. vs Union Of India (Uoi) And Ors. on 9 May, 1980', 'Supreme Court of India', '1980-05-09', 0),
        ('68376', 'Tika Ram & Ors vs State Of U.P. & Ors on 9 September, 2009', 'Supreme Court of India', '2009-09-09', 1),
    ],
    [
        ('43475503', 'Mrs. Maneka Gandhi vs Union Of India (Uoi) And Anr. on 25 January, 1978', 'Supreme Court of India', '1978-01-25', 0),
        ('257876', 'Kesavananda Bharati Sripadagalvaru ... vs State Of Kerala And Anr on 24 April, 1973', 'Supreme Court of India', '1973-04-24', 0),
        ('1939993', 'Minerva Mills Ltd. & Ors vs Union Of India & Ors on 31 July, 1980', 'Supreme Court of India', '1980-07-31', 0),
        ('165099707', 'Additional District Magistrate, ... vs Shivakant Shukla on 28 April, 1976', 'Supreme Court of India', '1976-04-28', 0),
        ('1215719', 'Minerva Mills Ltd. And Ors. vs Union Of India (Uoi) And Ors. on 9 May, 1980', 'Supreme Court of India', '1980-05-09', 1),
        ('68376', 'Tika Ram & Ors vs State Of U.P. & Ors on 9 September, 2009', 'Supreme Court of India', '2009-09-09', 1),
        ('1445953', 'T.S. Rabari vs Government Of Gujarat And Anr. on 5 August, 1991', 'Gujarat High Court', '1991-08-05', 0),
        ('73973477', 'Income Tax Officer, Ward-1, Raigarh vs Gayatri Construction, Raigarh on 29 May, 2023', 'Income Tax Appellate Tribunal - Raipur', '2023-05-29', 0),
        ('77771755', 'WP(C)/2131/2018 on 17 August, 2022', 'Gauhati High Court', '2022-08-17', 0),
        ('135107635', 'Borgam Rajender vs State Of Ap, Rep By Public Prosecutor, ... on 9 April, 2013', 'Andhra HC (Pre-Telangana)', '2013-04-09', 0),
    ],
    [
        ('1766147', 'Maneka Gandhi vs Union Of India on 25 January, 1978', 'Supreme Court of India', '1978-01-25', 0),
        ('43475503', 'Mrs. Maneka Gandhi vs Union Of India (Uoi) And Anr. on 25 January, 1978', 'Supreme Court of India', '1978-01-25', 0),
        ('257876', 'Kesavananda Bharati Sripadagalvaru ... vs State Of Kerala And Anr on 24 April, 1973', 'Supreme Court of India', '1973-04-24', 0),
        ('897981', 'Ashok Kumar Gupta , Vidya Sagar Gupta & ... vs State Of U.P. & Ors on 21 March, 1997', 'Supreme Court of India', '1997-03-21', 1),
        ('1939993', 'Minerva Mills Ltd. & Ors vs Union Of India & Ors on 31 July, 1980', 'Supreme Court of India', '1980-07-31', 0),
        ('165099707', 'Additional District Magistrate, ... vs Shivakant Shukla on 28 April, 1976', 'Supreme Court of India', '1976-04-28', 0),
        ('1215719', 'Minerva Mills Ltd. And Ors. vs Union Of India (Uoi) And Ors. on 9 May, 1980', 'Supreme Court of India', '1980-05-09', 1),
        ('68376', 'Tika Ram & Ors vs State Of U.P. & Ors on 9 September, 2009', 'Supreme Court of India', '2009-09-09', 1),
        ('649298', 'Heera Lal Umar Son Of Late Sri Moti Lal And ... vs State Of U.P. Through The Secretary, ... on 6 February, 2006', 'Allahabad High Court', '2006-02-06', 1),
        ('849699', 'Employees State Insurance Corporation ... vs Jardine Henderson Staff Association & ... on 25 July, 2006', 'Supreme Court of India', '2006-07-25', 0),
    ],
    [
        ('21266288', 'I.C. Golak Nath And Ors. vs State Of Punjab And Anr. on 27 February, 1967', 'Supreme Court of India', '1967-02-27', 0),
    ],
]
_ADM_JABALPUR_HITS = [
    [
        ('90251163', 'P. Chidambaram vs Directorate Of Enforcement on 5 September, 2019', 'Supreme Court of India', '2019-09-05', 0),
        ('1813801', 'Kartar Singh vs State Of Punjab on 11 March, 1994', 'Supreme Court of India', '1994-03-11', 0),
        ('91938676', 'Justice K.S.Puttaswamy(Retd) And Anr. vs Union Of India And Ors. on 24 August, 2017', 'Supreme Court of India', '2017-08-24', 1),
        ('174974', 'State Of Rajasthan & Ors. Etc. Etc vs Union Of India Etc. Etc on 6 May, 1977', 'Supreme Court of India', '1977-05-06', 0),
        ('1371121', 'Shri Ravinder Kumar Sharma vs The State Of Assam And Ors on 14 September, 1999', 'Supreme Court of India', '1999-09-14', 1),
        ('322504', 'I.R. Coelho (Dead) By Lrs vs State Of Tamil Nadu & Ors on 11 January, 2007', 'Supreme Court of India', '2007-01-11', 1),
        ('1906027', 'I.R.Coelho (Dead) By Lrs vs State Of Tamil Nadu & Ors on 11 January, 2007', 'Supreme Court of India', '2007-01-11', 1),
        ('68534005', 'The State Of Goa vs Fouziya Imtiaz Shaikh on 12 March, 2021', 'Supreme Court of India', '2021-03-12', 0),
        ('662814', 'M/S. Girnar Traders vs State Of Maharashtra & Ors on 27 August, 2007', 'Supreme Court of India', '2007-08-27', 1),
        ('103640961', 'Kaushal Kishor vs The State Of Uttar Pradesh Govt. Of U.P. ... on 3 January, 2023', 'Supreme Court of India', '2023-01-03', 0),
    ],
    [
        ('91938676', 'Justice K.S.Puttaswamy(Retd) And Anr. vs Union Of India And Ors. on 24 August, 2017', 'Supreme Court of India', '2017-08-24', 1),
        ('174974', 'State Of Rajasthan & Ors. Etc. Etc vs Union Of India Etc. Etc on 6 May, 1977', 'Supreme Court of India', '1977-05-06', 0),
        ('68534005', 'The State Of Goa vs Fouziya Imtiaz Shaikh on 12 March, 2021', 'Supreme Court of India', '2021-03-12', 0),
        ('1466674', 'Habu vs State Of Rajasthan on 5 December, 1986', 'Rajasthan High Court - Jaipur', '1986-12-05', 0),
        ('252279', 'State Of Maharashtra vs Kusum Charudutt Bharma Upadhye on 17 November, 1980', 'Bombay High Court', '1980-11-17', 0),
        ('155507368', 'Dinesh Kumar Pandey vs State Of U.P. Thru Secy. And Others on 25 July, 2012', 'Allahabad High Court', '2012-07-25', 1),
        ('1656850', 'Ramdeo Chauhan @ Rajnath Chauhan vs Bani Kant Das & Ors on 19 November, 2010', 'Supreme Court of India', '2010-11-19', 0),
        ('5313432', 'Vidur Impex And Traders Pvt Ltd And Ors. vs Pradeep Kumar Khanna And Ors. on 28 June, 2017', 'Delhi High Court', '2017-06-28', 0),
        ('484930', 'Abdul Taiyab Abbasbhai Malik And Ors. vs The Union Of India (Uoi) And Ors. on 23 August, 1976', 'Madhya Pradesh High Court', '1976-08-23', 0),
        ('41759331', 'M/S Standard Metalloys Pvt. Ltd. vs Union Of India And Ors. on 6 February, 2019', 'Delhi High Court', '2019-02-06', 0),
    ],
    [
        ('91938676', 'Justice K.S.Puttaswamy(Retd) And Anr. vs Union Of India And Ors. on 24 August, 2017', 'Supreme Court of India', '2017-08-24', 1),
        ('174974', 'State Of Rajasthan & Ors. Etc. Etc vs Union Of India Etc. Etc on 6 May, 1977', 'Supreme Court of India', '1977-05-06', 0),
        ('583752', 'Commissioner Of Income-Tax vs Thana Electricity Supply Ltd. on 22 April, 1993', 'Bombay High Court', '1993-04-22', 1),
        ('322504', 'I.R. Coelho (Dead) By Lrs vs State Of Tamil Nadu & Ors on 11 January, 2007', 'Supreme Court of India', '2007-01-11', 1),
        ('1906027', 'I.R.Coelho (Dead) By Lrs vs State Of Tamil Nadu & Ors on 11 January, 2007', 'Supreme Court of India', '2007-01-11', 1),
        ('68534005', 'The State Of Goa vs Fouziya Imtiaz Shaikh on 12 March, 2021', 'Supreme Court of India', '2021-03-12', 0),
        ('1466674', 'Habu vs State Of Rajasthan on 5 December, 1986', 'Rajasthan High Court - Jaipur', '1986-12-05', 1),
        ('252279', 'State Of Maharashtra vs Kusum Charudutt Bharma Upadhye on 17 November, 1980', 'Bombay High Court', '1980-11-17', 0),
        ('155507368', 'Dinesh Kumar Pandey vs State Of U.P. Thru Secy. And Others on 25 July, 2012', 'Allahabad High Court', '2012-07-25', 1),
        ('1656850', 'Ramdeo Chauhan @ Rajnath Chauhan vs Bani Kant Das & Ors on 19 November, 2010', 'Supreme Court of India', '2010-11-19', 0),
    ],
    [
    ],
]
# (id, cited doc id, cited decision date, search name, case name, hits per query, must be read, the reserved slots in order or None)
CITED_BY_RANK_CASES = [
    ("golak-nath-21266288", "21266288", "1967-02-27", "I.C. Golak Nath", "I.C. Golak Nath v. State of Punjab", _GOLAK_NATH_21266288_HITS,
     {"257876"}, ["257876", "66970168"]),
    ("golak-nath-120358", "120358", "1967-02-27", "I.C. Golak Nath", "I.C. Golak Nath v. State of Punjab", _GOLAK_NATH_120358_HITS,
     {"257876"}, ["43475503", "257876"]),
    ("adm-jabalpur-165099707", "165099707", "1976-04-28", "Additional District Magistrate Jabalpur",
     "Additional District Magistrate, Jabalpur v. Shivkant Shukla", _ADM_JABALPUR_HITS, {"91938676"}, ["91938676", "174974"]),
]

# Every AI-suggested authority (Fortifier ground support, Case Assist replacement, a weakened card's better alternative) says whether its later
# treatment was checked, and an adversely treated one is never suggested (2026-10-27: the Fortifier accepted an authority whose audit could not
# run and showed it as if checked; Case Assist replacements were never audited at all).
# (id, producer, what the later-treatment audit answered: None = it could not run / a treatment label, expected: audit_status or 'dropped')
SUGGESTION_GAP_CASES = [
    ("fortifier-unaudited", "fortifier", None, "not_checked"),
    ("fortifier-audited", "fortifier", "NO_ADVERSE_TREATMENT_FOUND", "checked"),
    ("assist-replacement-overruled", "case_assist", "OVERRULED", "dropped"),
    ("assist-replacement-unaudited", "case_assist", None, "not_checked"),
    ("assist-replacement-audited", "case_assist", "CAUTION_DISTINGUISHED", "checked"),
    ("supporting-unaudited", "supporting", None, "not_checked"),
]

# Model output shown to counsel (a Fortifier block, a Case Assist draft, a later-treatment summary) never carries a drafting tool's leftovers or
# broken formatting (2026-10-27: nothing scanned model output; hygiene.scan reads only the brief). Text quoted verbatim from the judgment is exempt.
# (id, generated text, the IndianKanoon excerpt it may quote, finding kinds that must be reported)
GENERATED_LEAK_CASES = [
    ("as-an-ai", "As an AI language model, I submit that the agreement is voidable for economic duress.", "", {"ai_artifact"}),
    ("json-fence", '```json\n{"block": "THAT the agreement is voidable."}\n```', "", {"ai_artifact", "json_residue"}),
    ("bold", "THAT the **Respondent** withheld the admitted dues.", "", {"ai_artifact"}),
    ("literal-break", "THAT the agreement is voidable.\\n\\nBECAUSE the dues were withheld.", "", {"literal_break"}),
    ("json-fragment", '{"gap": "The draft does not plead economic duress."}', "", {"json_residue"}),
    ("doubled-word", "BECAUSE the the Respondent withheld the admitted dues.", "", {"doubled_word"}),
    ("placeholder", "THAT on [insert date] the Respondent withheld the admitted dues.", "", {"placeholder"}),
    ("bullet", "The draft should plead:\n- economic duress\n- coercion", "", {"markdown_list"}),
    ("unbalanced-quote", 'BECAUSE the Court held "a person may have to succumb to pressure.', "", {"unbalanced_quote"}),
    ("judgment-quote-exempt", 'BECAUSE the Court held: "the the contractor had no option but to sign the the agreement"',
     "the the contractor had no option but to sign the the agreement", set()),
    ("clean", 'BECAUSE the Court held: "a person may sometimes have to succumb to the pressure of the other party".',
     "a person may sometimes have to succumb to the pressure of the other party", set()),
]
