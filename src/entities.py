"""Entity clustering: every raw mention of one legal dispute is ONE authority (and so one billable unit).

Two mentions are the same entity when their party pairs normalise to the same pair AND their citations are
variants of one report: the same citation, or the same reporter series with at most one differing number
(page / item, volume or year) - the typical typo - or when one of them carries no citation at all. Two decisions
between the same parties in different series, or differing in several numbers, stay separate. Pure and
deterministic: the same document always clusters the same way, in any citation order.
"""
import re
from typing import Iterable, List, Optional, Sequence, Set, Tuple

from src.acronyms import expand_name, normalise_abbreviations
from src.extractor import TABLE_HEADERS
from src.retriever import citation_variants, split_parties

_CORPORATE = {"ltd", "limited", "pvt", "private", "co", "company", "corp", "corporation", "inc", "llp", "the", "m", "s",
              "mrs", "messrs", "and", "anr", "ors", "another", "others", "of", "for", "by", "retd", "major", "dr", "shri",
              "smt", "sri", "mr", "ms", "p", "m/s"}
_GENERIC = {"union", "india", "state", "government", "govt", "commissioner", "authority", "board", "department",
            "corporation", "committee", "tribunal", "court"}


def _tokens(side: str) -> Set[str]:
    words: Set[str] = set()
    for variant in expand_name(side) or [side]:
        text = normalise_abbreviations(variant).lower()
        found = {w for w in re.findall(r"[a-z0-9]{2,}", text) if w not in _CORPORATE}
        words |= {w for w in found if w not in TABLE_HEADERS} or found   # a heading word is dropped, unless it is all there is
    return words


def party_key(case_name: str) -> Optional[Tuple[Set[str], Set[str]]]:
    """The distinctive words of each side of 'A v. B' (None when there is no party pair)."""
    sides = split_parties(case_name or "")
    if len(sides) != 2:
        return None
    keys = []
    for side in sides:
        toks = _tokens(side)
        distinct = toks - _GENERIC
        keys.append(distinct or toks)
    return (keys[0], keys[1]) if keys[0] and keys[1] else None


def same_parties(a: str, b: str) -> bool:
    ka, kb = party_key(a), party_key(b)
    if ka is None or kb is None:
        return False
    return all(x & y for x, y in zip(ka, kb))


def _shape(citation: str) -> Tuple[Tuple[str, ...], List[int]]:
    plain = re.sub(r"\([A-Za-z]{2,6}\)\s*$", "", citation or "")   # '(Del)' court tag
    series = tuple(w.upper() for w in re.findall(r"[A-Za-z]{2,}", plain))
    return series, [int(n) for n in re.findall(r"\d+", plain)]


def near_citations(a: str, b: str) -> bool:
    """Same citation, or the same reporter series with at most one differing number."""
    (sa, na), (sb, nb) = _shape(a), _shape(b)
    if not na or not nb:
        return False
    if re.sub(r"\W", "", a).lower() == re.sub(r"\W", "", b).lower():
        return True
    if sa != sb or len(na) != len(nb):
        return False
    rest = list(nb)
    missing = 0
    for n in na:
        if n in rest:
            rest.remove(n)
        else:
            missing += 1
    return missing <= 1


def citations_of(reporter: Optional[str]) -> List[str]:
    return citation_variants(reporter) or ([reporter] if reporter and re.search(r"\d", reporter) else [])


def same_entity(name_a: str, reporter_a: Optional[str], name_b: str, reporter_b: Optional[str]) -> bool:
    if not same_parties(name_a, name_b):
        return False
    ca, cb = citations_of(reporter_a), citations_of(reporter_b)
    if not ca or not cb:
        return True
    return any(near_citations(x, y) for x in ca for y in cb)


def cluster_indices(items: Sequence[Tuple[str, Optional[str]]]) -> List[List[int]]:
    """Group item indexes ((case_name, reporter) pairs) into entities, each group in first-seen order."""
    parent = list(range(len(items)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            if find(i) != find(j) and same_entity(items[i][0], items[i][1], items[j][0], items[j][1]):
                parent[find(j)] = find(i)
    groups: dict = {}
    for i in range(len(items)):
        groups.setdefault(find(i), []).append(i)
    return sorted(groups.values(), key=lambda g: g[0])
