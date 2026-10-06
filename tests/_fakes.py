"""Shared test double: a model reply for the proposition prompt that accuses (finding = inverted) with a passage that really is in the
retrieved text and shares words with the claim, the way a well-behaved model must under the rubric."""
import re


def _between(prompt: str, label: str) -> str:
    m = re.search(re.escape(label) + r"[^<]*<<<(.*?)>>>", prompt, re.S)
    return m.group(1) if m else ""


def accusing(prompt: str, base: dict) -> dict:
    claim = _between(prompt, "BRIEF'S STATEMENT") or _between(prompt, "QUOTED WORDS NOT FOUND VERBATIM")
    text = " ".join(_between(prompt, "RETRIEVED TEXT (excerpts").split())
    words = {w[:6] for w in re.findall(r"[a-z]{4,}", claim.lower())}
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if len(s.split()) >= 4] or [text]
    best = max(sentences, key=lambda s: len(words & {w[:6] for w in re.findall(r"[a-z]{4,}", s.lower())}))
    return {**base, "finding": "inverted", "contradicting_quote": best.rstrip(".")}
