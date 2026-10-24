"""Static Legislative Registry: holdings an amending statute took away, checked BEFORE any cited-by search (`authority_auditor`).

Curated legal content, the one exception to 'ground truth from IndianKanoon': every entry names the amending Act, its commencement, the
substituted provisions and the post-amendment Supreme Court judgment that recognised the change, each confirmed on IndianKanoon (doc ids below);
an entry that cannot be confirmed ships `active=False`.

Zero false positives. One judgment can be dead on one point and binding on another (ONGC v. Saw Pipes: 'public policy' under s.34 is gone,
liquidated damages under s.74 of the Contract Act is not), so an entry holds ISSUES, not keywords, and a clause of the claim triggers an issue
only when, in that clause:
  - a topic anchor AND (when the issue has them) a forum anchor appear;
  - a BROAD marker shows reliance on the pre-amendment standard (the same words can state the amended law itself: 'cannot re-appreciate evidence');
  - no restrictive marker (the narrow, post-amendment view) and no non-trigger appears;
  - the claim does not already acknowledge the amendment (counsel has handled it).
The cited judgment is matched by IndianKanoon id, report citation or BOTH parties, never a short name ('ONGC' is a party in hundreds of cases),
or, for a class entry, by forum and a decision date before commencement read from the IndianKanoon title. Pure; no network, no model."""
import re
from typing import Any, Dict, List, Optional

from pydantic import BaseModel


class Authority(BaseModel):
    case_name: str
    citation: str
    url: str
    bench_metric: str = ""


class Landmark(BaseModel):
    case_name: str
    citations: List[str]
    ik_doc_ids: List[str]
    survives: List[str] = []     # regexes: points of THIS judgment the amendment left standing (a clause naming one is never flagged)


class ClassRule(BaseModel):
    decided_before: str          # ISO date: only judgments decided before the amendment commenced
    min_tier: int = 2            # High Court or Supreme Court


class StatutoryIssue(BaseModel):
    name: str
    topic: List[str]             # regexes; one must appear in the clause
    forum: List[str] = []        # regexes; when given, one must appear in the same clause
    broad: List[str] = []        # regexes marking reliance on the pre-amendment standard; one is needed for a trigger
    restrictive: List[str] = []  # regexes for the narrow, post-amendment view: the clause is bypassed
    non_triggers: List[str] = []  # regexes for points the amendment left alone: the clause is bypassed
    note: str = ""               # neutral note when the topic matches without a broad marker ('' = plain bypass)
    override: str = ""           # the change for THIS issue (the alert and the analysis use it; '' = the entry's notice)
    governing: Optional[Authority] = None


class StatutoryOverride(BaseModel):
    key: str
    label: str                   # short name for the coverage line ('Arbitration Amendment 2015')
    act: str
    act_number: str
    commencement: str            # ISO
    commencement_text: str
    sections: str
    override_notice: str
    transition_note: str
    landmarks: List[Landmark] = []
    class_rule: Optional[ClassRule] = None
    issues: List[StatutoryIssue]
    acknowledgements: List[str]  # regexes: the claim already deals with the amendment
    recognised_in: Authority
    governing: Authority
    active: bool = True


SSANGYONG = Authority(case_name="Ssangyong Engineering & Construction Co. Ltd. v. National Highways Authority of India", citation="AIR 2019 SC 5041",
                      url="https://indiankanoon.org/doc/95111828/", bench_metric="Supreme Court of India, Division Bench")
MAYAVTI = Authority(case_name="Mayavati Trading Pvt. Ltd. v. Pradyuat Deb Burman", citation="(2019) 8 SCC 714", url="https://indiankanoon.org/doc/43502055/",
                    bench_metric="Supreme Court of India, Three-Judge Bench")
# Katta Sujatha Reddy v. Siddamsetty Infra Projects (25 August 2022, doc 64833870) is NOT an authority here: it was recalled on review
# (para 52 of the review below). The review itself states the pre-amendment position in its own words (para 32: 'Section 10, before the
# amendment, conferred courts with the discretion to provide a decree for specific performance') and leaves the transition question open.
SIDDAMSETTY_REVIEW = Authority(case_name="Siddamsetty Infra Projects Pvt. Ltd. v. Katta Sujatha Reddy", citation="2024 INSC 861",
                               url="https://indiankanoon.org/doc/35702503/", bench_metric="Supreme Court of India, Three-Judge Bench")

_AWARD = r"\baward|section\s*34\b|\bs\.\s*34\b|set(?:ting)?\s+aside"
_S11 = [r"section\s*11\b", r"\bs\.\s*11\b", r"\b11\s*\(\s*6\s*\)", r"chief\s+justice", r"\bdesignate\b", r"referral\s+(?:court|stage)",
        r"appoint\w*\s+(?:of\s+)?(?:an?\s+|the\s+)?arbitrat"]
_DECIDES = r"\b(?:may|can|could|must|shall|should|is\s+bound\s+to|is\s+entitled\s+to|has\s+to)\s+(?:also\s+)?(?:decide|examine|go\s+into|determine|adjudicate|consider)"

ARBITRATION_2015 = StatutoryOverride(
    key="arbitration-2015", label="Arbitration Amendment 2015",
    act="Arbitration and Conciliation (Amendment) Act, 2015", act_number="Act 3 of 2016", commencement="2015-10-23", commencement_text="23 October 2015",
    sections="Explanations 1 and 2 to Section 34(2)(b), Section 34(2A) and Section 11(6A) of the Arbitration and Conciliation Act, 1996",
    override_notice=("The 2015 Amendment confined 'public policy of India' under Section 34 to fraud or corruption, the fundamental policy of Indian law "
                     "and the most basic notions of morality or justice, without a review on the merits (Explanations 1 and 2); added patent illegality "
                     "appearing on the face of the award as a separate ground for domestic awards only, excluding erroneous application of law and "
                     "re-appreciation of evidence (Section 34(2A)); and confined the Section 11 court to the examination of the existence of an "
                     "arbitration agreement (Section 11(6A)). The expansion of 'public policy' in Saw Pipes and Western Geco has been done away with "
                     "(Ssangyong)."),
    transition_note=("Ssangyong held that the amended Section 34 applies only to Section 34 applications made on or after 23 October 2015; Section 26 of "
                     "the Amendment Act governs arbitrations commenced before that date (BCCI v. Kochi Cricket, (2018) 6 SCC 287). Confirm which "
                     "regime governs your matter."),
    landmarks=[
        Landmark(case_name="Oil and Natural Gas Corporation Ltd. v. Saw Pipes Ltd.", citations=["(2003) 5 SCC 705", "AIR 2003 SC 2629"], ik_doc_ids=["919241"]),
        Landmark(case_name="Oil and Natural Gas Corporation Ltd. v. Western Geco International Ltd.", citations=["(2014) 9 SCC 263", "AIR 2015 SC 363"],
                 ik_doc_ids=["136518863"]),
        Landmark(case_name="SBP & Co. v. Patel Engineering Ltd.", citations=["(2005) 8 SCC 618"], ik_doc_ids=["1641452", "1820512"]),
        Landmark(case_name="National Insurance Co. Ltd. v. Boghara Polyfab Pvt. Ltd.", citations=["(2009) 1 SCC 267", "AIR 2009 SC 170"],
                 ik_doc_ids=["1243245"]),
        # Ssangyong did away with parts of it (para 28: its para 42.1 'is no longer a ground'; Western Geco 'as explained in paragraphs 28 and
        # 29 of Associate Builders' no longer obtains; para 30: perversity no longer 'public policy') and KEPT others: justice or morality 'as
        # would shock the conscience of the Court as understood in Associate Builders', s.28(3) 'amended to bring it in line with' it (the
        # construction of the contract is for the arbitrator unless not a possible one), and its para 42.2 (an award with no reasons).
        Landmark(case_name="Associate Builders v. Delhi Development Authority", citations=["(2015) 3 SCC 49", "AIR 2015 SC 620"],
                 ik_doc_ids=["31621011"],
                 survives=[r"shocks?\s+the\s+conscience", r"most\s+basic\s+notions", r"justice\s+(?:or|and)\s+morality",
                           r"possible\s+(?:view|one|construction|interpretation)", r"construction\s+of\s+the\s+(?:terms\s+of\s+the\s+)?contract",
                           r"\bno\s+reasons\b"]),
    ],
    issues=[
        StatutoryIssue(
            name="the expanded 'public policy' ground under Section 34",
            topic=[r"public\s+policy", r"fundamental\s+policy"], forum=[_AWARD],
            broad=[r"contrary\s+to\s+(?:the\s+)?(?:substantive\s+)?(?:provisions?\s+of\s+(?:the\s+)?)?(?:law|statute)", r"terms\s+of\s+the\s+contract",
                   r"patent(?:ly)?\s+illegal", r"\bwider\b", r"\bbroad(?:er)?\b", r"\bmerits\b", r"judicial\s+approach", r"wednesbury",
                   r"\bperverse\b", r"\birrational\b", r"no\s+reasonable\s+person", r"unfair\s+and\s+unreasonable", r"shocks?\s+the\s+conscience"],
            restrictive=[r"\bonly\s+(?:if|where|when)\b", r"\bnarrow", r"cannot\s+re-?apprecia", r"does\s+not\s+sit\s+in\s+appeal", r"not\s+an?\s+appellate",
                         r"no\s+review\s+on\s+the\s+merits", r"\bno\s+longer\b"],
            note=("This judgment predates the Arbitration and Conciliation (Amendment) Act, 2015 (in force 23 October 2015), which narrowed "
                  "'public policy' under Section 34. Your proposition does not appear to rely on the pre-amendment standard; confirm it states "
                  "the amended law."),
            override=("Explanations 1 and 2 to Section 34(2)(b), inserted by the 2015 Amendment, confine 'public policy of India' to fraud or "
                      "corruption, the fundamental policy of Indian law and the most basic notions of morality or justice, without a review on "
                      "the merits. The expansion of 'public policy' in Saw Pipes and Western Geco (an award contrary to substantive law or the "
                      "terms of the contract, patent illegality as a facet of public policy; the judicial-approach / Wednesbury review) has been "
                      "done away with (Ssangyong, para 12); so has Western Geco 'as explained in paragraphs 28 and 29 of Associate Builders', and "
                      "a decision which is perverse, as understood in paragraphs 31 and 32 of Associate Builders, is no longer a ground under "
                      "'public policy of India' (Ssangyong, paras 23 and 30)."),
            governing=SSANGYONG),
        StatutoryIssue(
            name="patent illegality",
            topic=[r"patent(?:ly)?\s+illegal"],
            broad=[r"international\s+commercial", r"foreign\s+award", r"public\s+policy"],
            restrictive=[r"cannot\s+re-?apprecia", r"not\s+(?:available|a\s+ground)\s+(?:in|for)\s+(?:an?\s+)?international"],
            note=("Patent illegality appearing on the face of the award is now codified, in narrower terms, in Section 34(2A) of the Arbitration and "
                  "Conciliation Act, 1996 (inserted by the 2015 Amendment, in force 23 October 2015) for domestic awards only; it excludes "
                  "erroneous application of law and re-appreciation of evidence. Cite the amended provision alongside this judgment."),
            override=("Section 34(2A), inserted by the 2015 Amendment, makes patent illegality appearing on the face of the award a ground for "
                      "domestic awards only; it is not available for an international commercial arbitration and is no longer a facet of "
                      "'public policy' (Ssangyong). Paragraph 42.1 of Associate Builders, 'a mere contravention of the substantive law of India, "
                      "by itself, is no longer a ground available to set aside an arbitral award' (Ssangyong, para 28)."),
            governing=SSANGYONG),
        StatutoryIssue(
            name="the scope of the Section 11 court",
            topic=[r"accord\s+and\s+satisfaction", r"preliminary\s+(?:issue|question)", r"\bstale\b", r"time[- ]barred", r"live\s+claim",
                   r"no[- ]claims?\s+certificate", r"discharge\s+voucher", r"full\s+and\s+final", r"arbitrab"],
            forum=_S11, broad=[_DECIDES, r"\bdecides?\b", r"\bdetermines?\b"],
            restrictive=[r"\bconfine", r"existence\s+of\s+(?:an?|the)\s+arbitration\s+agreement", r"left\s+to\s+the", r"for\s+the\s+(?:arbitral\s+)?(?:tribunal|arbitrator)",
                         r"prima\s+facie", r"kompetenz", r"\bnot\s+(?:decide|examine|go\s+into)"],
            note=("This judgment predates Section 11(6A) of the Arbitration and Conciliation Act, 1996 (inserted by the 2015 Amendment, in force "
                  "23 October 2015), which confines the Section 11 court to the examination of the existence of an arbitration agreement."),
            override=("Section 11(6A), inserted by the 2015 Amendment, confines the Supreme Court or High Court under Section 11 to the examination "
                      "of the existence of an arbitration agreement, notwithstanding any judgment. The earlier view of SBP & Co. and Boghara "
                      "Polyfab, that the Chief Justice or his designate could also decide preliminary questions such as stale or live claims and "
                      "accord and satisfaction, no longer applies at the Section 11 stage (Mayavti Trading, (2019) 8 SCC 714)."),
            governing=MAYAVTI),
    ],
    acknowledgements=[r"2015\s+amendment", r"amendment\s+act,?\s+2015", r"act\s+(?:no\.?\s*)?3\s+of\s+2016", r"post[- ]amendment", r"\bas\s+amended\b",
                      r"\bunamended\b", r"explanation\s+2", r"34\s*\(\s*2-?a\s*\)", r"11\s*\(\s*6-?a\s*\)", r"ssangyong", r"vidya\s+drolia", r"mayav[a]?ti",
                      r"hrd\s+corp"],
    recognised_in=SSANGYONG, governing=SSANGYONG)

SPECIFIC_RELIEF_2018 = StatutoryOverride(
    key="specific-relief-2018", label="Specific Relief Amendment 2018",
    act="Specific Relief (Amendment) Act, 2018", act_number="Act 18 of 2018", commencement="2018-10-01", commencement_text="1 October 2018",
    sections="Sections 10 and 20 of the Specific Relief Act, 1963 (substituted)",
    override_notice=("The 2018 Amendment substituted Section 10 of the Specific Relief Act, 1963: specific performance of a contract shall be "
                     "enforced by the court, subject to Sections 11(2), 14 and 16, and is no longer a discretionary remedy refused because "
                     "damages are adequate."),
    transition_note=("Katta Sujatha Reddy v. Siddamsetty Infra Projects (Supreme Court, 25 August 2022), which held the substituted Section 10 "
                     "prospective, was recalled on review (Siddamsetty Infra Projects v. Katta Sujatha Reddy, 2024 INSC 861, 8 November 2024); the "
                     "review did not decide whether the amendment reaches contracts made before 1 October 2018. Confirm which regime governs your "
                     "matter."),
    class_rule=ClassRule(decided_before="2018-10-01"),
    issues=[StatutoryIssue(
        name="specific performance as a discretionary remedy",
        topic=[r"specific\s+performance"],
        broad=[r"\bdiscretion", r"damages\s+(?:would\s+be|are|is|being)\s+(?:an?\s+)?adequate", r"adequate\s+(?:relief|remedy|compensation)",
               r"section\s*20\b", r"\bs\.\s*20\b", r"refuse\w*\s+(?:to\s+grant\s+)?specific\s+performance"],
        restrictive=[r"cannot\s+be\s+refused", r"\bno\s+longer\b", r"not\s+(?:a\s+)?discretionary", r"\bmandatory\b", r"must\s+be\s+(?:granted|enforced)",
                     r"shall\s+be\s+enforced"],
        non_triggers=[r"readiness\s+and\s+willingness", r"ready\s+and\s+willing"],
        override=("Section 10 of the Specific Relief Act, 1963, as substituted by the 2018 Amendment, provides that specific performance of a "
                  "contract shall be enforced by the court, subject to Sections 11(2), 14 and 16: it is no longer a discretionary remedy refused "
                  "because damages are adequate."),
        governing=SIDDAMSETTY_REVIEW)],
    acknowledgements=[r"2018\s+amendment", r"amendment\s+act,?\s+2018", r"act\s+(?:no\.?\s*)?18\s+of\s+2018", r"post[- ]amendment", r"\bas\s+amended\b",
                      r"\bunamended\b", r"substituted\s+section\s*10", r"katta\s+sujatha"],
    recognised_in=SIDDAMSETTY_REVIEW, governing=SIDDAMSETTY_REVIEW)

REGISTRY: List[StatutoryOverride] = [ARBITRATION_2015, SPECIFIC_RELIEF_2018]

_RANK = {"bypass": 0, "note": 1, "trigger": 2}


def coverage_labels() -> List[str]:
    """What the registry covers, for the coverage line on every Good Law Status block."""
    return [e.label for e in REGISTRY if e.active]


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def _any(pats: List[str], text: str) -> bool:
    return any(re.search(p, text, re.I) for p in pats)


def matched_landmark(entry: StatutoryOverride, v: Dict[str, Any]) -> Optional[Landmark]:
    """The landmark of this entry the cited judgment is: IndianKanoon id, report citation or BOTH parties (never a short name)."""
    from src.authority_auditor import doc_id
    from src.fuzzy import parties_match
    did = doc_id(v.get("url"))
    cites = {_norm(c) for c in (v.get("citation"), v.get("reporter")) if c}
    for lm in entry.landmarks:
        if (did and did in lm.ik_doc_ids) or (cites & {_norm(c) for c in lm.citations}) or (v.get("case_name") and parties_match(lm.case_name, v["case_name"])):
            return lm
    return None


def match_case(entry: StatutoryOverride, v: Dict[str, Any], tier: Optional[int], decided: str) -> bool:
    """Is the cited judgment one this entry covers? A landmark (`matched_landmark`), or the class rule."""
    if not entry.active:
        return False
    if matched_landmark(entry, v) is not None:
        return True
    rule = entry.class_rule
    return bool(rule and tier is not None and tier >= rule.min_tier and decided and decided < rule.decided_before)


# a sentence ends after a real word ('India.'), never after an abbreviation ('Ltd.', 's.', 'Co.'): those would part a topic from its forum
_SPLIT = re.compile(r"(?<=[a-z]{3}\.)\s+(?=[A-Z])|;\s*(?:and\s+)?|\b[Aa]nd\s+(?:further\s+)?(?:held\s+)?that\b")


def clauses(claim: str) -> List[str]:
    """The claim cut into the propositions it asserts (sentences, ';' and '... and that ...')."""
    return [c.strip(" ,.;") for c in _SPLIT.split(claim or "") if c and len(c.strip(" ,.;")) > 3]


def screen_clause(clause: str, entry: StatutoryOverride, landmark: Optional[Landmark] = None) -> Dict[str, Any]:
    best: Dict[str, Any] = {"result": "bypass", "issue": None, "issues": []}
    if landmark is not None and _any(landmark.survives, clause):
        return best                               # a point of this judgment the amendment left standing (Associate Builders: shock the conscience)
    for issue in entry.issues:
        if not _any(issue.topic, clause) or (issue.forum and not _any(issue.forum, clause)):
            continue
        if _any(issue.restrictive, clause) or _any(issue.non_triggers, clause):
            continue
        result = "trigger" if _any(issue.broad, clause) else ("note" if issue.note else "bypass")
        if _RANK[result] > _RANK[best["result"]]:
            best = {"result": result, "issue": issue, "issues": [issue]}
        elif result == best["result"] == "trigger":
            best["issues"].append(issue)      # one clause can rest on two superseded standards (patent illegality AS public policy)
    return best


def screen(claim: str, entry: StatutoryOverride, landmark: Optional[Landmark] = None) -> Dict[str, Any]:
    """trigger / note / bypass for the claim against one entry, with the clauses that triggered and those that survive."""
    if _any(entry.acknowledgements, claim or ""):
        return {"verdict": "bypass", "triggered": [], "surviving": clauses(claim), "issue": None, "issues": []}
    parts = [(c, screen_clause(c, entry, landmark)) for c in clauses(claim)]
    triggered = [c for c, s in parts if s["result"] == "trigger"]
    verdict = max((s["result"] for _, s in parts), key=_RANK.get, default="bypass")
    issue = next((s["issue"] for _, s in parts if s["result"] == verdict and s["issue"]), None)
    issues = list({id(i): i for _, s in parts if s["result"] == "trigger" for i in s["issues"]}.values())
    return {"verdict": verdict, "triggered": triggered, "surviving": [c for c, s in parts if s["result"] != "trigger"], "issue": issue,
            "issues": issues}
