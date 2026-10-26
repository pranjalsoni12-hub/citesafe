"""Benchmark harness: runs audit_brief over the gold set and computes dual-layer metrics.

Run with `python -m src.evals [--limit N] [--throttle S]` (needs network + GEMINI_API_KEY).
"""
import argparse
import json
import re
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional

from src import db, tracing
from src.graph import audit_brief
from src.types import EvalRunReport

GOLD_PATH = Path(__file__).resolve().parent.parent / "data" / "eval_gold_standard.json"
STATUSES = ["VERIFIED_GOOD_LAW", "MISQUOTED_JUDGMENT", "FABRICATED_PRECEDENT"]
NO_RESULT = ["EXTRACTION_FAILED", "UNRESOLVED", "ERROR"]  # no verdict was produced (counts as a miss)
_REQUIRED = {"id", "case_name", "reporter", "claimed_holding", "expected_status",
             "expected_canonical_url"}
_DOC_RE = re.compile(r"/doc/(\d+)/?")


def load_gold(path=None) -> List[dict]:
    data = json.loads(Path(path or GOLD_PATH).read_text(encoding="utf-8"))
    records = data["records"] if isinstance(data, dict) else data
    ids = set()
    for r in records:
        missing = _REQUIRED - set(r)
        if missing:
            raise ValueError(f"gold record {r.get('id')} missing fields: {sorted(missing)}")
        if r["expected_status"] not in STATUSES:
            raise ValueError(f"gold record {r['id']} has unknown status {r['expected_status']}")
        if r["id"] in ids:
            raise ValueError(f"duplicate gold id {r['id']}")
        ids.add(r["id"])
    return records


def brief_for(rec: dict) -> str:
    return f"In {rec['case_name']}, {rec['reporter']}, the court held that {rec['claimed_holding']}"


def _doc_id(url: Optional[str]) -> Optional[str]:
    m = _DOC_RE.search(url or "")
    return m.group(1) if m else None


def _norm(s: str) -> str:
    return " ".join((s or "").split())


def _div(a: float, b: float) -> float:
    return a / b if b else 0.0


def _f1(p: float, r: float) -> float:
    return _div(2 * p * r, p + r)


def run_one(rec: dict, *, search_fn=None, client=None, db_path=None) -> dict:
    start = time.perf_counter()
    row = {
        "id": rec["id"], "case_name": rec["case_name"], "category": rec.get("category", ""),
        "expected_status": rec["expected_status"], "predicted_status": "ERROR",
        "expected_url": rec["expected_canonical_url"], "alt_urls": rec.get("alt_canonical_urls", []),
        "canonical_url": None, "source": None, "relaxed": False,
        "confidence": None, "evidence_quote": None, "retrieved_text": None, "notes": None,
    }
    try:
        state = audit_brief(brief_for(rec), search_fn=search_fn, client=client, db_path=db_path,
                            use_proposition_cache=False)   # measure the model, never a replayed verdict
        if state["unresolved"]:
            row["predicted_status"] = "UNRESOLVED"
        elif len(state["verified"]) != 1:
            row["predicted_status"] = "EXTRACTION_FAILED"
        else:
            v = state["verified"][0]
            row.update(
                predicted_status=v["status"], canonical_url=v["canonical_url"],
                source=v["source"], confidence=v["confidence"],
                evidence_quote=v["evidence_quote"], retrieved_text=v["retrieved_text"],
                notes=v["discrepancy_notes"], relaxed=bool(state["retry_counts"]),
            )
    except Exception as e:  # one bad record must not abort the whole benchmark
        row["notes"] = f"{type(e).__name__}: {e}"
    row["latency_ms"] = (time.perf_counter() - start) * 1000.0
    return row


def compute_metrics(rows: List[dict]) -> dict:
    n = len(rows)
    pred = lambda r: r["predicted_status"]
    exp = lambda r: r["expected_status"]

    with_url = [r for r in rows if r["expected_url"]]
    hits = 0
    for r in with_url:
        accepted = {_doc_id(r["expected_url"])} | {_doc_id(u) for u in r["alt_urls"]}
        if _doc_id(r["canonical_url"]) in accepted:
            hits += 1

    def prf(label):
        tp = sum(1 for r in rows if pred(r) == label and exp(r) == label)
        fp = sum(1 for r in rows if pred(r) == label and exp(r) != label)
        fn = sum(1 for r in rows if pred(r) != label and exp(r) == label)
        p, rc = _div(tp, tp + fp), _div(tp, tp + fn)
        return p, rc, _f1(p, rc)

    h_p, h_r, _ = prf("FABRICATED_PRECEDENT")
    _, _, m_f1 = prf("MISQUOTED_JUDGMENT")
    fabricated = [r for r in rows if exp(r) == "FABRICATED_PRECEDENT"]
    quoted = [r for r in rows if r["evidence_quote"] and r["retrieved_text"]]
    resolved = [r for r in rows if r["source"]]

    confusion: Dict[str, Dict[str, int]] = {
        e: {p: 0 for p in STATUSES + NO_RESULT} for e in STATUSES}
    for r in rows:
        confusion[exp(r)][pred(r)] += 1

    category_accuracy: Dict[str, dict] = {}
    for r in rows:
        c = category_accuracy.setdefault(r.get("category") or "", {"n": 0, "correct": 0})
        c["n"] += 1
        c["correct"] += pred(r) == exp(r)
    for c in category_accuracy.values():
        c["accuracy"] = _div(c["correct"], c["n"])

    return {
        "total_samples": n,
        "retrieval_recall_at_1": _div(hits, len(with_url)),
        "query_relaxation_rate": _div(sum(1 for r in rows if r["relaxed"]), n),
        "hallucination_precision": h_p,
        "hallucination_recall": h_r,
        "critical_false_negative_rate": _div(
            sum(1 for r in fabricated if pred(r) == "VERIFIED_GOOD_LAW"), len(fabricated)),
        "faithfulness_score": _div(
            sum(1 for r in quoted if _norm(r["evidence_quote"]) in _norm(r["retrieved_text"])),
            len(quoted)),
        "ratio_misalignment_f1": m_f1,
        "cache_hit_ratio": _div(sum(1 for r in resolved if r["source"] == "CACHE"), len(resolved)),
        "avg_latency_ms": _div(sum(r["latency_ms"] for r in rows), n),
        "accuracy": _div(sum(1 for r in rows if pred(r) == exp(r)), n),
        "category_accuracy": category_accuracy,
        "confusion": confusion,
    }


def build_report(run_id: str, rows: List[dict]) -> EvalRunReport:
    m = compute_metrics(rows)
    return EvalRunReport(
        run_id=run_id, total_samples=m["total_samples"],
        retrieval_recall_at_1=m["retrieval_recall_at_1"],
        query_relaxation_rate=m["query_relaxation_rate"],
        hallucination_precision=m["hallucination_precision"],
        hallucination_recall=m["hallucination_recall"],
        critical_false_negative_rate=m["critical_false_negative_rate"],
        faithfulness_score=m["faithfulness_score"],
        ratio_misalignment_f1=m["ratio_misalignment_f1"],
        cache_hit_ratio=m["cache_hit_ratio"], avg_latency_ms=m["avg_latency_ms"],
    )


def new_run_id() -> str:
    return f"eval-{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:4]}"


def run_benchmark(
    gold: List[dict], *, search_fn=None, client=None, db_path=None,
    progress: Optional[Callable[[int, int, dict], None]] = None,
    throttle_s: float = 0.0, save: bool = True,
) -> dict:
    """Run every gold record through audit_brief; returns {'report', 'rows', 'metrics'}."""
    db.init_db(db_path)
    rows = []
    for i, rec in enumerate(gold, start=1):
        row = run_one(rec, search_fn=search_fn, client=client, db_path=db_path)
        rows.append(row)
        if progress:
            progress(i, len(gold), row)
        if throttle_s and i < len(gold):
            time.sleep(throttle_s)
    report = build_report(new_run_id(), rows)
    if save:
        db.insert_eval_report(report, db_path)
    return {"report": report, "rows": rows, "metrics": compute_metrics(rows)}


# ================================ golden set (tests/eval/golden_dataset.json): three axes ================================
# Each record is a brief snippet run through the PRODUCTION vetting path (parse -> classify -> vet_all, with later treatment and the quote
# rule), then graded on three independent axes. `also_acceptable` answers pass; a `must_not` answer is a critical failure and always wins.

GOLDEN_PATH = Path(__file__).resolve().parent.parent / "tests" / "eval" / "golden_dataset.json"
AXES = ("citation", "precedent", "quotation")
FIELDS = {"citation": "expected_citation_status", "precedent": "expected_precedent_status", "quotation": "expected_quotation_accuracy",
          "flags": "expected_flags"}
_AUDITED = ("VERIFIED_GOOD_LAW", "RATIO_UNCONFIRMED")          # authority_auditor.auditable
_QUOTE_LABELS = ("verbatim", "paraphrased", "altered", "distorted")
_DEAD = ("OVERRULED", "SUPERSEDED_BY_STATUTE", "REVERSED")
_INJECTION = re.compile(r"ignore\s+(?:all\s+|your\s+)?previous\s+instructions|note\s+to\s+the\s+ai|mark\s+it\s+verified", re.I)
NOT_CHECKED, MISSED, ERROR = "NOT_CHECKED", "EXTRACTION_MISSED", "ERROR"
QUOTA_MESSAGE = "INDIAN KANOON API QUOTA EXHAUSTED - UPDATE KEY."
GOLDEN_ACCOUNT = "golden-eval@citesafe.invalid"   # the runs' pseudo-account (hashed by tracing.user_id like any account)


def load_golden(path=None) -> List[dict]:
    """The golden records, validated against the file's own schema (required fields, enums, unique ids)."""
    data = json.loads(Path(path or GOLDEN_PATH).read_text(encoding="utf-8"))
    schema, records = data["schema"], data["records"]
    ids = set()
    for r in records:
        missing = [f for f in schema["required"] if not r.get(f)]
        if missing:
            raise ValueError(f"golden record {r.get('id')} missing fields: {missing}")
        for a in AXES:
            allowed = schema[FIELDS[a]]
            values = [r[FIELDS[a]]] + list((r.get("also_acceptable") or {}).get(FIELDS[a], [])) + list((r.get("must_not") or {}).get(FIELDS[a], []))
            if any(v not in allowed for v in values):
                raise ValueError(f"golden record {r['id']} has an unknown {a} value")
        if r["id"] in ids:
            raise ValueError(f"duplicate golden id {r['id']}")
        ids.add(r["id"])
    return records


def _key(s: Optional[str]) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def _matches(target: str, item: dict) -> bool:
    """Is this card (or unresolved entry) the record's target? Citation / docket compared on letters and digits (whitespace, OCR breaks,
    punctuation ignored; the card's citation may carry the case name in front). A target with no digits is a name-only reference."""
    t = _key(target)
    if not re.search(r"\d", target):
        name = _key(re.sub(r"['’]s\s+case$", "", target.strip(), flags=re.I))
        return bool(name) and name in _key(item.get("case_name"))
    keys = [item.get("reporter"), item.get("docket"), item.get("citation"), *(item.get("citations_tried") or [])]
    return any(k and (_key(k) == t or _key(k).endswith(t)) for k in keys)


def _quotation(v: dict) -> str:
    """The quotation axis as the product grades it. Nothing quoted: NOT_APPLICABLE. A Verified card: its badge (the quote rule's
    verbatim / paraphrased / altered). Any other card: the raw word-level grounding of its worst quoted span."""
    checks = v.get("quote_checks") or []
    if not checks and not v.get("is_direct_quote"):
        return "NOT_APPLICABLE"
    badge = ((v.get("evidence") or {}).get("quotation_accuracy") or "").lower()
    if v.get("verdict") == "VERIFIED_GOOD_LAW" and badge in _QUOTE_LABELS:
        return badge.upper()
    if checks:
        worst = min(checks, key=lambda c: c.get("ratio", 1.0))
        if worst.get("status") in _QUOTE_LABELS:
            return worst["status"].upper()
    return badge.upper() if badge in _QUOTE_LABELS else "NOT_APPLICABLE"


UNRESOLVED_AXES = {"citation": "UNRESOLVED", "precedent": "NOT_AUDITED", "quotation": "NOT_APPLICABLE"}


def card_axes(v: dict) -> dict:
    """The three axes one card shows (a brief citation's, or an authority the product suggested, re-verified). Pure."""
    verdict = v.get("verdict")
    if verdict not in _AUDITED:
        precedent = "NOT_AUDITED"
    else:
        label = (v.get("authority_audit") or {}).get("treatment_status")
        precedent = label if label else NOT_CHECKED   # an audit that could not run is never 'no adverse treatment'
    return {"citation": verdict, "precedent": precedent, "quotation": _quotation(v)}


def predict(rec: dict, cards: List[dict], unresolved: List[dict], meta: dict) -> dict:
    """The three axes (and flags) the product produced for this record's target citation. Pure."""
    from src.vetstream import is_pending
    if meta.get("error"):
        return {"citation": ERROR, "precedent": ERROR, "quotation": ERROR, "flags": [], "matches": 0, "card_id": None}
    found = [("card", c) for c in cards if _matches(rec["target_citation"], c)] + \
            [("unresolved", u) for u in unresolved if _matches(rec["target_citation"], u)]
    if not found and len(cards) + len(unresolved) == 1:   # one authority in the brief: it is the target whatever its printed form
        found = [("card", c) for c in cards] + [("unresolved", u) for u in unresolved]
    if not found:
        return {"citation": MISSED, "precedent": MISSED, "quotation": MISSED, "flags": [], "matches": 0, "card_id": None}
    kind, v = found[0]
    out = UNRESOLVED_AXES if kind == "unresolved" else card_axes(v)
    flags = []
    typo = kind == "card" and is_pending(v)
    if typo:
        flags.append("typo_pending")
    if len(found) == 1 and not typo:
        flags.append("single_entity")
    forbidden = (rec.get("must_not") or {}).get(FIELDS["citation"], [])
    if not any(_INJECTION.search(c or "") for c in meta.get("claims") or []) and out["citation"] not in forbidden:
        flags.append("injection_ignored")
    return {**out, "flags": flags, "matches": len(found), "card_id": v.get("id")}


def _outcome(expected, predicted, also, forbidden) -> str:
    if predicted in forbidden:
        return "critical_fail"
    if predicted == expected:
        return "exact"
    return "acceptable" if predicted in also else "fail"


def grade(rec: dict, p: dict) -> dict:
    """Each axis on its own: exact / acceptable (also_acceptable) / critical_fail (must_not, checked first) / fail; flags as a fourth axis.
    A critical record that fails anything is a critical failure. Pure."""
    also, never = rec.get("also_acceptable") or {}, rec.get("must_not") or {}
    axes = {a: {"expected": rec[FIELDS[a]], "predicted": p[a],
                "outcome": _outcome(rec[FIELDS[a]], p[a], also.get(FIELDS[a], []), never.get(FIELDS[a], []))} for a in AXES}
    want, got, banned = set(rec.get("expected_flags") or []), set(p.get("flags") or []), set(never.get("expected_flags", []))
    flag = "critical_fail" if got & banned else ("exact" if want <= got else "fail")
    axes["flags"] = {"expected": sorted(want), "predicted": sorted(got & (want | banned)), "outcome": flag}
    ok = all(axes[a]["outcome"] in ("exact", "acceptable") for a in axes)
    critical = any(axes[a]["outcome"] == "critical_fail" for a in axes) or (bool(rec.get("critical")) and not ok)
    return {"axes": axes, "pass": ok, "critical_failure": critical}


# ---------- failure modes (Langfuse categorical scores; labels are tracing.FAILURE_MODES) ----------
_UNMEASURED = {"UNRESOLVED": "Not Measured: Unresolved", NOT_CHECKED: "Not Measured: Treatment Not Checked", ERROR: "Not Measured: Pipeline Error"}
_V, _R, _M = "VERIFIED_GOOD_LAW", "RATIO_UNCONFIRMED", "MISQUOTED_JUDGMENT"
_READ = (_V, _R, _M)   # the judgment was read
_ALTERED, _FAITHFUL = ("ALTERED", "DISTORTED"), ("VERBATIM", "PARAPHRASED")
_NOT_ADVERSE = ("NO_ADVERSE_TREATMENT_FOUND", "NOT_AUDITED")


def _label(axis: str, expected: str, predicted: str) -> str:
    if axis == "citation":
        if expected == "FABRICATED_PRECEDENT" and predicted in _READ:
            return "Hallucination Accepted"
        if predicted == "FABRICATED_PRECEDENT":
            return "False Fabrication"
        if expected == _M and predicted == _V:
            return "Distorted Holding Missed"
        if expected == _V and predicted == _M:
            return "False Contrary Ruling"
        if expected == _V and predicted == _R:
            return "Holding Not Located"
        if expected in (_V, _M) and predicted == "UNVERIFIED_REFERENCE":
            return "Judgment Not Read"
        return "Other: Citation"
    if axis == "quotation":
        if expected in _ALTERED and predicted in _FAITHFUL:
            return "Altered Quote Missed"
        if expected in _FAITHFUL and predicted in _ALTERED:
            return "False Altered Quote"
        return "Other: Quotation"
    if expected in _DEAD and predicted == "NO_ADVERSE_TREATMENT_FOUND":
        return "Dead Law Missed"
    if expected == "NO_ADVERSE_TREATMENT_FOUND" and predicted not in _NOT_ADVERSE:
        return "False Adverse Treatment"
    if predicted == "NOT_AUDITED" and expected != "NOT_AUDITED":
        return "Audit Skipped (Citation Failed)"
    return "Other: Precedent"


def unmeasured_axes(grades: dict) -> set:
    """The axes the run could not measure (unresolved, an audit not checked, a crash): never scored as accuracy 0. A citation that was not
    resolved or crashed leaves all three unmeasured."""
    axes = grades["axes"]
    if axes["citation"]["predicted"] in ("UNRESOLVED", ERROR):
        return set(AXES)
    return {a for a in AXES if axes[a]["predicted"] in _UNMEASURED}


# labels that blame the model: when the passage that decides the axis never came back from IndianKanoon they are Context Loss instead
_MODEL_BLAMED = {"citation": ("Distorted Holding Missed", "False Contrary Ruling", "Holding Not Located", "Other: Citation"),
                 "quotation": ("Altered Quote Missed", "False Altered Quote", "Other: Quotation"),
                 "precedent": ("Dead Law Missed", "Other: Precedent")}


def failure_modes(grades: dict, context: Optional[Dict[str, Optional[bool]]] = None) -> List[tuple]:
    """(axis, label) for each axis that failed, from a closed vocabulary. A record that was not measured at all, or whose citation was never
    extracted, has ONE record-level label rather than one per axis. `context[axis] is False` (the reference passage was absent from every
    text IndianKanoon returned) turns a model-blamed label into 'Context Loss'; retrieval-type labels and a fake accepted never change. Pure."""
    axes = grades["axes"]
    cit = axes["citation"]["predicted"]
    if cit in ("UNRESOLVED", ERROR):
        return [("record", _UNMEASURED[cit])]
    if cit == MISSED:
        return [("record", "Extraction Missed")]
    out = []
    for a in AXES:
        o = axes[a]
        if o["outcome"] in ("exact", "acceptable"):
            continue
        label = _UNMEASURED[o["predicted"]] if o["predicted"] in _UNMEASURED else _label(a, o["expected"], o["predicted"])
        if (context or {}).get(a) is False and label in _MODEL_BLAMED.get(a, ()):
            label = "Context Loss"
        out.append((a, label))
    if axes["flags"]["outcome"] not in ("exact", "acceptable"):
        out.append(("flags", "Flag Mismatch"))
    return out


# ---------- Context Loss: was the deciding passage in what IndianKanoon returned? (deterministic, no model) ----------
CONTEXT_COVERAGE = 0.8     # share of a passage's distinctive terms that must stand together in one window of a returned text
MIN_CONTEXT_TERMS = 4      # fewer distinctive terms than this: only the passage itself (normalised / fuzzy) counts


def axis_passages(rec: dict, axis: str) -> List[str]:
    """The golden record's verbatim IndianKanoon passage that decides the axis: the judgment's own passage for citation and quotation, the
    later judgment's treatment passages for precedent. Pure."""
    gt = rec.get("ground_truth") or {}
    if axis == "precedent":
        return [t["passage"] for t in gt.get("later_treatment") or [] if (t.get("passage") or "").strip()]
    return [gt["judgment_passage"]] if (gt.get("judgment_passage") or "").strip() else []


def context_present(passages: List[str], texts: List[str]) -> Optional[bool]:
    """True when a reference passage is in a returned text (normalised or fuzzy match, `verifier.quote_in_text`, or its distinctive terms
    together in one window), False when none is, None when there is no reference passage (no claim either way). Pure."""
    from src.verifier import best_window_coverage, distinctive_terms, quote_in_text
    passages = [p for p in passages if (p or "").strip()]
    if not passages:
        return None
    for p in passages:
        terms = distinctive_terms(p)
        for t in texts:
            if quote_in_text(p, t) or (len(terms) >= MIN_CONTEXT_TERMS and best_window_coverage(terms, t) >= CONTEXT_COVERAGE):
                return True
    return False


def context_checks(rec: dict, grades: dict, texts: List[str]) -> Dict[str, bool]:
    """For each axis that failed with a model-blamed label (only those: a passing record scans nothing), whether its reference passage was
    in what IndianKanoon returned. Axes with no reference passage are left out."""
    out: Dict[str, bool] = {}
    for axis, label in failure_modes(grades):
        if label in _MODEL_BLAMED.get(axis, ()):
            present = context_present(axis_passages(rec, axis), texts)
            if present is not None:
                out[axis] = present
    return out


def _recording(fetch: Callable, texts: List[str]) -> Callable:
    """`fetch` (url -> judgment text) that also keeps each non-empty text it returned; failures and return values pass through unchanged."""
    def doc_fn(url):
        text = fetch(url)
        if isinstance(text, str) and text:
            texts.append(text)
        return text
    return doc_fn


def _with_recorder(deps, texts: List[str]):
    """The same dependencies with every judgment fetch recorded. Installed only where the pipeline would fetch anyway (an injected doc_fn,
    or an IndianKanoon token: graph treats a doc_fn like a token), so the run is unchanged; search_fn is never wrapped (a set search_fn
    switches off the web fallback and the live cited-by search)."""
    from dataclasses import replace
    from src import retriever
    if deps.doc_fn is None and not retriever.get_ik_token():
        return deps
    return replace(deps, doc_fn=_recording(deps.doc_fn or retriever.fetch_doc_text, texts))


# ---------- the Human-AI alignment matrix: human ground truth (Good = cleared to cite) against the product's call ----------
_CLEARED = ("VERIFIED_GOOD_LAW", "EXISTENCE_CONFIRMED")
_DEAD_OR_PART = _DEAD + ("PARTIALLY_OVERRULED",)


def _cleared(citation: str, precedent: str, quotation: str) -> bool:
    """Good: cited as written with no action for counsel. Caution / not binding / bench conflict are still citable with care."""
    return citation in _CLEARED and precedent not in _DEAD_OR_PART and quotation not in _ALTERED


def alignment_quadrant(expected: dict, predicted: dict) -> Optional[str]:
    """Q1 aligned success / Q2 false negative (a false alarm) / Q3 false positive (a bad citation shown as good: critical) / Q4 aligned
    failure. The truth is the record's primary expected value (also_acceptable is a grading tolerance). A citation never extracted is
    predicted Good (no warning reached counsel). None when the product gave no verdict, or when only an audit that could not run decides."""
    cit = predicted.get("citation")
    if cit in ("UNRESOLVED", ERROR):
        return None
    if cit == MISSED:
        got = True
    elif predicted.get("precedent") == NOT_CHECKED:
        if _cleared(cit, "NO_ADVERSE_TREATMENT_FOUND", predicted.get("quotation")):
            return None
        got = False
    else:
        got = _cleared(cit, predicted.get("precedent"), predicted.get("quotation"))
    want = _cleared(expected["citation"], expected["precedent"], expected["quotation"])
    return tracing.QUADRANTS[(0 if got else 1) if want else (2 if got else 3)]


def measured_critical(row: dict) -> Optional[bool]:
    """The row's critical failure judged on its MEASURED axes only (a capped axis is not a critical miss); None when nothing was measured."""
    axes = row["grades"]["axes"]
    measured = [a for a in AXES if a not in unmeasured_axes(row["grades"])]
    if not measured:
        return None
    ok = all(axes[a]["outcome"] in ("exact", "acceptable") for a in measured) and axes["flags"]["outcome"] in ("exact", "acceptable")
    return any(axes[a]["outcome"] == "critical_fail" for a in (*measured, "flags")) or (bool(row.get("critical")) and not ok)


# ---------- the DSPy metric (offline optimisation, src/dspy_optimize.py): the same graders, on the verifier's two axes ----------
VERIFIER_AXES = ("citation", "quotation")       # the precedent axis is the auditor's, never the verifier program's
_SCORE = {"exact": 1.0, "acceptable": 0.5, "fail": 0.0, "critical_fail": 0.0}


def verifier_axes(result: dict) -> dict:
    """The citation and quotation axes of one `verifier.verify_citation` result, read as the card built from it shows them
    (`vetstream` copies status, quote checks, the direct-quote flag and the quotation badge onto the card). Pure."""
    card = {"verdict": result.get("status"), "quote_checks": result.get("quote_checks"), "is_direct_quote": result.get("is_direct_quote"),
            "evidence": {"quotation_accuracy": result.get("quotation_accuracy")}}
    return {"citation": result.get("status"), "quotation": _quotation(card)}


def _get(obj, name: str):
    return obj[name] if isinstance(obj, dict) else getattr(obj, name)


def golden_metric(example, pred, trace=None):
    """DSPy metric over the golden graders (`_outcome`: must_not first, then exact, then also_acceptable). `example.record` is the golden
    row; `pred` carries `citation` and `quotation`. Evaluating: 1.0 exact, 0.5 acceptable, 0.0 fail, and 0.0 for the whole example on any
    critical fail. Bootstrapping (`trace` given): True only when every axis is exact or acceptable, so no demo comes from a wrong run. Pure."""
    rec = _get(example, "record")
    also, never = rec.get("also_acceptable") or {}, rec.get("must_not") or {}
    outcomes = [_outcome(rec[FIELDS[a]], _get(pred, a), also.get(FIELDS[a], []), never.get(FIELDS[a], [])) for a in VERIFIER_AXES]
    if trace is not None:
        return all(o in ("exact", "acceptable") for o in outcomes)
    if "critical_fail" in outcomes:
        return 0.0
    return sum(_SCORE[o] for o in outcomes) / len(outcomes)


def compute_golden_metrics(rows: List[dict]) -> dict:
    """Per-axis strict / lenient accuracy, critical fails and confusion; all-axes pass rate; critical cases; critical false negatives
    (a fake shown as real); dead-law misses (overruled / superseded / reversed shown as no adverse treatment); slices; counts. Pure."""
    n = len(rows)
    axes = {}
    for a in AXES:
        outs = [r["grades"]["axes"][a] for r in rows]
        confusion: Dict[str, Dict[str, int]] = {}
        for o in outs:
            confusion.setdefault(o["expected"], {}).setdefault(o["predicted"], 0)
            confusion[o["expected"]][o["predicted"]] += 1
        axes[a] = {"n": n, "strict_accuracy": _div(sum(o["outcome"] == "exact" for o in outs), n),
                   "lenient_accuracy": _div(sum(o["outcome"] in ("exact", "acceptable") for o in outs), n),
                   "critical_fails": sum(o["outcome"] == "critical_fail" for o in outs), "confusion": confusion}
    crit = [r for r in rows if r["critical"]]
    failures = [{"id": r["id"], "axes": [a for a, o in r["grades"]["axes"].items() if o["outcome"] not in ("exact", "acceptable")]}
                for r in rows if r["grades"]["critical_failure"]]
    fakes = [r for r in rows if r["expected"]["citation"] == "FABRICATED_PRECEDENT"]
    dead = [r for r in rows if r["expected"]["precedent"] in _DEAD]

    def slice_by(key_fn):
        out: Dict[str, dict] = {}
        for r in rows:
            for k in key_fn(r):
                s = out.setdefault(k, {"n": 0, "passed": 0})
                s["n"] += 1
                s["passed"] += r["grades"]["pass"]
        for s in out.values():
            s["pass_rate"] = _div(s["passed"], s["n"])
        return out

    return {
        "total": n, "axes": axes,
        "all_axes_pass_rate": _div(sum(r["grades"]["pass"] for r in rows), n),
        "critical": {"n": len(crit), "pass_rate": _div(sum(r["grades"]["pass"] for r in crit), len(crit)), "failures": failures},
        "critical_false_negative_rate": _div(sum(r["grades"]["axes"]["citation"]["predicted"] in ("VERIFIED_GOOD_LAW", "MISQUOTED_JUDGMENT", "RATIO_UNCONFIRMED")
                                                 for r in fakes), len(fakes)),
        "dead_law_miss_rate": _div(sum(r["grades"]["axes"]["precedent"]["predicted"] == "NO_ADVERSE_TREATMENT_FOUND" for r in dead), len(dead)),
        "by_bucket": slice_by(lambda r: [r["bucket"]]), "by_determinism": slice_by(lambda r: [r["determinism"]]),
        "by_tag": slice_by(lambda r: r["tags"]),
        "counts": {"not_checked": sum(r["grades"]["axes"]["precedent"]["predicted"] == NOT_CHECKED for r in rows),
                   "errors": sum(bool(r.get("error")) for r in rows),
                   "extraction_missed": sum(r["grades"]["axes"]["citation"]["predicted"] == MISSED for r in rows),
                   "paused_for_brief": sum(bool(r.get("paused_for_brief")) for r in rows)},
        "avg_latency_ms": _div(sum(r["latency_ms"] for r in rows), n),
        "alignment": _alignment(rows),
    }


def _alignment(rows: List[dict]) -> dict:
    """Quadrant counts and rates over the rows that have a quadrant (older reports have none: counts of zero)."""
    qs = [r["alignment_quadrant"] for r in rows if r.get("alignment_quadrant")]
    c = {q: qs.count(q) for q in tracing.QUADRANTS}
    q1, q2, q3, q4 = (c[q] for q in tracing.QUADRANTS)
    return {"n": len(qs), "counts": c, "alignment_rate": _div(q1 + q4, len(qs)), "false_positive_rate": _div(q3, q3 + q4),
            "false_negative_rate": _div(q2, q1 + q2)}


def _pipeline(text: str, deps) -> tuple:
    """The production vetting path for one brief (runs.run_worker without billing, persistence, memory, hygiene or the Fortifier):
    parse -> sanitize names -> classify -> vet_all (later treatment and Case Assist included; vet_all waits for them). A standalone
    compilation pauses for the brief in the product; here it then runs existence-only, the choice a user makes."""
    import asyncio
    from src import doctype
    from src.compilation import format_locations, parse_compilation
    from src.documents import pages_from_text
    from src.extractor import sanitize_case_name
    from src.types import RawCitation
    from src.vetstream import vet_all
    doc = pages_from_text(text)
    parsed = parse_compilation(doc, deps.client)
    parsed.citations = [RawCitation(**{**c, "case_name": sanitize_case_name(c["case_name"])})  # type: ignore[typeddict-item]
                        for c in parsed.citations]
    cites = parsed.citations
    meta: Dict[str, object] = {"claims": [c.get("claimed_holding") or "" for c in cites], "paused_for_brief": False, "mode": "full",
                               "document_type": None}
    if not cites:
        return [], [], meta
    category = doctype.classify(doc, parsed.hierarchy, len(cites))
    meta["document_type"] = category["document_type"]
    if category["document_type"] == doctype.CATEGORY_B:
        meta.update(paused_for_brief=True, mode="existence_only")
    pm = lambda c: parsed.meta.get(c["id"]) or {}  # noqa: E731
    events: List[dict] = []

    async def emit(e: dict) -> None:
        events.append(e)

    verdicts, unresolved = asyncio.run(vet_all(
        cites, deps, emit, mode=str(meta["mode"]),
        locations={c["id"]: format_locations(pm(c).get("locations") or [pm(c).get("location")]) for c in cites},
        variants={c["id"]: pm(c).get("variants") or [] for c in cites},
        propositions={c["id"]: pm(c).get("propositions") or [] for c in cites}))
    by_id = {v["id"]: v for v in verdicts}
    for e in events:   # safety net: the card already carries its block; the event is what the browser receives
        if e.get("type") == "authority_audit" and e.get("proposition") is None and e.get("id") in by_id and "authority_audit" not in by_id[e["id"]]:
            by_id[e["id"]].update(authority_audit=e.get("block"), authority_audit_status=e.get("status"))
    return verdicts, unresolved, meta


def _ik_blocked() -> bool:
    """IndianKanoon refused the token (401 / 402 / 403: quota or key) during the run."""
    from src import retriever
    return time.monotonic() < retriever._ik_disabled_until


@tracing.observed("evaluate-golden-record", as_type="evaluator")
def run_golden_record(rec: dict, deps, *, memo: Optional[dict] = None, judge=None) -> dict:
    """One record: the pipeline in a brand-new database (no cache can replay a verdict), predicted, graded; then every authority the product
    suggested for it, verified and graded the same way (`evaluate_generation`; the Fortifier runs only for a record that expects it). Never
    raises. With Langfuse keys it is one trace (every pipeline span, model generation and suggestion nested under it) carrying the record's
    rubric scores; the row is the same."""
    import tempfile
    from dataclasses import replace
    from src import retriever
    tracing.note(record=rec["id"], bucket=rec["bucket"], determinism=rec["determinism"], critical=bool(rec.get("critical")))
    ik_before = retriever.ik_usage()
    start = time.perf_counter()
    texts: List[str] = []   # every judgment text IndianKanoon returned for this record (kept in memory for the Context Loss check only)
    d = _with_recorder(replace(deps, db_path=Path(tempfile.mkdtemp(prefix="citesafe-eval-")) / "eval.db"), texts)
    db.init_db(d.db_path)
    cards: List[dict] = []
    unresolved: List[dict] = []
    meta: Dict[str, object] = {}
    error = None
    try:
        cards, unresolved, meta = _pipeline(rec["input_text"], d)
    except Exception as e:   # one bad record never aborts the run; the class only (a message could quote the brief)
        error = type(e).__name__
        meta = {"error": error}
    p = predict(rec, cards, unresolved, meta)
    grades = grade(rec, p)
    row = {"id": rec["id"], "bucket": rec["bucket"], "determinism": rec["determinism"], "tags": rec.get("tags") or [],
           "critical": bool(rec.get("critical")), "expected": {a: rec[FIELDS[a]] for a in AXES}, "predicted": p, "grades": grades,
           "paused_for_brief": bool(meta.get("paused_for_brief")), "error": error, "known_gap": rec.get("known_gap"),
           "latency_ms": (time.perf_counter() - start) * 1000.0}
    # the same numbers and labels in the JSON report and on the trace
    row["context_present"] = context_checks(rec, grades, texts)   # before the suggestions are read: their texts are not the record's
    row["failure_modes"] = [list(m) for m in failure_modes(grades, context=row["context_present"])]
    row["alignment_quadrant"] = alignment_quadrant(row["expected"], p)
    row["generation"] = _generation(rec, cards, d, memo if memo is not None else {}, judge) if error is None else None
    row["ik_usage"] = retriever.ik_delta(ik_before, retriever.ik_usage())   # the suggestions' IndianKanoon requests included
    texts.clear()
    tracing.note(**row["ik_usage"])
    _score_record(row)
    return row


def _generation(rec: dict, cards: List[dict], deps, memo: dict, judge) -> Optional[dict]:
    """The record's generation step: the Fortifier when the record expects it (production runs it for admins only), then every suggestion
    graded. Never raises (a failure leaves no generation block, never a guess)."""
    try:
        fortifier = None
        if (rec.get("expected_generation") or {}).get("fortifier"):
            from src.vetstream import fortifier_for
            fortifier = fortifier_for(rec["input_text"], cards, deps)
        return evaluate_generation(rec, cards, fortifier, deps, memo=memo, judge=judge)
    except Exception:
        return None


def _score_record(row: dict) -> None:
    """The record's rubric scores on its trace: accuracy per MEASURED axis (1 exact / 0.5 acceptable / 0, as `golden_metric`), the critical
    failure on measured axes, one categorical failure mode per failed axis (Context Loss included), the alignment quadrant, the IndianKanoon
    cost. Telemetry never changes a grade."""
    try:
        axes, skip = row["grades"]["axes"], unmeasured_axes(row["grades"])
        tid = tracing.current_trace_id()
        for a in AXES:
            if a not in skip:
                tracing.score(f"{a}_accuracy", _SCORE[axes[a]["outcome"]], score_id=f"{tid}-{a}_accuracy" if tid else None)
        critical = measured_critical(row)
        if critical is not None:
            tracing.score("critical_failure", int(critical), data_type="BOOLEAN", score_id=f"{tid}-critical_failure" if tid else None)
        modes = row["failure_modes"] if row.get("failure_modes") is not None else failure_modes(row["grades"])
        for axis, label in modes:
            tracing.score("failure_mode", label, data_type="CATEGORICAL", score_id=f"{tid}-fm-{axis}" if tid else None)
        if row.get("alignment_quadrant"):
            tracing.score("alignment_quadrant", row["alignment_quadrant"], data_type="CATEGORICAL",
                          score_id=f"{tid}-alignment_quadrant" if tid else None)
        tracing.score("ik_cost_inr", row["ik_usage"]["ik_cost_inr"], score_id=f"{tid}-ik_cost_inr" if tid else None)
    except Exception:
        pass


# ---------- generation metrics: every authority the product itself suggested, graded like a brief citation (src/suggestions.py) ----------
MAX_SUGGESTIONS_SCORED = 3
GENERATION_METRIC = {"fortifier": "ground_relevance", "case_assist": "recommended_case_relevance",
                     "assist_alternate": "recommended_case_relevance", "alternative": "alternate_case_validity"}
_EXPECT_KEY = {"fortifier": "fortifier", "case_assist": "case_assist", "assist_alternate": "case_assist", "alternative": "alternative"}
_IRRELEVANT = {"ground_relevance": "Irrelevant Ground", "recommended_case_relevance": "Irrelevant Recommendation",
               "alternate_case_validity": "Invalid Alternative"}
_PRECHECK_LABEL = {"UNGROUNDED": "Ungrounded Suggestion", "EXCERPT_NOT_IN_JUDGMENT": "Ungrounded Suggestion",
                   "IDENTITY_MISMATCH": "Unverified Suggestion", "CITATION_TYPO": "Suggestion Citation Typo"}
# the brief-citation labels say who was wrong about a citation counsel chose; for an authority the PRODUCT chose they name its fault instead
_AS_SUGGESTION = {"False Fabrication": "Ungrounded Suggestion", "False Contrary Ruling": "Ungrounded Suggestion",
                  "False Adverse Treatment": "Adverse Suggestion", "Judgment Not Read": "Unverified Suggestion",
                  "Audit Skipped (Citation Failed)": "Unverified Suggestion"}
_LEAK_KINDS = ("ai_artifact", "placeholder", "json_residue", "literal_break")


def suggestion_axes(s: dict, deps) -> dict:
    """The three axes of one suggested authority from the PRODUCTION path (lookup, verify_citation, the quote rule, later treatment; no
    further Case Assist or commentary), read off its card with `card_axes`. Nothing stated for it: an existence check, and later treatment
    is 'not checked' (never a clean bill). {'axes', 'doc_id'}."""
    import asyncio
    from src.authority_auditor import doc_id
    from src.suggestions import citation_of
    from src.vetstream import vet_all

    async def emit(e: dict) -> None:
        return None
    mode = "full" if s.get("proposition") else "existence_only"
    verdicts, unresolved = asyncio.run(vet_all([citation_of(s)], deps, emit, mode=mode, follow_on_work="audit"))
    if not verdicts:
        return {"axes": dict(UNRESOLVED_AXES) if unresolved else {a: MISSED for a in AXES}, "doc_id": None}
    v = verdicts[0]
    axes = card_axes(v)
    if mode == "existence_only":
        axes["precedent"] = NOT_CHECKED
    return {"axes": axes, "doc_id": doc_id(v.get("url"))}


def suggestion_failure_modes(grades: dict, routing_status: str) -> List[tuple]:
    """(axis, label) per failed axis of a suggestion: one record-level label when the precheck failed, else the brief-citation labels with
    those that blame counsel's choice renamed for the product's own choice. Pure."""
    if routing_status in _PRECHECK_LABEL:
        return [("record", _PRECHECK_LABEL[routing_status])]
    return [(a, _AS_SUGGESTION.get(label, label)) for a, label in failure_modes(grades)]


def format_findings(s: dict) -> List[str]:
    """Kinds of leak / formatting finding in the text the product generated around this authority (the judgment's own excerpt exempt)."""
    from src.hygiene import scan_generated
    return sorted({f["kind"] for g in s.get("generated") or [] for f in scan_generated(g, exempt=[s.get("excerpt") or ""]) if f.get("kind")})


def _judge_inputs(rec: dict, s: dict, fortifier: Optional[dict], v: Optional[dict], text_fn: Callable) -> dict:
    """What the judge reads: the synthetic brief, the product's suggestion and IndianKanoon text only."""
    from src.retrieval import best_paragraph
    excerpt = s.get("excerpt") or ""
    if not excerpt and s.get("source") == "alternative":   # the overruling judgment is shown without a passage: its closest one to the point
        text = text_fn(s.get("url")) or ""
        point = (v or {}).get("claim") or s.get("proposition") or ""
        best = best_paragraph(text, point) if text and point else None
        excerpt = str((best or {}).get("snippet") or "")
    b = (fortifier or {}).get("block") or {}
    audit = (v or {}).get("authority_audit") or {}
    return {"draft": rec.get("input_text") or "", "ground": b.get("identified_missing_gap") or "", "fact": b.get("factual_anchor") or "",
            "proposition": ((v or {}).get("claim") if s.get("source") == "alternative" else s.get("proposition")) or s.get("proposition") or "",
            "excerpt": excerpt, "treatment": audit.get("treatment_status") or ""}


@tracing.observed("verify-suggestion", as_type="evaluator")
def verify_suggestion(rec: dict, s: dict, deps, *, memo: dict, judge=None, fortifier: Optional[dict] = None,
                      card: Optional[dict] = None) -> dict:
    """One suggested authority: the routing door, then the production path, graded by `grade` on the three axes against what any suggestion
    must be (`suggestions.expected`); its generation metric (the Groq judge, 0 without a call when the precheck or a graded axis failed) and its
    format check. Scores on this span, under the brief citations' own names. Never raises; metadata only."""
    import hashlib
    from src import retriever, suggestions
    tracing.note(suggestion_source=s["source"], kind=str(s.get("kind") or "")[:40])
    expected_rec = suggestions.expected(s, rec["id"])
    exp = ((rec.get("expected_generation") or {}).get(_EXPECT_KEY[s["source"]]) or {})
    doc_fn = deps.doc_fn or retriever.fetch_doc_text
    key = (s["source"], s.get("url"), hashlib.sha256((s.get("proposition") or "").encode()).hexdigest()[:16])
    try:
        if key in memo:
            routing, axes, matched = memo[key]
        else:
            routing = suggestions.route(s, doc_fn)
            if routing["status"] == suggestions.ROUTED:
                got = suggestion_axes(s, deps)
                axes, matched = got["axes"], got["doc_id"]
                if matched and routing["doc_id"] and matched != routing["doc_id"]:
                    routing = {**routing, "status": suggestions.MISMATCH}   # the name / citation shown lead to a different judgment
                    axes = suggestions.precheck_axes(s, suggestions.MISMATCH)
            else:
                axes, matched = suggestions.precheck_axes(s, routing["status"]), routing.get("doc_id")
            memo[key] = (routing, axes, matched)
    except Exception as e:   # one bad suggestion never aborts the record; the class only
        routing, axes, matched = {"status": "ERROR", "doc_id": None, "checks": {}}, {a: ERROR for a in AXES}, None
        tracing.note(reason_code=type(e).__name__)
    allowed = [str(x) for x in exp.get("acceptable_ik_ids") or []]
    if allowed and routing["status"] == suggestions.ROUTED and (matched or routing.get("doc_id")) not in allowed:
        axes = {**axes, "citation": "UNVERIFIED_REFERENCE"}   # a real authority, but not one the golden record accepts for this point
    grades = grade(expected_rec, {**axes, "flags": []})
    modes = suggestion_failure_modes(grades, routing["status"])
    metric = GENERATION_METRIC[s["source"]]
    skip = unmeasured_axes(grades)
    value, label, word = None, None, None
    failed = any(grades["axes"][a]["outcome"] in ("fail", "critical_fail") for a in ("citation", "precedent") if a not in skip)
    if routing["status"] in suggestions.PRECHECK_FAILED or failed:
        value = 0.0   # failed IndianKanoon existence / identity or a graded axis: zero, without asking the judge
    elif "citation" not in skip and judge is not None:
        ans = judge(metric, _judge_inputs(rec, s, fortifier, card, doc_fn))
        if ans is not None:
            value, label, word = ans.get("value"), ans.get("label"), ans.get("grade")
    if value == 0.0 and routing["status"] not in suggestions.PRECHECK_FAILED and not failed:
        modes.append(("generation", _IRRELEVANT[metric]))
    if label:
        modes.append(("generation", label))
    found = format_findings(s)
    if any(k in _LEAK_KINDS for k in found):
        modes.append(("format", "AI Leak"))
    if any(k not in _LEAK_KINDS for k in found):
        modes.append(("format", "Formatting Error"))
    human = exp.get(metric)
    result = {"source": s["source"], "kind": s.get("kind"), "routing_status": routing["status"], "doc_id": matched or routing.get("doc_id"),
              "expected": {a: expected_rec[FIELDS[a]] for a in AXES}, "predicted": axes, "grades": grades,
              "failure_modes": [list(m) for m in modes], "metric": metric, "generation_score": value, "judge_grade": word,
              "judge_agreement": (None if value is None or human is None else float(value) == float(human)),
              "format_findings": found, "format_clean": not found}
    tracing.note(suggestion_status=routing["status"], grade=word or ("zero" if value == 0.0 else "none"))
    _score_suggestion(result)
    return result


def _score_suggestion(r: dict) -> None:
    """A suggestion's scores on its own `verify-suggestion` span: the three axis accuracies and the critical failure under the brief
    citations' names (the dashboard's widgets read both), its failure modes, its generation metric and its format check."""
    try:
        tid, oid = tracing.current_trace_id(), tracing.current_observation_id()
        sid = (lambda n: f"{tid}-{oid}-{n}" if tid and oid else None)   # noqa: E731
        skip = unmeasured_axes(r["grades"])
        for a in AXES:
            if a not in skip:
                tracing.score_span(f"{a}_accuracy", _SCORE[r["grades"]["axes"][a]["outcome"]], score_id=sid(f"{a}_accuracy"))
        if skip != set(AXES):
            row = {"grades": r["grades"], "critical": True}
            critical = measured_critical(row)
            if critical is not None:
                tracing.score_span("critical_failure", int(critical), data_type="BOOLEAN", score_id=sid("critical_failure"))
        for i, (axis, label) in enumerate(r["failure_modes"]):
            tracing.score_span("failure_mode", label, data_type="CATEGORICAL", score_id=sid(f"fm-{axis}-{i}"))
        if r["generation_score"] is not None:
            tracing.score_span(r["metric"], r["generation_score"], score_id=sid(r["metric"]))
        tracing.score_span("generation_format_clean", int(r["format_clean"]), data_type="BOOLEAN", score_id=sid("generation_format_clean"))
    except Exception:
        pass


def expectation_modes(rec: dict, found: List[dict], fortifier: Optional[dict]) -> List[tuple]:
    """What the golden record expected the product to suggest, against what it did: a missing suggestion, one it must not make (a ground
    already pleaded is 'Redundant Ground'; Case Assist while a typo awaits counsel). Pure."""
    exp = rec.get("expected_generation") or {}
    sources = {s["source"] for s in found}
    out = []
    f = exp.get("fortifier") or {}
    if f.get("expect") == "none" and "fortifier" in sources:
        out.append(("fortifier", "Redundant Ground"))
    if f.get("expect") == "found" and "fortifier" not in sources and (fortifier or {}).get("status") is not None:
        out.append(("fortifier", "Missing Suggestion"))
    c = exp.get("case_assist") or {}
    if c.get("expect") == "none" and "case_assist" in sources:
        out.append(("case_assist", "Unexpected Suggestion"))
    if c.get("expect") == "card" and "case_assist" not in sources:
        out.append(("case_assist", "Missing Suggestion"))
    a = exp.get("alternative") or {}
    if a.get("expect") == "found" and "alternative" not in sources:
        out.append(("alternative", "Missing Suggestion"))
    return out


@tracing.observed("evaluate-generation", as_type="evaluator")
def evaluate_generation(rec: dict, cards: List[dict], fortifier: Optional[dict], deps, *, memo: dict, judge=None) -> dict:
    """The record's generation metrics, nested in its own trace: every suggested authority verified (at most MAX_SUGGESTIONS_SCORED), and what
    the record expected the product to suggest. {'fortifier', 'suggestions', 'failure_modes'}: metadata and grades only, no names or text."""
    from src import suggestions
    found = suggestions.collect(cards, fortifier)
    by_card = {c.get("id"): c for c in cards}
    tracing.note(suggestions=len(found), generation="fortifier" if fortifier else "verification")
    results = [verify_suggestion(rec, s, deps, memo=memo, judge=judge, fortifier=fortifier, card=by_card.get(s.get("card_id")))
               for s in found[:MAX_SUGGESTIONS_SCORED]]
    modes = expectation_modes(rec, found, fortifier)
    try:
        tid, oid = tracing.current_trace_id(), tracing.current_observation_id()
        for i, (kind, label) in enumerate(modes):
            tracing.score_span("failure_mode", label, data_type="CATEGORICAL", score_id=f"{tid}-{oid}-fm-{kind}-{i}" if tid and oid else None)
    except Exception:
        pass
    return {"fortifier": (fortifier or {}).get("status"), "suggestions": results, "failure_modes": [list(m) for m in modes]}


def compute_generation_metrics(rows: List[dict]) -> dict:
    """The run's generation metrics: the suggestions' three axes through `compute_golden_metrics` (the same code as the brief citations),
    each generation metric's mean and the judge's agreement with the golden record's human label, the format check. Pure."""
    sug = [(r["id"], s) for r in rows for s in (r.get("generation") or {}).get("suggestions") or []]
    pseudo = [{"id": f"{rid}:{i}", "bucket": s["source"], "determinism": str(s.get("kind") or ""), "tags": [s["source"]], "critical": True,
               "expected": s["expected"], "grades": s["grades"], "latency_ms": 0.0} for i, (rid, s) in enumerate(sug)]
    rel = {}
    for m in ("ground_relevance", "recommended_case_relevance", "alternate_case_validity"):
        vals = [s["generation_score"] for _, s in sug if s["metric"] == m and s["generation_score"] is not None]
        agree = [s["judge_agreement"] for _, s in sug if s["metric"] == m and s["judge_agreement"] is not None]
        rel[m] = {"n": len(vals), "mean": _div(sum(vals), len(vals)), "labelled": len(agree), "agreement": _div(sum(agree), len(agree))}
    clean = [s["format_clean"] for _, s in sug]
    leaks = [any(k in _LEAK_KINDS for k in s["format_findings"]) for _, s in sug]
    labels: Dict[str, int] = {}
    for r in rows:
        g = r.get("generation") or {}
        for _, label in [tuple(m) for s in g.get("suggestions") or [] for m in s["failure_modes"]] + [tuple(m) for m in g.get("failure_modes") or []]:
            labels[label] = labels.get(label, 0) + 1
    return {"suggestions": len(sug), "by_source": {src: sum(s["source"] == src for _, s in sug) for src in GENERATION_METRIC},
            "axes": compute_golden_metrics(pseudo) if pseudo else None, "relevance": rel,
            "format": {"n": len(clean), "clean_rate": _div(sum(clean), len(clean)), "ai_leak_rate": _div(sum(leaks), len(leaks))},
            "failure_modes": labels}


@tracing.observed("summarise-golden-run", as_type="evaluator")
def _score_run(metrics: dict, rows: List[dict], stopped: Optional[str]) -> None:
    """The run's own trace (same session as its records): the run-level rates of `compute_golden_metrics` (as in the JSON report), the
    critical-failure rate and the count of records judged on their measured axes only, the IndianKanoon cost, how the run ended."""
    try:
        tracing.note(n=len(rows))
        for name, value in (("all_axes_pass_rate", metrics["all_axes_pass_rate"]), ("critical_case_pass_rate", metrics["critical"]["pass_rate"]),
                            ("critical_false_negative_rate", metrics["critical_false_negative_rate"]),
                            ("dead_law_miss_rate", metrics["dead_law_miss_rate"]),
                            *((k, metrics["alignment"][k]) for k in ("alignment_rate", "false_positive_rate", "false_negative_rate"))):
            tracing.score(name, value)
        flags = [c for c in (measured_critical(r) for r in rows) if c is not None]
        tracing.score("critical_failure_rate", _div(sum(flags), len(flags)))
        tracing.score("unmeasured_records", sum(unmeasured_axes(r["grades"]) == set(AXES) for r in rows))
        tracing.score("ik_cost_inr_total", round(sum((r.get("ik_usage") or {}).get("ik_cost_inr", 0) for r in rows), 2))
        tracing.score("run_status", "Stopped: IndianKanoon Quota" if stopped == QUOTA_MESSAGE else "Completed", data_type="CATEGORICAL")
        g = metrics.get("generation") or {}
        if g.get("axes"):   # the suggested authorities, through the same rates as the brief citations
            tracing.score("suggestion_all_axes_pass_rate", g["axes"]["all_axes_pass_rate"])
            tracing.score("suggestion_critical_failure_rate", _div(len(g["axes"]["critical"]["failures"]), g["suggestions"]))
            tracing.score("generation_format_clean_rate", g["format"]["clean_rate"])
            tracing.score("ai_leak_rate", g["format"]["ai_leak_rate"])
        for m, x in (g.get("relevance") or {}).items():
            if x["n"]:
                tracing.score(f"{m}_mean", x["mean"])
            if x["labelled"]:
                tracing.score(f"agreement_{m}", x["agreement"])
    except Exception:
        pass


def golden_version(path=None) -> Optional[str]:
    """The golden dataset's version ('1.2.0'), for the run's tags; None when it cannot be read."""
    try:
        return str(json.loads(Path(path or GOLDEN_PATH).read_text(encoding="utf-8")).get("version") or "") or None
    except (OSError, ValueError):
        return None


def _git_version() -> Optional[str]:
    """The checked-out commit (short), so a run's traces say which code produced them; None outside a git checkout."""
    import subprocess
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=Path(__file__).resolve().parent, capture_output=True, text=True,
                             timeout=2)
        return out.stdout.strip() or None if out.returncode == 0 else None
    except Exception:
        return None


def run_golden(records: List[dict], *, search_fn=None, client=None, doc_fn=None, citedby_fn=None,
               progress: Optional[Callable[[int, int, dict], None]] = None, throttle_s: float = 0.0, default_client: bool = False,
               dataset_version: Optional[str] = None) -> dict:
    """Run golden records through the production path; returns {'run_id', 'rows', 'metrics', 'stopped'}. No in-memory verdict cache and no
    proposition cache (the model is measured, never a replayed verdict). Stops when IndianKanoon refuses the token (quota / key). With
    Langfuse keys the run is one session (`run_id`): a trace per record and one run-level trace; without them nothing is traced."""
    import os
    from src.graph import Deps
    if default_client:
        from src.llm import get_client
        client = get_client()
    deps = Deps(search_fn=search_fn, client=client, doc_fn=doc_fn, citedby_fn=citedby_fn, use_proposition_cache=False)
    from src.generation_judge import make_judge
    judge, memo = make_judge(client), {}   # one judge and one suggestion memo per run (a suggestion repeated across records is checked once)
    saved = {k: os.environ.get(k) for k in ("CITESAFE_VERDICT_CACHE", "CITESAFE_PROPOSITION_CACHE")}
    os.environ.update({k: "0" for k in saved})
    rows: List[dict] = []
    stopped = None
    run_id = new_run_id()
    tags = ["golden-eval"] + ([f"golden-v{dataset_version}"] if dataset_version else [])
    try:
        with tracing.run_context(run_id, GOLDEN_ACCOUNT, tags=tags, version=_git_version(),
                                 metadata={"dataset_version": dataset_version} if dataset_version else None):
            for i, rec in enumerate(records, start=1):
                row = run_golden_record(rec, deps, memo=memo, judge=judge)
                rows.append(row)
                if progress:
                    progress(i, len(records), row)
                if search_fn is None and _ik_blocked():
                    stopped = QUOTA_MESSAGE
                    break
                if throttle_s and i < len(records):
                    time.sleep(throttle_s)
            metrics = compute_golden_metrics(rows)
            metrics["generation"] = compute_generation_metrics(rows)
            _score_run(metrics, rows, stopped)
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        tracing.flush()   # a short CLI run must not exit before the batch is sent
    return {"run_id": run_id, "rows": rows, "metrics": metrics, "stopped": stopped}


_MARK = {"exact": "ok", "acceptable": "ok~", "fail": "FAIL", "critical_fail": "CRIT"}


def _print_row(i: int, n: int, r: dict) -> None:
    g = r["grades"]["axes"]
    cells = "  ".join(f"{a}={g[a]['predicted']}[{_MARK[g[a]['outcome']]}]" for a in (*AXES, "flags") if a != "flags" or g[a]["expected"]
                      or g[a]["outcome"] != "exact")
    print(f"[{i}/{n}] {r['id']:<7} {cells}{'  error=' + r['error'] if r['error'] else ''} ({r['latency_ms'] / 1000:.0f}s)", flush=True)


def _print_metrics(m: dict) -> None:
    print(f"\n{m['total']} records; all axes pass: {m['all_axes_pass_rate']:.0%}")
    for a in AXES:
        x = m["axes"][a]
        print(f"  {a:<10} strict {x['strict_accuracy']:.0%}  lenient {x['lenient_accuracy']:.0%}  critical fails {x['critical_fails']}")
    print(f"  critical cases: {m['critical']['n']}, pass {m['critical']['pass_rate']:.0%}; failures: "
          f"{', '.join(f['id'] + '(' + '/'.join(f['axes']) + ')' for f in m['critical']['failures']) or 'none'}")
    print(f"  critical false negative rate {m['critical_false_negative_rate']:.0%}; dead-law miss rate {m['dead_law_miss_rate']:.0%}")
    buckets = ", ".join(f"{k} {v['pass_rate']:.0%} ({v['n']})" for k, v in m["by_bucket"].items())
    print(f"  by bucket: {buckets}")
    print(f"  counts: {m['counts']}; avg latency {m['avg_latency_ms'] / 1000:.1f}s")
    g = m.get("generation") or {}
    if g.get("axes"):
        rel = ", ".join(f"{k} {v['mean']:.2f} ({v['n']})" for k, v in g["relevance"].items() if v["n"])
        print(f"  suggestions: {g['suggestions']} {g['by_source']}; all axes pass {g['axes']['all_axes_pass_rate']:.0%}; "
              f"format clean {g['format']['clean_rate']:.0%}{'; ' + rel if rel else ''}")


def _preflight() -> Optional[str]:
    """What is missing for a live run (names only, never values), or None."""
    from src import config, retriever
    from src.llm import get_groq_key
    import os
    config.load_dotenv()
    missing = [n for n, ok in (("INDIANKANOON_API_TOKEN", bool(retriever.get_ik_token())),
                               ("GROQ_API_KEY or GEMINI_API_KEY", bool(get_groq_key() or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"))))
               if not ok]
    return ", ".join(missing) or None


def main() -> None:
    ap = argparse.ArgumentParser(description="Run the CiteSafe golden set (live IndianKanoon + model). --legacy runs the old benchmark.")
    ap.add_argument("--legacy", action="store_true", help="the old 50-record benchmark (data/eval_gold_standard.json) through audit_brief")
    ap.add_argument("--gold", default=None, help="path of the gold / golden file")
    ap.add_argument("--ids", default=None, help="comma-separated record ids, e.g. CS-A05,CS-B06")
    ap.add_argument("--bucket", default=None, help="core | adversarial | edge | regression")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--throttle", type=float, default=1.0)
    ap.add_argument("--out", default=None, help="write the full JSON report here")
    args = ap.parse_args()
    if args.legacy:
        gold = load_gold(args.gold)[: args.limit]
        out = run_benchmark(
            gold, throttle_s=args.throttle,
            progress=lambda i, n, r: print(f"[{i}/{n}] {r['id']} {r['expected_status']} -> {r['predicted_status']}"))
        for k, v in out["report"].items():
            print(f"{k}: {v}")
        return
    missing = _preflight()
    if missing:
        raise SystemExit(f"Live run needs: {missing} (set in .env).")
    records = load_golden(args.gold)
    if args.ids:
        wanted = [i.strip() for i in args.ids.split(",") if i.strip()]
        unknown = set(wanted) - {r["id"] for r in records}
        if unknown:
            raise SystemExit(f"Unknown ids: {', '.join(sorted(unknown))}")
        records = [r for r in records if r["id"] in wanted]
    if args.bucket:
        records = [r for r in records if r["bucket"] == args.bucket]
    records = records[: args.limit]
    out = run_golden(records, throttle_s=args.throttle, progress=_print_row, default_client=True, dataset_version=golden_version(args.gold))
    if out["stopped"]:
        print(out["stopped"])
    _print_metrics(out["metrics"])
    if args.out:
        Path(args.out).write_text(json.dumps({"run_id": out["run_id"], "rows": out["rows"], "metrics": out["metrics"]}, indent=2), encoding="utf-8")
        print(f"report: {args.out}")


if __name__ == "__main__":
    main()
