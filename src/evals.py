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

from src import db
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


def main() -> None:
    ap = argparse.ArgumentParser(description="Run the CiteSafe benchmark (live network + Gemini).")
    ap.add_argument("--gold", default=None)
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--throttle", type=float, default=1.0)
    args = ap.parse_args()
    gold = load_gold(args.gold)[: args.limit]
    out = run_benchmark(
        gold, throttle_s=args.throttle,
        progress=lambda i, n, r: print(f"[{i}/{n}] {r['id']} {r['expected_status']} -> {r['predicted_status']}"))
    for k, v in out["report"].items():
        print(f"{k}: {v}")


if __name__ == "__main__":
    main()
