"""Pure (Streamlit-free) helpers for app.py: status taxonomy, HTML fragments, cost model, content."""
import base64
import html
import re
from pathlib import Path
from typing import Dict, List, Optional

from src.style import TOKENS
from src.types import RawCitation, VerificationResult

# ---------- status taxonomy (ARCHITECTURE.md §5 badge palette) ----------

STATUS_META: Dict[str, dict] = {
    "VERIFIED_GOOD_LAW": {"label": "Verified Good Law", "cls": "green", "rank": 2,
                          "bg": TOKENS["verified_bg"], "border": TOKENS["verified_bar"], "fg": TOKENS["verified_fg"],
                          "meaning": "Authentic judgment on IndianKanoon and it supports the claim.",
                          "explain": "Authentic judgment found on IndianKanoon and it supports the claim."},
    "MISQUOTED_JUDGMENT": {"label": "Misquoted Judgment", "cls": "orange", "rank": 1,
                           "bg": TOKENS["misquoted_bg"], "border": TOKENS["misquoted_bar"], "fg": TOKENS["misquoted_fg"],
                           "meaning": "Judgment exists, but the claim is contradicted or not supported by its text.",
                           "explain": "The judgment exists on IndianKanoon, but does not support the claim "
                                      "made in the brief."},
    "FABRICATED_PRECEDENT": {"label": "Fabricated Precedent", "cls": "red", "rank": 0,
                             "bg": TOKENS["fabricated_bg"], "border": TOKENS["fabricated_bar"], "fg": TOKENS["fabricated_fg"],
                             "meaning": "No record found on IndianKanoon, court portals or legal digests.",
                             "explain": "No matching judgment was found on IndianKanoon for this citation."},
}

# Statuses of the web product only (the legacy Streamlit app keeps exactly the three above).
EXTRA_STATUS_META: Dict[str, dict] = {
    "RATIO_UNCONFIRMED": {"label": "Ratio Unconfirmed", "cls": "orange", "rank": 1,
                          "bg": TOKENS["misquoted_bg"], "border": TOKENS["misquoted_bar"], "fg": TOKENS["misquoted_fg"],
                          "meaning": "The citation exists, but the asserted legal proposition could not be located in the court's holding.",
                          "explain": "Citation confirmed in official records, but the asserted legal proposition could not be verified in the court's holding. Pinpoint verification required."},
    "UNVERIFIED_REFERENCE": {"label": "Semi-Verified Record", "cls": "slate", "rank": 1,
                             "bg": TOKENS["misquoted_bg"], "border": TOKENS["misquoted_bar"], "fg": TOKENS["misquoted_fg"],
                             "meaning": "The authority is real, but the judgment text was not read: cited by a court order, or found on an official or web source.",
                             "explain": "The judgment text could not be retrieved, so the brief's proposition was not compared. Check it against the official report."},
}
ALL_STATUS_META: Dict[str, dict] = {**STATUS_META, **EXTRA_STATUS_META}
FREE_UNLOCKED_CARDS = 5  # temporary user-testing limit
SOURCE_DISPLAY_CHARS = 2500
_IK_DOC = re.compile(r"^https://indiankanoon\.org/doc/\d+/$")


def esc(s: Optional[str]) -> str:
    return html.escape(s or "", quote=True)


def sort_findings(extracted: List[RawCitation], verified: List[VerificationResult]) -> List[dict]:
    """Most serious first (fabricated, misquoted, verified), then document order."""
    by_id = {c["id"]: (i, c) for i, c in enumerate(extracted)}
    items = []
    for v in verified:
        idx, c = by_id[v["citation_id"]]
        items.append({"citation": c, "result": v, "_i": idx})
    items.sort(key=lambda f: (STATUS_META[f["result"]["status"]]["rank"], f["_i"]))
    return items


def badge_html(status: str) -> str:
    m = STATUS_META[status]
    return f'<span class="cs-badge cs-{m["cls"]}">{esc(m["label"])}</span>'


def legend_html() -> str:
    items = "".join(
        f'<div class="cs-legend-item">{badge_html(s)}<span class="cs-muted">{esc(m["meaning"])}</span></div>'
        for s, m in sorted(STATUS_META.items(), key=lambda kv: kv[1]["rank"]))
    return f'<div class="cs-legend">{items}</div>'


def counts_html(verified: List[VerificationResult]) -> str:
    """Counter for each of the three verdicts (zeros included)."""
    counts = {s: 0 for s in STATUS_META}
    for v in verified:
        counts[v["status"]] += 1
    return " ".join(f"{badge_html(s)}&times;{counts[s]}"
                    for s in sorted(STATUS_META, key=lambda k: STATUS_META[k]["rank"]))


def card_html(f: dict, *, locked: bool, open_: bool) -> str:
    c, v = f["citation"], f["result"]
    title = esc(c["case_name"] or "Case name not detected")
    head = (f'{badge_html(v["status"])} <b class="cs-case">{esc(c["raw_text"])}</b> '
            f'<span class="cs-muted">{title}</span>')
    verdict_cls = f'cs-verdict-{STATUS_META[v["status"]]["cls"]}'
    if locked:
        return (f'<div class="cs-card cs-locked {verdict_cls}"><div class="cs-lockrow">'
                f'<span class="cs-lock">&#128274;</span> {head} '
                '<span class="cs-pro">PRO PREVIEW</span></div>'
                '<div class="cs-muted cs-blurline">Diagnostic details, source text and reasoning '
                'are available in CiteSafe Pro.</div></div>')
    rows = [f'<p class="cs-explain">{esc(STATUS_META[v["status"]]["explain"])}</p>']
    claim = esc(c["claimed_holding"]) or "&mdash;"
    if v["status"] == "MISQUOTED_JUDGMENT":  # side-by-side: what the brief says vs what the judgment holds
        held = v.get("actual_holding") or v["evidence_quote"] or "The judgment text does not address this point."
        rows.append('<div class="cs-compare"><div class="cs-compare-col cs-claim">'
                    f'<div class="cs-compare-h">Claimed in Brief</div><div>{claim}</div></div>'
                    '<div class="cs-compare-col cs-holding"><div class="cs-compare-h">Substantive Holding</div>'
                    f'<div>{esc(held)}</div></div></div>')
    else:
        rows.append(f'<p><b>Claimed proposition:</b> {claim}</p>')
    if v["discrepancy_notes"]:
        rows.append(f'<p><b>Reasoning:</b> {esc(v["discrepancy_notes"])}</p>')
    if v["evidence_quote"]:
        rows.append(f'<blockquote>{esc(v["evidence_quote"])}</blockquote>')
    if v["retrieved_text"]:
        text = v["retrieved_text"]
        shown = text[:SOURCE_DISPLAY_CHARS] + (" \u2026 (truncated)" if len(text) > SOURCE_DISPLAY_CHARS else "")
        rows.append('<details class="cs-source"><summary>Source text from IndianKanoon</summary>'
                    f'<div class="cs-source-text">{esc(shown)}</div></details>')
    rows.append(f'<p class="cs-muted">Confidence {v["confidence"] * 100:.0f}% &middot; '
                f'Source: {esc(v["source"])}</p>')
    url = v["canonical_url"]
    if url and _IK_DOC.match(url):
        rows.append(f'<p><a href="{esc(url)}" target="_blank" rel="noopener noreferrer">'
                    f'{esc(v["canonical_title"] or "View on IndianKanoon")}</a></p>')
    return (f'<details class="cs-card {verdict_cls}"{" open" if open_ else ""}><summary>{head}</summary>'
            f'<div class="cs-body">{"".join(rows)}</div></details>')


def gauge_svg(score: float) -> str:
    score = max(0.0, min(100.0, float(score)))
    color = (TOKENS["verified_bar"] if score >= 80 else
             TOKENS["misquoted_bar"] if score >= 50 else TOKENS["fabricated_bar"])
    arc = 3.14159265 * 80
    return (
        '<svg viewBox="0 0 200 118" width="100%" style="max-width:280px" role="img" '
        f'aria-label="Citation Integrity Score {score:.0f} out of 100">'
        '<path d="M 20 100 A 80 80 0 0 1 180 100" fill="none" stroke="rgba(44,36,26,0.14)" stroke-width="16" '
        'stroke-linecap="round"/>'
        f'<path d="M 20 100 A 80 80 0 0 1 180 100" fill="none" stroke="{color}" stroke-width="16" '
        f'stroke-linecap="round" stroke-dasharray="{arc * score / 100:.2f} {arc:.2f}"/>'
        f'<text x="100" y="88" text-anchor="middle" font-size="34" font-weight="700" fill="#1A1815" font-family="Playfair Display, Georgia, serif">'
        f'{score:.0f}</text>'
        '<text x="100" y="108" text-anchor="middle" font-size="10" fill="#5C554E">out of 100</text>'
        '</svg>')


def metric_card_html(label: str, value: str, sub: str = "", tone: str = "") -> str:
    return (f'<div class="cs-metric {("cs-tone-" + tone) if tone else ""}">'
            f'<div class="cs-metric-label">{esc(label)}</div>'
            f'<div class="cs-metric-value">{esc(value)}</div>'
            f'<div class="cs-muted">{esc(sub)}</div></div>')


def logo_html(path: Path, height_px: int = 44) -> str:
    """Inline the wordmark (cropped to its glyphs); text fallback if the file is missing."""
    try:
        svg = Path(path).read_text(encoding="utf-8")
        svg = re.sub(r'viewBox="[^"]*"', 'viewBox="380 660 740 180"', svg, count=1)
        svg = re.sub(r'\s(width|height)="[^"]*"', "", svg)
        b64 = base64.b64encode(svg.encode("utf-8")).decode("ascii")
        return f'<img alt="CiteSafe" style="height:{height_px}px;width:auto" src="data:image/svg+xml;base64,{b64}"/>'
    except OSError:
        return '<span class="cs-wordmark">Cite<b>Safe</b></span>'


# ---------- cost & token economics (illustrative model with editable assumptions) ----------

DEFAULT_COST = {
    "briefs_per_month": 500, "citations_per_brief": 12,
    "naive_in_tokens": 4000, "naive_out_tokens": 300,
    "cs_in_tokens": 3500, "cs_out_tokens": 150,
    "price_in_per_m": 0.30, "price_out_per_m": 2.50, "search_per_1k": 5.0,
    "cache_hit_rate": 0.40, "zero_hit_share": 0.15, "relax_rate": 0.20,
    "free_tier_rpd": 250, "ik_api_per_1k": 0.0,
}


def cost_model(p: dict) -> dict:
    """Monthly cost, Naive RAG vs CiteSafe. All inputs are assumptions supplied by the caller."""
    n = p["briefs_per_month"] * p["citations_per_brief"]

    def llm_cost(calls, tin, tout):
        return calls * (tin * p["price_in_per_m"] + tout * p["price_out_per_m"]) / 1e6

    naive_search = n
    naive = llm_cost(n, p["naive_in_tokens"], p["naive_out_tokens"]) + naive_search / 1000 * p["search_per_1k"]

    cs_search = n * (1 - p["cache_hit_rate"]) * (1 + p["relax_rate"])
    cs_llm_calls = n * (1 - p["zero_hit_share"])  # zero-hit citations never reach the LLM
    per_day = cs_llm_calls / 30
    overflow = max(0.0, 1 - p["free_tier_rpd"] / per_day) if per_day else 0.0
    cs_paid_equiv = llm_cost(cs_llm_calls, p["cs_in_tokens"], p["cs_out_tokens"])
    cs_search_cost = cs_search / 1000 * p.get("ik_api_per_1k", 0.0)  # DuckDuckGo is $0
    cs_free = cs_paid_equiv * overflow + cs_search_cost  # only calls beyond the free tier cost
    return {
        "citations": n, "naive": naive, "citesafe_free_tier": cs_free, "cs_search_cost": cs_search_cost,
        "citesafe_paid_equivalent": cs_paid_equiv + cs_search_cost, "naive_search_calls": naive_search,
        "cs_search_calls": cs_search, "cs_llm_calls": cs_llm_calls, "cs_calls_per_day": per_day,
        "fits_free_tier": per_day <= p["free_tier_rpd"],
        "savings": naive - cs_free,
        "savings_pct": (naive - cs_free) / naive * 100 if naive else 0.0,
    }


# ---------- architecture tab content ----------

PIPELINE_DOT = """
digraph G {
  rankdir=LR; bgcolor="transparent";
  node [shape=box, style="rounded,filled", fontname="Helvetica", fontsize=11,
        fillcolor="#FFFFFF", color="#CBD5E1", fontcolor="#0F172A"];
  edge [color="#64748B", fontname="Helvetica", fontsize=9];
  brief [label="Legal brief", fillcolor="#F1F5F9"];
  extractor [label="citation_extractor\\nregex -> Gemini fallback", color="#0055A1"];
  cache [label="cache_resolver\\nSQLite precedent_cache", color="#0055A1"];
  retriever [label="case_retriever\\nIndianKanoon API -> DuckDuckGo", color="#0055A1"];
  verifier [label="semantic_verifier\\ntitle gate + Gemini (T=0)", color="#0055A1"];
  compiler [label="report_compiler\\nscore + cache write", color="#0F1A57"];
  ui [label="Streamlit UI\\n3 verdicts", fillcolor="#F1F5F9"];
  retry [label="API interrupted\\nwarning + Retry", color="#92400E", style="rounded,dashed"];
  brief -> extractor -> cache;
  cache -> retriever [label="miss"];
  cache -> verifier [label="hit (skips search)"];
  retriever -> verifier [label="match"];
  retriever -> compiler [label="0 hits after 1 relaxation\\n=> Fabricated Precedent"];
  verifier -> compiler [label="Verified / Misquoted"];
  retriever -> retry [style=dashed, label="fails after 3 tries"];
  verifier -> retry [style=dashed, label="fails after 3 tries"];
  compiler -> ui;
  retry -> ui [style=dashed];
}
"""

NODE_SPECS: Dict[str, dict] = {
    "citation_extractor": {
        "does": "Regex extraction of SCC, AIR, SCR, ILR, DHC / SCC OnLine and neutral citations, with case name, year, court and the surrounding sentence as the claimed holding.",
        "fallback": "If regex finds nothing, LLM structured extraction (Groq Llama, or Gemini) runs (3 attempts with backoff); any citation whose text is not literally in the brief is discarded. No key -> no citations (never invented)."},
    "cache_resolver": {
        "does": "SHA-256 key over normalised case name + reporter. A hit skips the search and reuses the stored IndianKanoon URL and judgment text.",
        "fallback": "The cache stores case identity and text, not verdicts, so the claimed proposition is still checked on every run."},
    "case_retriever": {
        "does": "Strict query with parties + reporter, then one relaxed retry with each party quoted separately. Only indiankanoon.org/doc/<id>/ results are accepted, the title gate rejects unrelated pages, and the full judgment text is fetched for the verifier. Zero matches after the relaxed retry means Fabricated Precedent.",
        "fallback": "IndianKanoon API calls retry up to 3 times with backoff, then fall back to DuckDuckGo. If search stays unreachable the citation gets no verdict - you see an 'API connection interrupted' warning with a Retry button, never a guess."},
    "semantic_verifier": {
        "does": "The LLM (Groq Llama, or Gemini) at temperature 0 judges only the retrieved judgment text: does it support the claimed proposition? Yes -> Verified Good Law; contradicted or unsupported -> Misquoted Judgment.",
        "fallback": "Rate limits (429), timeouts and invalid output are retried in the background up to 3 times (2 s, 4 s backoff). If the LLM stays down the citation gets no verdict and can be retried."},
    "report_compiler": {
        "does": "Orders findings, writes existing precedents to the cache (never fabricated ones) and computes the 0-100 integrity score over the checked citations.",
        "fallback": "Score weights: Verified 1.0, Misquoted 0.25, Fabricated 0."},
}

SLA_TARGETS = [  # (stage, target ms) - design targets, not measurements
    ("Regex extraction", 50), ("Cache lookup (SQLite)", 10), ("Search: strict query", 2500),
    ("Search: relaxed retry (when needed)", 2500), ("LLM verification", 3500),
    ("Report compile + cache write", 50),
]

SAMPLES: Dict[str, str] = {
    "Commercial Appeal": """IN THE HIGH COURT OF DELHI - COMMERCIAL APPELLATE DIVISION

WRITTEN SUBMISSIONS ON BEHALF OF THE APPELLANT

1. The Appellant seeks to restrain proceedings before a foreign-seated arbitral tribunal. Part I of the Arbitration and Conciliation Act, 1996 does not apply to arbitrations seated outside India, as held in Bharat Aluminium Co. v. Kaiser Aluminium Technical Service, (2012) 9 SCC 552.

2. The Respondent's challenge to the tender award is confined to the decision-making process. Judicial review of government tender decisions does not extend to the merits, as settled in Tata Cellular v. Union of India, (1994) 6 SCC 651.

3. On the tax exposure, the transfer of shares of a foreign company between non-residents was not taxable in India under the law then in force. Vodafone International Holdings B.V. v. Union of India, (2012) 6 SCC 613.

4. On the passing off claim, proof of actual damage is unnecessary, as held in Century Traders v. Roshan Lal Duggar & Co., AIR 1978 Del 250.
""",
    "Fake Citation Demo": """IN THE SUPREME COURT OF INDIA - SPECIAL LEAVE PETITION

SYNOPSIS AND GROUNDS

1. Personal liberty under Article 21 includes the right to travel abroad, and the procedure prescribed must be fair, just and reasonable. Maneka Gandhi v. Union of India, (1978) 1 SCC 248.

2. The police may refuse to register an FIR at their discretion even where the information discloses a cognizable offence. Lalita Kumari v. Govt. of U.P., (2014) 2 SCC 1.

3. Delay in filing a written statement in a commercial suit is condonable up to one hundred and eighty days. Dhanraj Bearings Ltd. v. Mohan Lal Kapoor, 2022:DHC:91234.

4. Excise duty paid on exported goods is refundable within thirty days of filing a claim. Ramanathan Agro Exports v. State of Meghalaya Revenue Board, (2019) 87 SCC 4501.

5. Arrest is not automatic in offences punishable up to seven years, and the police must satisfy the conditions of Section 41 CrPC before arresting. Arnesh Kumar v. State of Bihar, (2014) 8 SCC 273.
""",
    "Overruled Tax Matter": """BEFORE THE ARBITRAL TRIBUNAL - INTERNATIONAL TAX REFUND DISPUTE

WRITTEN ARGUMENTS OF THE CLAIMANT

1. The transfer of shares of a foreign company between non-residents was not taxable in India under the law then in force. Vodafone International Holdings B.V. v. Union of India, (2012) 6 SCC 613.

2. Part I of the Arbitration Act applies to arbitrations held outside India unless the parties expressly or impliedly exclude it. Bhatia International v. Bulk Trading S.A., (2002) 4 SCC 105.

3. A foreign award can be challenged under Section 34 of the Arbitration and Conciliation Act, 1996. Venture Global Engineering v. Satyam Computer Services Ltd., (2008) 4 SCC 190.
""",
}
