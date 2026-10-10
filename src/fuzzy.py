"""Fuzzy party-name matching for typo recovery (stdlib only, deterministic). A misspelt party ('Clasic Moters') should still find the real
judgment, but only when EVERY distinctive word of each side has a close counterpart; a loose match must never rescue an invented case."""
import re
from difflib import SequenceMatcher
from typing import Set

from src.entities import party_key
from src.retriever import split_parties

THRESHOLD = 0.80
_DATE_TAIL = re.compile(r"\s+on\s+\d{1,2}\s+[A-Za-z]+,?\s+\d{4}.*$", re.I)


def name_similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, a.lower(), b.lower()).ratio()


def _side_matches(cited: Set[str], found: Set[str]) -> bool:
    if not cited or not found:
        return False
    best = [max(name_similarity(t, f) for f in found) for t in cited]
    covered = sum(1 for f in found if max(name_similarity(t, f) for t in cited) >= THRESHOLD)
    return min(best) >= THRESHOLD and covered * 2 >= len(found)   # every cited word is close to a title word, and the title is not mostly unexplained


def clean_hit_title(title: str) -> str:
    """'National Insurance Co. Ltd vs M/S. Boghara Polyfab Pvt.Ltd on 18 September, 2008' -> 'National Insurance Co. Ltd. v. Boghara Polyfab Pvt. Ltd.'"""
    t = _DATE_TAIL.sub("", (title or "").strip())
    t = re.sub(r"\bM/S\.?\s*", "", t, flags=re.I)                   # 'M/S.' is a prefix of the register, not part of the name
    t = re.sub(r"\b(Pvt|Co|Corp)\.(?=\S)", r"\1. ", t)               # 'Pvt.Ltd' -> 'Pvt. Ltd'
    t = re.sub(r"\b(Ltd|Pvt|Co)\b(?!\.)", r"\1.", t)                # 'Ltd' -> 'Ltd.'
    return re.sub(r"\bvs?\.?\s", "v. ", t, count=1, flags=re.I).strip()


def parties_match(cited_name: str, title: str) -> bool:
    """Both sides of 'A v. B' fuzzily match the two sides of the retrieved title."""
    ka, kb = party_key(cited_name), party_key(clean_hit_title(title))
    if ka is None or kb is None or len(split_parties(cited_name)) != 2:
        return False
    return _side_matches(ka[0], kb[0]) and _side_matches(ka[1], kb[1])


def _plural(a: str, b: str) -> bool:
    return a != b and (a + "s" == b or b + "s" == a)


def has_name_typo(cited_name: str, title: str) -> bool:
    """The cited parties match the retrieved title fuzzily but not exactly: a distinctive cited word has no identical counterpart in the
    title, only a close one (a misspelling). Plurals and acronym expansions (already folded in by `party_key`) are not typos."""
    if not cited_name or not title or not parties_match(cited_name, title):
        return False
    ka, kb = party_key(cited_name), party_key(clean_hit_title(title))
    for cited, found in zip(ka, kb):
        for tok in cited:
            if tok in found or any(_plural(tok, f) for f in found):
                continue
            if len(tok) >= 4 and max(name_similarity(tok, f) for f in found) >= THRESHOLD:
                return True
    return False
