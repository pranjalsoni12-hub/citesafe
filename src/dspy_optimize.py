"""Offline DSPy optimisation of the verifier's model calls on the golden set's model-dependent records.

    python -m src.dspy_optimize              dry run (the default): training ids, snapshots, settings, estimated tokens; no network, no LM
    python -m src.dspy_optimize --snapshot   IndianKanoon (and extraction) once: freeze what the pipeline hands verify_citation per record
    python -m src.dspy_optimize --baseline   Groq only: the uncompiled program on the frozen inputs, per record, with each predictor's answer
    python -m src.dspy_optimize --compile    Groq only: BootstrapFewShot, demos trimmed, saved to data/dspy/citation_verifier.json

The live modes need the isolated environment (`.venv-dspy`, requirements-dspy.txt). The optimiser never reads IndianKanoon (it replays the
snapshots), never uses DSPy's cache, and goes through the production client (daily cap, per-minute window, metadata-only tracing)."""
import argparse
import json
import os
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from src.evals import QUOTA_MESSAGE, golden_metric, load_golden

ROOT = Path(__file__).resolve().parent.parent
DSPY_DIR = ROOT / "data" / "dspy"
SNAPSHOTS = DSPY_DIR / "snapshots.json"
COMPILED = DSPY_DIR / "citation_verifier.json"
TRAIN_DETERMINISM = "model_dependent"
# max_labeled_demos=0: the training examples are program-level (a citation and its retrieval), not predictor-shaped, so only demos
# bootstrapped from runs the metric passes are used; two of them, trimmed (`trim_demos`), keep one call inside the per-minute window
BOOTSTRAP = {"max_bootstrapped_demos": 2, "max_labeled_demos": 0, "max_rounds": 1, "max_errors": 3}
CHARS_PER_TOKEN = 3.2          # the client's own estimate (src/llm.py)
OUTPUT_TOKENS = 900            # the client's reservation for one reply
CALLS_PER_RECORD = 2           # the judge, plus a stance check or the second reviewer on most records


def _shown(path: Path) -> str:
    """A path as printed: relative to the repository when it is inside it."""
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def training_records(records: Optional[List[dict]] = None) -> List[dict]:
    """The records whose result turns on the model (the optimiser's only training data)."""
    return [r for r in (records if records is not None else load_golden()) if r["determinism"] == TRAIN_DETERMINISM]


def load_snapshots(path: Path = SNAPSHOTS) -> Dict[str, dict]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def pair_snapshots(records: List[dict], snapshots: Dict[str, dict]) -> Tuple[List[Tuple[dict, dict]], List[str]]:
    """(record, snapshot) for every training record that has its frozen inputs, and the ids that do not. A record without a snapshot is
    skipped, never filled in from the gold passage or a model's memory. Pure."""
    ready = [(r, snapshots[r["id"]]) for r in records if r["id"] in snapshots]
    return ready, [r["id"] for r in records if r["id"] not in snapshots]


def estimate_tokens(records: List[dict], snapshots: Dict[str, dict]) -> int:
    """An upper estimate for ONE pass over the records (the baseline, or one bootstrap round): the judge prompt with the judgment text the
    model would read (the frozen retrieval, else the CHAR_THRESHOLD cap) plus the reply, CALLS_PER_RECORD times. Pure."""
    from src.verifier import CHAR_THRESHOLD, _PROMPT
    total = 0
    for r in records:
        snap = snapshots.get(r["id"])
        text = min(len((snap or {}).get("retrieval", {}).get("snippet") or ""), CHAR_THRESHOLD) if snap else CHAR_THRESHOLD
        total += CALLS_PER_RECORD * (int((len(_PROMPT) + len(r["input_text"]) + text) / CHARS_PER_TOKEN) + OUTPUT_TOKENS)
    return total


def dry_run(out=sys.stdout) -> dict:
    """The plan of a run, printed: no network, no engine, no LM."""
    records = training_records()
    snapshots = load_snapshots()
    ready, skipped = pair_snapshots(records, snapshots)
    one_pass = estimate_tokens(records, snapshots)
    plan = {"train_ids": [r["id"] for r in records], "ready": [r["id"] for r, _ in ready], "skipped": skipped, "bootstrap": BOOTSTRAP,
            "metric": "evals.golden_metric (citation + quotation axes)", "estimated_tokens_per_pass": one_pass,
            "estimated_tokens_compile": one_pass * BOOTSTRAP["max_rounds"]}
    print(f"DSPy dry run (no network): {len(records)} {TRAIN_DETERMINISM} training records", file=out)
    print(f"  ids: {', '.join(plan['train_ids'])}", file=out)
    print(f"  snapshots ({_shown(SNAPSHOTS)}): {len(ready)} ready, {len(skipped)} missing"
          + (f" ({', '.join(skipped)}; run --snapshot when IndianKanoon is available)" if skipped else ""), file=out)
    print(f"  optimizer: BootstrapFewShot({', '.join(f'{k}={v}' for k, v in BOOTSTRAP.items())}), metric {plan['metric']}", file=out)
    print(f"  estimated tokens: ~{one_pass:,} per pass over the records (--baseline); ~{plan['estimated_tokens_compile']:,} for --compile "
          f"(upper estimate; GROQ_DAILY_TOKEN_LIMIT applies)", file=out)
    return plan


# ---------- live modes (explicit flags only) ----------

def _eval_environment() -> None:
    """Counts-only telemetry off, traces tagged as offline optimisation, every cache off (a measurement is never a replayed verdict)."""
    os.environ.update({"POSTHOG_API_KEY": "", "LANGFUSE_TRACING_ENVIRONMENT": "eval", "LANGFUSE_TAGS": "dspy",
                       "CITESAFE_VERDICT_CACHE": "0", "CITESAFE_PROPOSITION_CACHE": "0"})


def _target(rec: dict, calls: List[dict]) -> Optional[dict]:
    from src.evals import _matches
    hits = [c for c in calls if _matches(rec["target_citation"], {"reporter": c["citation"].get("reporter"), "docket": c["citation"].get("docket"),
                                                                     "citation": c["citation"].get("raw_text"), "case_name": c["citation"].get("case_name")})]
    return (hits or (calls if len(calls) == 1 else [None]))[0]


def capture_snapshots(records: List[dict], path: Path = SNAPSHOTS) -> Dict[str, dict]:
    """Run each record through the production path up to `verify_citation` and freeze its arguments; the verifier itself is short-circuited
    (APIUnavailable = unresolved), so no verifier model call is made. Stops at once when IndianKanoon refuses the token."""
    from src import graph
    from src.evals import _ik_blocked, run_golden_record
    from src.llm import get_client
    from src.resilience import APIUnavailable
    snapshots = load_snapshots(path)
    deps = graph.Deps(search_fn=None, client=get_client(), doc_fn=None, citedby_fn=None, use_proposition_cache=False)
    real = graph.verify_citation
    for rec in records:
        calls: List[dict] = []

        def record(c, r, client=None, source="LIVE_SCRAPE", test_proposition=True):
            calls.append({"citation": dict(c), "retrieval": dict(r), "source": source, "test_proposition": test_proposition})
            raise APIUnavailable("LLM", "snapshot capture")
        graph.verify_citation = record
        try:
            run_golden_record(rec, deps)
        finally:
            graph.verify_citation = real
        hit = _target(rec, calls)
        print(f"  {rec['id']}: {'frozen' if hit else 'no verify_citation call for the target (not read, or existence-only)'}", flush=True)
        if hit:
            snapshots[rec["id"]] = hit
        if _ik_blocked():
            print(QUOTA_MESSAGE, flush=True)
            break
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(snapshots, default=str), encoding="utf-8")
    return snapshots


def _examples(ready: List[Tuple[dict, dict]]):
    import dspy
    return [dspy.Example(record=rec, citation=s["citation"], retrieval=s["retrieval"], source=s.get("source") or "LIVE_SCRAPE",
                         test_proposition=bool(s.get("test_proposition", True))).with_inputs("citation", "retrieval", "source", "test_proposition")
            for rec, s in ready]


def baseline(ready: List[Tuple[dict, dict]]) -> List[dict]:
    """The uncompiled program on the frozen inputs: per record the two axes, the score and each predictor's answer (finding / opposite /
    stance), so a failure is placed at the model's finding, at the evidence gate or at the second reviewer before anything is compiled."""
    import dspy
    from src.dspy_programs import CitationVerifier, configure
    from src.resilience import APIUnavailable
    configure()
    program, rows = CitationVerifier(), []
    names = {id(p): n for n, p in program.named_predictors()}
    for ex in _examples(ready):
        rec = ex.record
        try:
            with dspy.context(trace=[]):
                pred = program(**ex.inputs())
                steps = [(names.get(id(p), "?"), {k: out.get(k) for k in ("finding", "opposite", "stance", "quotation_accuracy") if k in out.keys()})
                         for p, _inputs, out in dspy.settings.trace]
        except APIUnavailable as e:
            print(f"  {rec['id']}: no answer ({'daily model cap reached' if e.daily_limit else e.reason}); stopping", flush=True)
            break
        score = golden_metric(ex, pred)
        rows.append({"id": rec["id"], "citation": pred.citation, "quotation": pred.quotation, "score": score, "steps": steps})
        print(f"  {rec['id']}: citation={pred.citation} quotation={pred.quotation} score={score:.2f} steps={steps}", flush=True)
    if rows:
        print(f"baseline mean score {sum(r['score'] for r in rows) / len(rows):.3f} over {len(rows)} records", flush=True)
    return rows


def compile_verifier(ready: List[Tuple[dict, dict]], out: Path = COMPILED):
    """BootstrapFewShot on the frozen training records; the compiled program's demos trimmed and saved (state JSON, no LM, no secrets)."""
    import dspy
    from src.dspy_programs import CitationVerifier, configure, trim_demos
    configure()
    compiled = dspy.BootstrapFewShot(metric=golden_metric, **BOOTSTRAP).compile(CitationVerifier(), trainset=_examples(ready))
    trim_demos(compiled)
    out.parent.mkdir(parents=True, exist_ok=True)
    compiled.save(str(out))
    print(f"compiled program saved to {_shown(out)}", flush=True)
    return compiled


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Offline DSPy optimisation of the verifier (dry run unless a flag is given).")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--snapshot", action="store_true", help="freeze the verifier inputs (IndianKanoon + extraction)")
    mode.add_argument("--baseline", action="store_true", help="score the uncompiled program (Groq)")
    mode.add_argument("--compile", action="store_true", help="BootstrapFewShot (Groq)")
    args = ap.parse_args(argv)
    if not (args.snapshot or args.baseline or args.compile):
        dry_run()
        return 0
    from src.evals import _preflight
    missing = _preflight()
    if missing:
        print(f"Not run: missing {missing} (set it in .env; values are never printed).")
        return 2
    _eval_environment()
    records = training_records()
    if args.snapshot:
        capture_snapshots(records)
        return 0
    ready, skipped = pair_snapshots(records, load_snapshots())
    if skipped:
        print(f"skipping {len(skipped)} record(s) without a snapshot: {', '.join(skipped)}")
    if not ready:
        print("Nothing to run: no snapshots (run --snapshot first).")
        return 2
    if args.baseline:
        baseline(ready)
    else:
        compile_verifier(ready)
    return 0


if __name__ == "__main__":
    sys.exit(main())
