"""Calibrate SCENARIO_A_THRESHOLD: lexical similarity of a proposition against the judgment that carries it (positive) and against an unrelated
judgment (negative). Live: needs the IndianKanoon token (a few document fetches). Usage: python3 scripts/calibrate_case_assist.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import case_assist, retrieval   # noqa: E402
from src.retriever import default_search, fetch_doc_text   # noqa: E402

# (case to search, proposition that case carries)
POSITIVE = [
    ("Ambica Construction vs Union Of India", "In a running account the limitation period for a claim begins only when the account is closed and the final bill is settled."),
    ("Inder Singh Rekhi vs Delhi Development Authority", "A claim for a running account contract accrues limitation from the date of final settlement and payment of the account."),
    ("Maneka Gandhi vs Union Of India", "The procedure established by law under Article 21 must be fair, just and reasonable and not arbitrary."),
    ("Vishaka vs State Of Rajasthan", "In the absence of legislation, the guidelines laid down by the Court on sexual harassment at the workplace hold the field."),
    ("Lalita Kumari vs Government Of Uttar Pradesh", "Registration of an FIR is mandatory under Section 154 CrPC when the information discloses a cognizable offence."),
]


def fetch(name):
    hit = next((h for h in default_search(name) if "indiankanoon.org/doc/" in h["href"]), None)
    return fetch_doc_text(hit["href"]) if hit else None


def main():
    docs = {n: fetch(n) for n, _ in POSITIVE}
    pos, neg = [], []
    for i, (n, claim) in enumerate(POSITIVE):
        other = docs[POSITIVE[(i + 1) % len(POSITIVE)][0]]
        for label, text, bucket in (("own", docs[n], pos), ("other", other, neg)):
            b = retrieval.best_paragraph(text or "", claim)
            s = b["similarity"] if b else 0.0
            bucket.append(s)
            print(f"{label:6} {s:.3f}  {n}")
    print(f"\npositives min {min(pos):.3f}  negatives max {max(neg):.3f}  current threshold {case_assist.SCENARIO_A_THRESHOLD}")
    print(f"midpoint {(min(pos) + max(neg)) / 2:.3f}")


if __name__ == "__main__":
    main()
