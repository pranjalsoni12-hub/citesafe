"""Langfuse trace audit loop: one SYNTHETIC verification run -> the trace fetched back -> audited against the best-practices checklist.

    python3 scripts/trace_audit.py run          send one synthetic run (needs the LANGFUSE_* keys in .env), then audit it
    python3 scripts/trace_audit.py audit RUN_ID audit a run already sent (the Langfuse session id is the run id)

What is real: the pipeline (`runs.run_worker`, `vet_all`, `OpenAICompatClient`, `tracing`) and the Langfuse export.
What is faked: IndianKanoon (search and documents), the Groq HTTP layer (so no model tokens are spent), Mem0, PostHog, Serper.
The brief names two public cases and carries a LEAK PROBE string; the audit fails if the probe, a case name or the e-mail appears anywhere in
the fetched trace. One model call fails with a 429-style error whose MESSAGE carries the probe, to prove error logging records the class only.
The trace lands in environment `audit` with the tag `synthetic-audit`: never in production dashboards. Token usage is fabricated (200/40/240).
"""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import config  # noqa: E402

config.load_dotenv()   # the Langfuse keys; everything else below is overridden for this process only

PROBE = "ZZ-LEAK-PROBE-7431"
EMAIL = "audit.user@example.test"
BRIEF = (f"Liberty includes travel abroad ({PROBE}). Maneka Gandhi v. Union of India, (1978) 1 SCC 248. "
         "Delay is condonable up to 180 days. Dhanraj Bearings Ltd. v. Mohan Lal Kapoor, 2022:DHC:91234.")
JUDGMENT = ("Article 21 protects personal liberty. " * 30) + "The right to travel abroad is part of personal liberty under Article 21. " * 3
LEAK_WORDS = [PROBE, "Maneka", "Gandhi", "Dhanraj", "Bearings", "Kapoor", "Liberty", "travel abroad", "Article 21", EMAIL, "example.test", "audit.user"]
VERBS = {"run", "scan", "assist", "vet", "retrieve", "verify", "generate", "judge", "audit", "assist", "scan", "fortify", "classify", "parse", "search", "fetch", "check"}


def isolate() -> None:
    """Keep this process away from every service except Langfuse."""
    for k in ("POSTHOG_API_KEY", "POSTHOG_HOST", "MEM0_API_KEY", "INDIANKANOON_API_TOKEN", "SERPER_API_KEY", "GROQ_API_KEY", "GEMINI_API_KEY",
              "GOOGLE_API_KEY", "ADMIN_EMAILS", "CITESAFE_FORTIFY_ALL", "LANGFUSE_CAPTURE_CONTENT", "LANGFUSE_SAMPLE_RATE"):
        os.environ[k] = ""
    os.environ.update(LANGFUSE_TRACING_ENVIRONMENT="audit", LANGFUSE_TAGS="synthetic-audit", RAILWAY_GIT_COMMIT_SHA="audit00",
                      SESSION_SECRET="audit-session-secret-0123456789abcdef0123456789", GOOGLE_CLIENT_ID="audit-client-id",
                      ENCRYPTION_KEY="AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8=", CITESAFE_NO_SHADCN="1", CITESAFE_PACING_S="0")


def creds() -> bool:
    return all((config.secret(k) or "").strip() for k in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY"))


def send_run() -> str:
    """One synthetic run through the real API pipeline; returns the run id (= the Langfuse session id)."""
    isolate()
    from fastapi.testclient import TestClient

    import api
    from src import memory, resilience, tracing
    from tests.conftest import FakeMemory
    from tests.test_api import Client, fake_google, login, search, stream

    memory.set_client(FakeMemory())

    class RateLimitError(Exception):
        status_code = 429

    class Groq:
        """The Groq HTTP layer: answers like the API tests' fake model; the FIRST call fails with a 429 whose message carries the probe."""

        def __init__(self):
            self.chat, self.completions, self.brain, self.calls = self, self, Client(), 0

        def create(self, **kw):
            self.calls += 1
            if self.calls == 1:
                raise RateLimitError(f"rate limit reached for {PROBE}")
            text = self.brain.generate_content(model=kw["model"], contents=kw["messages"][-1]["content"], config=None).text
            usage = type("U", (), {"prompt_tokens": 200, "completion_tokens": 40, "total_tokens": 240})()
            msg = type("M", (), {"content": text})()
            return type("R", (), {"choices": [type("C", (), {"message": msg})()], "usage": usage})()

    import tempfile

    from src.llm import OpenAICompatClient
    resilience._sleep = lambda s: None   # the retry delay is not what this audit measures
    state = {"client": OpenAICompatClient("synthetic", openai_client=Groq()), "search_fn": search, "doc_fn": lambda url: JUDGMENT, "citedby_fn": lambda q: [],
             "db_path": Path(tempfile.mkdtemp()) / "audit.db"}
    api.app.dependency_overrides[api.get_deps] = lambda: state
    api.app.dependency_overrides[api.get_google_verifier] = lambda: fake_google
    try:
        with TestClient(api.app) as c:
            events, _ = stream(c, login(c, EMAIL), BRIEF)
    finally:
        api.app.dependency_overrides.clear()
    tracing.flush()
    done = [e for e in events if e["type"] == "completed"]
    run_id = next(e["run_id"] for e in events if e["type"] == "run_started")
    print(f"sent: run {run_id}; events={len(events)}; completed={bool(done)}")
    return run_id


def cli(*args: str) -> str:
    env = dict(os.environ)
    env["LANGFUSE_HOST"] = config.secret("LANGFUSE_HOST") or config.secret("LANGFUSE_BASE_URL") or ""
    r = subprocess.run(["npx", "--yes", "langfuse-cli", *args], env=env, capture_output=True, text=True, timeout=240)
    return r.stdout if r.returncode == 0 else r.stdout + r.stderr


def fetch(run_id: str, expect: int = 8, wait: int = 150) -> list:
    """The session's observations from Langfuse (the CLI), polling until ingestion catches up."""
    end, rows = time.time() + wait, []
    while time.time() < end:
        out = cli("api", "observations", "list", "--session-id", run_id, "--environment", "audit", "--limit", "200",
                  "--fields", "core,basic,io,metadata,model,usage,trace_context")
        try:
            data = json.loads(out)
            rows = data.get("data", data) if isinstance(data, dict) else data
        except ValueError:
            rows = []
        if len(rows) >= expect:
            time.sleep(8)   # the stragglers (follow-on spans, scores)
            out = cli("api", "observations", "list", "--session-id", run_id, "--environment", "audit", "--limit", "200",
                      "--fields", "core,basic,io,metadata,model,usage,trace_context")
            return (lambda d: d.get("data", d) if isinstance(d, dict) else d)(json.loads(out))
        time.sleep(6)
    return rows


def name_ok(name: str) -> bool:
    return bool(name) and name.split("-")[0] in VERBS and not re.search(r"\d", name) and "gpt" not in name and "llama" not in name


def audit(run_id: str, rows: list) -> int:
    results = []

    def check(label, ok, detail=""):
        results.append((label, bool(ok), detail))
    ids = {r["id"]: r for r in rows}
    roots = [r for r in rows if r.get("isRootObservation") or not r.get("parentObservationId")]
    gens = [r for r in rows if r.get("type") == "GENERATION"]
    names = sorted({r["name"] for r in rows})
    check("observations arrived", len(rows) >= 8, f"{len(rows)} observations, names: {', '.join(names)}")
    check("one trace, one root", len({r["traceId"] for r in rows}) == 1 and len(roots) == 1, f"roots: {[r['name'] for r in roots]}")
    check("tree: every parent exists", all(not r.get("parentObservationId") or r["parentObservationId"] in ids for r in rows))

    def depth(r):
        d = 0
        while r.get("parentObservationId") in ids:
            r, d = ids[r["parentObservationId"]], d + 1
        return d
    check("tree: generations nest under the step that made them", gens and all(depth(g) >= 3 for g in gens), f"depths {[depth(g) for g in gens]}")
    types = {r["name"]: r["type"] for r in rows}
    check("types: llm-calls are GENERATION, lookups RETRIEVER",
          all(t == "GENERATION" for n, t in types.items() if "completion" in n) and all(t == "RETRIEVER" for n, t in types.items() if "retrieve" in n), str(types))
    check("names: verb-first, no model name, no ids", all(name_ok(n) for n in names), str([n for n in names if not name_ok(n)]))
    check("generations carry the model", gens and all(g.get("model") for g in gens), str({g.get("model") for g in gens}))
    usage = [g.get("usageDetails") or {} for g in gens]
    check("generations carry input / output / total tokens", gens and all({"input", "output", "total"} <= set(u) for u in usage if u), str(usage[:2]))
    check("generations carry model parameters", all(g.get("modelParameters") for g in gens))
    used = [g for g in gens if g.get("usageDetails")]   # a failed attempt reports no tokens, so it has no cost
    check("cost is calculated on every generation that reports usage (0 is valid: Groq free tier)", used and all(g.get("totalCost") is not None for g in used),
          f"totalCost {[g.get('totalCost') for g in used][:3]} (needs a model definition in the project)")
    check("environment is 'audit' everywhere", all(r.get("environment") == "audit" for r in rows))
    check("release is set", all(r.get("release") == "audit00" for r in rows), str({r.get("release") for r in rows}))
    check("session id = run id on every observation", all(r.get("sessionId") == run_id for r in rows))
    check("user is a hash, never the e-mail", all(r.get("userId") and "@" not in r["userId"] for r in rows), str({r.get("userId") for r in rows}))
    tags = {t for r in rows for t in (r.get("tags") or [])}
    check("tags: synthetic-audit and mode", {"synthetic-audit", "mode:full"} <= tags, str(sorted(tags)))
    errors = [r for r in rows if r.get("level") == "ERROR"]
    check("error logging: the failed call is ERROR with class and code only", any(r.get("statusMessage") == "RateLimitError 429" for r in errors),
          str([(r["name"], r.get("statusMessage")) for r in errors]))
    check("no noise spans (http, db)", not [n for n in names if re.search(r"http|sql|sqlite|request", n, re.I)])
    scores = []
    for _ in range(8):   # scores are ingested a little after the spans; they are attached to the TRACE (the session filter is for session scores)
        try:
            scores = json.loads(cli("api", "scores", "list", "--trace-id", rows[0]["traceId"], "--name", "integrity-score", "--limit", "10"))
            scores = scores.get("data", scores)
        except (ValueError, IndexError, KeyError):
            scores = []
        if scores:
            break
        time.sleep(5)
    check("the integrity score is attached to the trace as a numeric score", any(sc_.get("dataType") == "NUMERIC" for sc_ in scores),
          str([(x.get("name"), x.get("value")) for x in scores]))
    dump = json.dumps(rows, default=str) + json.dumps(scores, default=str)
    leaked = [w for w in LEAK_WORDS if w.lower() in dump.lower()]
    check("PRIVACY: no brief text, case name, probe or e-mail anywhere in the trace", not leaked, f"found: {leaked}")
    root = roots[0] if roots else {}
    check("root input / output: a counts-only summary, integers and fixed words", bool(re.fullmatch(r'"?verify \d+ citations? \((?:full|existence_only)\)"?', str(root.get("input") or "")))
          and bool(re.fullmatch(r'"?\d+ citations? \(\d+ verified, \d+ misquoted, \d+ fabricated, \d+ unresolved\)(?: \u00b7 score \d+)?"?', str(root.get("output") or ""))),
          f"input={root.get('input')!r} output={root.get('output')!r}")
    width = max(len(label) for label, _, _ in results)
    for label, ok, detail in results:
        print(f"{'PASS' if ok else 'FAIL'}  {label.ljust(width)}  {detail[:170]}")
    failed = [label for label, ok, _ in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks pass" + (f"; failing: {failed}" if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "run"
    if not creds():
        sys.exit("LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY are not set in .env")
    run = send_run() if cmd == "run" else sys.argv[2]
    sys.exit(audit(run, fetch(run)))
