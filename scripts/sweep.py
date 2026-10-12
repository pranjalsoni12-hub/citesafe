"""Live regression sweep: 17 real authorities must be Verified, 8 fabricated citations must be Fabricated, and the Sunbeam trap (a real case
whose judgment is not indexed) must stay Semi-Verified. Needs INDIANKANOON_API_TOKEN and a model key; spends real API calls.

    python3 scripts/sweep.py
"""
import os
import pathlib
import sys
import tempfile
import time

os.environ["CITESAFE_VERDICT_CACHE"] = "0"   # no in-memory verdict cache: every item is judged live
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src import config, db  # noqa: E402
from src.extractor import extract_citations  # noqa: E402
from src import retriever  # noqa: E402
from src.commentary import add_commentary  # noqa: E402
from src.graph import Deps, vet_entity  # noqa: E402
from src.llm import get_client
from src.vetstream import verdict_dict  # noqa: E402

config.load_dotenv()

REAL = [
    ("Maneka Gandhi v. Union of India, (1978) 1 SCC 248", "Personal liberty under Article 21 can be curtailed only by a procedure that is fair, just and reasonable."),
    ("K.S. Puttaswamy v. Union of India, (2017) 10 SCC 1", "The right to privacy is a fundamental right under Article 21 of the Constitution."),
    ("Shayara Bano v. Union of India, (2017) 9 SCC 1", "The practice of talaq-e-biddat (instant triple talaq) is unconstitutional."),
    ("Anuradha Bhasin v. Union of India, (2020) 3 SCC 637", "Indefinite suspension of internet services is impermissible and orders must satisfy the test of proportionality."),
    ("Vishaka v. State of Rajasthan, (1997) 6 SCC 241", "In the absence of legislation the Court laid down guidelines to prevent sexual harassment of women at the workplace."),
    ("Kesavananda Bharati v. State of Kerala, (1973) 4 SCC 225", "Parliament cannot amend the Constitution so as to destroy its basic structure."),
    ("Lalita Kumari v. Govt. of U.P., (2014) 2 SCC 1", "Registration of an FIR is mandatory under Section 154 CrPC when the information discloses a cognizable offence."),
    ("Navtej Singh Johar v. Union of India, (2018) 10 SCC 1", "Section 377 IPC is unconstitutional insofar as it criminalises consensual sexual conduct between adults."),
    ("S.R. Bommai v. Union of India, (1994) 3 SCC 1", "The President's power under Article 356 to dismiss a state government is subject to judicial review and secularism is part of the basic structure."),
    ("Indra Sawhney v. Union of India, AIR 1993 SC 477", "Reservation under Article 16(4) must not exceed fifty per cent and the creamy layer is excluded."),
    ("Associate Builders v. Delhi Development Authority, (2015) 3 SCC 49", "An arbitral award may be set aside if it is patently illegal or contrary to the fundamental policy of Indian law."),
    ("Gabriel India Ltd. v. CIT, (1993) 203 ITR 108 (Bom)", ""),
    ("Vodafone International Holdings B.V. v. Union of India, (2012) 6 SCC 6", "The indirect transfer of shares of a foreign company holding Indian assets was not taxable in India under the law as it then stood."),
    ("Olga Tellis v. Bombay Municipal Corporation, (1985) 3 SCC 545", "The right to livelihood is part of the right to life under Article 21."),
    ("Bachan Singh v. State of Punjab, (1980) 2 SCC 684", "The death penalty is constitutional and is to be imposed only in the rarest of rare cases."),
    ("Mohd. Ahmed Khan v. Shah Bano Begum, (1985) 2 SCC 556", "A divorced Muslim woman is entitled to maintenance under Section 125 CrPC."),
    ("M.C. Mehta v. Union of India, (1987) 1 SCC 395", "Absolute liability applies to enterprises engaged in hazardous or inherently dangerous activities."),
]
CLAIM = "The Court held that the assessee is entitled to the relief claimed."
FAKE = [
    "Quasar Traders v. Union of India, (2021) 14 SCC 982",
    "Bharat Logistics Pvt. Ltd. v. State of Maharashtra, (2019) 7 SCC 4412",
    "Rao Infra Ltd. v. Union of India, AIR 2016 SC 9911",
    "National Freight Corridors Ltd. v. Union of India, 2024 SCC OnLine Del 4471",
    "Zenith Exports v. CIT, (2012) 345 ITR 901 (Del)",
    "Orion Steels v. Union of India, MANU/SC/7771/2019",
    "Maneka Gandhi v. Union of India, (1985) 9 SCC 999",
    "Associate Builders v. Delhi Development Authority, (2009) 3 SCC 49",
]
# (brief text, expected discrepancy kind, the suggestion must end with): three typo shapes, none of them a fake
TYPOS = [
    ("Clasic Moters Ltd. v. Maruti Udyog Ltd., 56 (1997) DLT 166", "external", "Maruti Udyog Ltd., 65 (1997) DLT 166"),   # name AND volume
    ("National Insurance Co. Ltd. v. Bogara Polifab Pvt. Ltd., (2009) 1 SCC 267", "name", "Boghara Polyfab Pvt. Ltd., (2009) 1 SCC 267"),   # name only
    # volume only. KNOWN LIMIT: IndianKanoon's header for this judgment prints only 'AIRONLINE 2006 SC 210' (no SCC citation), so there is no
    # evidence to suggest from; it must at least never be called Fabricated. (None, "") = no suggestion expected.
    ("Ambica Construction v. Union of India, (2006) 14 SCC 475", None, ""),
]
TRAP = ("CIT v. Sunbeam Auto Ltd., (2011) 332 ITR 167 (Del)", "The Delhi High Court recognized that an assessee may claim relief.")


CACHED: list = []   # anything that reports it came from a cache fails the sweep


def run(text, claim, typo=False):
    """One live vet in a brand-new, empty database (so no earlier item can feed a later one). Returns (verdict dict | None, status, seconds)."""
    path = pathlib.Path(tempfile.mkdtemp()) / "sweep.db"
    db.init_db(path)
    assert db.get_precedent(db.make_cache_key("x", "y"), path) is None and db.get_alias("y", path) is None   # empty
    deps = Deps(client=get_client(), db_path=path)
    c = extract_citations(text)[0]
    if claim:
        c = {**c, "claimed_holding": claim}
    t = time.time()
    kind, v, _ = vet_entity(c, [c["reporter"]], deps, fresh=bool(claim))   # the path real runs take (typo recovery included)
    if kind == "verdict" and (v.get("source") == "CACHE" or (v.get("evidence") or {}).get("from_cache")):
        CACHED.append(text)
    card = None
    if kind == "verdict":   # the card as the app builds it, with its commentary links (one real Serper search per non-fabricated case)
        card = verdict_dict(c, v)
        if retriever.web_search_configured() and card["verdict"] != "FABRICATED_PRECEDENT":
            add_commentary(card, retriever.web_search)
        v = {**v, "_card": card}
    return (v if kind == "verdict" else None), (v["status"] if kind == "verdict" else f"UNRESOLVED:{v}"), time.time() - t


def main() -> int:
    print("verdict cache OFF (CITESAFE_VERDICT_CACHE=0); a fresh, empty database per citation", flush=True)
    bad_real, bad_fake, banners = [], [], []
    for text, claim in REAL:
        v, status, secs = run(text, claim)
        flag = (v or {}).get("discrepancy") or {}
        links = (((v or {}).get("_card") or {}).get("analysis") or {}).get("external_resources", {}).get("commentary_and_analysis", [])
        print(f"real  {status:<22} {text} ({secs:.0f}s)  [links: {len(links)}]{'  [banner: ' + flag['kind'] + ']' if flag else ''}", flush=True)
        if status != "VERIFIED_GOOD_LAW":
            bad_real.append(text)
        if flag.get("kind") in ("name", "external"):
            banners.append(text)   # a spurious typo banner on a correctly cited real case
    for text in FAKE:
        v, status, secs = run(text, CLAIM)
        print(f"fake  {status:<22} {text} ({secs:.0f}s)", flush=True)
        if status != "FABRICATED_PRECEDENT":
            bad_fake.append((text, status))
    v, status, secs = run(*TRAP)
    print(f"trap  {status:<22} {TRAP[0]} ({secs:.0f}s)", flush=True)
    trap_ok = status == "UNVERIFIED_REFERENCE"
    bad_typo = []
    for text, kind_expected, tail in TYPOS:
        v, st, secs = run(text, CLAIM)
        d = (v or {}).get("discrepancy") or {}
        sug = d.get("suggested_citation")
        print(f"typo  {st:<22} {text} -> [{d.get('kind')}] {sug} ({secs:.0f}s)", flush=True)
        if d.get("kind") != kind_expected or not (sug or "").endswith(tail) or st == "FABRICATED_PRECEDENT":
            bad_typo.append(text)
    print(f"\nREAL not green: {len(bad_real)} of {len(REAL)}")
    print(f"REAL with a spurious typo banner: {banners}")
    print(f"FAKE passed as green: {sum(1 for _, s in bad_fake if s in ('VERIFIED_GOOD_LAW', 'MISQUOTED_JUDGMENT'))} of {len(FAKE)}")
    print(f"FAKE not red: {bad_fake}")
    print(f"TYPO shapes not recovered: {bad_typo}")
    print(f"Served from a cache: {CACHED}")
    return 0 if not (bad_real or bad_fake or banners or bad_typo or CACHED) and trap_ok else 1


if __name__ == "__main__":
    sys.exit(main())
