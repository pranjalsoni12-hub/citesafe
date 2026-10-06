"""Indian legal party-name acronyms and abbreviations, so 'Gabriel India Ltd. v. CIT' can find
'Gabriel India Ltd vs Commissioner Of Income Tax'. Table-driven and deterministic.

Each acronym maps to a list of real-world full forms (e.g. ONGC appears as both 'Oil & Natural Gas Commission'
in older titles and 'Oil and Natural Gas Corporation' in newer ones).
"""
import re
from itertools import product
from typing import Dict, List

MAX_VARIANTS = 4  # raw + at most three expansions: each variant is a paced search call

# keys are lower-case with punctuation removed ("pr cit" for "Pr. CIT")
ACRONYMS: Dict[str, List[str]] = {
    # tax / regulatory
    "cit": ["commissioner of income tax"],
    "pcit": ["principal commissioner of income tax"],
    "pr cit": ["principal commissioner of income tax"],
    "addl cit": ["additional commissioner of income tax"],
    "ito": ["income tax officer"],
    "acit": ["assistant commissioner of income tax"],
    "dcit": ["deputy commissioner of income tax"],
    "cce": ["commissioner of central excise"],
    "cst": ["commissioner of service tax"],
    "dgft": ["directorate general of foreign trade"],
    # government and authorities
    "uoi": ["union of india"],
    "gnctd": ["government of national capital territory of delhi", "government of nct of delhi"],
    "govt": ["government"],
    "nhai": ["national highways authority of india"],
    "dda": ["delhi development authority"],
    "ntpc": ["national thermal power corporation"],
    "ongc": ["oil and natural gas corporation", "oil and natural gas commission"],
    "bhel": ["bharat heavy electricals"],
    "sail": ["steel authority of india"],
    "fci": ["food corporation of india"],
    # states
    "mp": ["madhya pradesh"], "up": ["uttar pradesh"], "mah": ["maharashtra"], "ap": ["andhra pradesh"],
    "tn": ["tamil nadu"], "hp": ["himachal pradesh"], "wb": ["west bengal"], "jk": ["jammu and kashmir"],
    "j and k": ["jammu and kashmir"],
    # companies / banking
    "roc": ["registrar of companies"],
    "nclt": ["national company law tribunal"],
    "nclat": ["national company law appellate tribunal"],
    "sbi": ["state bank of india"],
    "pnb": ["punjab national bank"],
    "bob": ["bank of baroda"],
}
_KEYS_BY_LENGTH = sorted(ACRONYMS, key=len, reverse=True)  # longest first: "pr cit" before "cit"


def _clean(s: str) -> str:
    s = s.lower().replace("&", " and ")
    s = re.sub(r"(?<=\b[a-z])\.(?=[a-z]\b)", "", s)  # "m.p." -> "mp"
    s = re.sub(r"[.,()]", " ", s)
    return " ".join(s.split())


def _raw_pattern(key: str) -> "re.Pattern[str]":
    parts = [r"\.?".join(re.escape(c) for c in w) if len(w) <= 4 else re.escape(w) for w in key.split()]
    return re.compile(r"(?<![A-Za-z])" + r"\.?\s*".join(parts) + r"\.?(?![A-Za-z])", re.I)


def _find(clean: str, original: str = "") -> List[str]:
    """Acronym keys present in a cleaned name, as whole words, longest first, non-overlapping. Two-letter
    state abbreviations (mp, up, ap...) only count when written in capitals in the original ('M.P.', 'UP')."""
    found: List[str] = []
    work = f" {clean} "
    for key in _KEYS_BY_LENGTH:
        pat = f" {key} "
        if pat not in work:
            continue
        if len(key) <= 2 and original:
            m = _raw_pattern(key).search(original)
            if not m or m.group(0).strip(". ") != m.group(0).strip(". ").upper():
                continue
        found.append(key)
        work = work.replace(pat, "  ")
    return found


_SMALL = {"of": "of", "and": "and", "the": "the"}


def _nice(s: str) -> str:
    return " ".join(_SMALL.get(w, w.capitalize()) for w in s.split())


def resolved_acronyms(name: str) -> List[Dict[str, str]]:
    """[{'raw': 'CIT', 'expanded': 'Commissioner of Income Tax'}] for the acronyms in a party name."""
    out = []
    for key in _find(_clean(name), name):
        m = _raw_pattern(key).search(name)
        out.append({"raw": (m.group(0) if m else key.upper()).strip(" ,"), "expanded": _nice(ACRONYMS[key][0])})
    return out


def expand_name(name: str) -> List[str]:
    """The name as written, then variants with every acronym spelled out (at most MAX_VARIANTS in all)."""
    raw = " ".join(name.split())
    clean = _clean(name)
    keys = _find(clean, name)
    variants = [raw]
    if keys:
        options = [[(key, form) for form in ACRONYMS[key]] for key in keys]
        for combo in product(*options):
            text = f" {clean} "
            for key, form in combo:
                text = text.replace(f" {key} ", f" {form} ", 1)
            v = " ".join(text.split())
            if v not in variants and v != clean:
                variants.append(v)
            if len(variants) >= MAX_VARIANTS:
                break
    return variants[:MAX_VARIANTS]


# Abbreviations IndianKanoon uses in titles ("Commr.Of I.T-I.Mumbai"): spelled out on BOTH sides before names are compared.
_ABBR_WORDS = {
    "commr": "commissioner", "commnr": "commissioner", "comm": "commissioner", "commsr": "commissioner",
    "pr": "principal", "dy": "deputy", "asst": "assistant", "addl": "additional", "jt": "joint",
    "govt": "government", "dept": "department", "corpn": "corporation", "co": "company", "ltd": "limited",
    "ind": "industries", "inds": "industries", "assn": "association", "dir": "director", "dist": "district",
}


def normalise_abbreviations(text: str) -> str:
    """'Commr.Of I.T-I.Mumbai' -> 'commissioner of income tax i mumbai' (lower-case, punctuation removed)."""
    s = (text or "").lower().replace("&", " and ")
    s = re.sub(r"\b([a-z])\.(?=[a-z]\b)", r"\1", s)      # 'i.t' -> 'it' ('c.i.t' -> 'cit')
    s = re.sub(r"[^a-z0-9]+", " ", s)
    words = [_ABBR_WORDS.get(w, w) for w in s.split()]
    out: List[str] = []
    for i, w in enumerate(words):
        if w == "it" and (i == 0 or words[i - 1] in ("of", "commissioner", "officer", "principal", "deputy", "assistant", "additional", "joint")):
            out.extend(["income", "tax"])   # 'I.T.' only in the revenue-title position, never the pronoun
        else:
            out.append(w)
    return " ".join(out)
