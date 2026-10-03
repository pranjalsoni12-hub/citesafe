"""Explain every decision for a brief, live: python3 scripts/probe.py path/to/brief.(txt|pdf|docx)  (or pipe text on stdin).

Prints, per citation: the parsed case name, every IndianKanoon / web query sent, and the final status with its evidence.
Needs the same keys as the API (IndianKanoon, Groq, optionally SERPER_API_KEY). Never prints a key."""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import cachecheck, db, retriever  # noqa: E402
from src.compilation import parse_compilation  # noqa: E402
from src.documents import load_document  # noqa: E402
from src.extractor import sanitize_case_name  # noqa: E402
from src.graph import Deps, vet_citation  # noqa: E402
from src.llm import get_client  # noqa: E402
from src.vetstream import verdict_dict  # noqa: E402


def main() -> None:
    args = sys.argv[1:]
    db_path = None
    if "--db" in args:
        i = args.index("--db")
        db_path = Path(args[i + 1])
        del args[i: i + 2]
    src = args[0] if args else "-"
    data = sys.stdin.buffer.read() if src == "-" else Path(src).read_bytes()
    doc = load_document("brief.txt" if src == "-" else Path(src).name, data)
    parsed = parse_compilation(doc)
    print(f"document: hierarchy={parsed.hierarchy}, citations={len(parsed.citations)}\n")
    queries = []
    real_default, real_web = retriever.default_search, retriever.web_search

    def spy_default(q):
        queries.append(("IK ", q))
        return real_default(q)

    def spy_web(q):
        queries.append(("WEB", q))
        return real_web(q)

    retriever.default_search, retriever.web_search = spy_default, spy_web
    tmp = db_path or Path(tempfile.mkdtemp()) / "probe.db"
    db.init_db(tmp)
    deps = Deps(client=get_client(), db_path=tmp)
    for c in parsed.citations:
        c = {**c, "case_name": sanitize_case_name(c["case_name"])}
        queries.clear()
        cachecheck.REJECTED.clear()
        kind, payload, _ = vet_citation(c, deps, fresh=True)
        print(f"[{c['serial_no']}] {c['case_name'] or '(no case name)'}  |  {c['reporter']}  |  court: {c['court']}")
        for src_, q in queries:
            print(f"      {src_} {q}")
        for why in cachecheck.REJECTED:
            print(f"      CACHE REJECTED AND PURGED: {why}")
        if kind == "verdict":
            v = verdict_dict(c, payload)
            print(f"      => {v['verdict']}  evidence={v['evidence']}")
            print(f"         {(v['reason'] or '')[:200]}")
        else:
            print(f"      => no verdict ({payload})")
        print()


if __name__ == "__main__":
    main()
