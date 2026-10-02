"""Run the real vetting pipeline on a sample brief and save the real results for the homepage product tour.

Usage (needs network + IndianKanoon/LLM keys, takes a few minutes on the free LLM tier):
    python3 scripts/make_showcase.py
Writes citesafe-web/src/data/showcase.json and /tmp/citesafe-showcase.pdf.
"""
import asyncio
import json
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src import config, runs  # noqa: E402
from src.extractor import extract_citations_with_fallback  # noqa: E402
from src.graph import Deps  # noqa: E402
from src.llm import get_client  # noqa: E402
from src.report_pdf import build_pdf  # noqa: E402
from src.vetstream import vet_all  # noqa: E402

config.load_dotenv()

BRIEF = " ".join([
    "Privacy is a fundamental right under Article 21. K.S. Puttaswamy v. Union of India, (2017) 10 SCC 1.",
    "Instant triple talaq (talaq-e-biddat) is unconstitutional. Shayara Bano v. Union of India, (2017) 9 SCC 1.",
    "Indefinite internet shutdowns must be proportionate and open to judicial review. Anuradha Bhasin v. Union of India, (2020) 3 SCC 637.",
    "Section 377 IPC is unconstitutional insofar as it criminalises consensual adult same-sex conduct. Navtej Singh Johar v. Union of India, (2018) 10 SCC 1.",
    "Parliament cannot destroy the basic structure of the Constitution. Kesavananda Bharati v. State of Kerala, (1973) 4 SCC 225.",
    "Guidelines are needed to prevent sexual harassment at the workplace. Vishaka v. State of Rajasthan, (1997) 6 SCC 241.",
    "Article 21 is satisfied by any procedure laid down by law, however arbitrary. Maneka Gandhi v. Union of India, (1978) 1 SCC 248.",
    "The police may refuse to register an FIR at their discretion even where a cognizable offence is disclosed. Lalita Kumari v. Govt. of U.P., (2014) 2 SCC 1.",
    "Delay in filing a written statement in a commercial suit is condonable up to 180 days. Dhanraj Bearings Ltd. v. Mohan Lal Kapoor, 2022:DHC:91234.",
    "An unregistered arbitration agreement binds third parties who never signed it. Meridian Holdings Pvt. Ltd. v. Union of India, (2021) 14 SCC 982.",
    "Courts may award exemplary costs for AI-generated pleadings without any notice. Anil Verma v. State of Haryana, (2019) 22 SCC 455.",
])


async def main() -> None:
    d = Deps(client=get_client(), db_path=Path(tempfile.mkdtemp()) / "showcase.db")
    from src import db
    db.init_db(d.db_path)
    citations = extract_citations_with_fallback(BRIEF, client=d.client)
    print(f"extracted {len(citations)} citations", flush=True)

    async def emit(e):
        if e["type"] == "citation_resolved":
            print("  ", e["data"]["verdict"], "|", e["data"]["citation"], flush=True)
        elif e["type"] == "citation_unresolved":
            print("   UNRESOLVED |", e["name"], e["reason"], flush=True)

    verdicts, unresolved = await vet_all(citations, d, emit)
    order = {c["id"]: i for i, c in enumerate(citations)}
    verdicts.sort(key=lambda v: order[v["id"]])
    summary = runs.summarize(verdicts)
    run = {
        "run_id": "sample-brief", "status": "completed", "title": "Sample brief: constitutional writ petition",
        "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
        "completed_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
        "citations_total": len(citations), "score": summary["score"], "domain": "a writ petition",
        "counts": {"good": summary["good"], "misquoted": summary["misquoted"], "fabricated": summary["fabricated"],
                   "unresolved": len(unresolved)},
        "verdicts": verdicts, "unresolved": unresolved, "summary": summary,
    }
    out = ROOT / "citesafe-web" / "src" / "data" / "showcase.json"
    out.write_text(json.dumps(run, indent=2, ensure_ascii=False))
    Path("/tmp/citesafe-showcase.pdf").write_bytes(build_pdf(run))
    print(f"score {summary['score']} | {summary} | unresolved {len(unresolved)}", flush=True)


asyncio.run(main())
