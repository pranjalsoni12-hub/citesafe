"""Calibrate SCENARIO_A_THRESHOLD: lexical similarity of a proposition against the judgment that carries it (positive) and against an unrelated
judgment (negative). Live: needs the IndianKanoon token (a few document fetches). Usage: python3 scripts/calibrate_case_assist.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import case_assist, retrieval   # noqa: E402
from src.retriever import default_search, fetch_doc_text   # noqa: E402

# (case to search, proposition that case carries)
POSITIVE = [
    ("Ambica Construction vs Union Of India", "A no-claim certificate clause does not operate as an absolute bar to a contractor pursuing genuine claims where the undertaking or discharge voucher is shown to have been obtained under coercion or economic duress."),
    ("Inder Singh Rekhi vs Delhi Development Authority", "In a running-account construction contract, the period of limitation does not begin to run until the final bill is prepared or unequivocally denied by the employer, as a dispute only arises upon a clear assertion and denial."),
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
        for j, (m, _) in enumerate(POSITIVE):
            b = retrieval.best_paragraph(docs[m] or "", claim)
            s = b["similarity"] if b else 0.0
            (pos if i == j else neg).append(s)
            print(f"{'own' if i == j else 'cross':6} {s:.3f}  claim[{n.split(' vs')[0]}] vs judgment[{m.split(' vs')[0]}]")
    print(f"\npositives min {min(pos):.3f}  negatives max {max(neg):.3f}  current threshold {case_assist.SCENARIO_A_THRESHOLD}")
    print(f"midpoint {(min(pos) + max(neg)) / 2:.3f}")


if __name__ == "__main__":
    main()
