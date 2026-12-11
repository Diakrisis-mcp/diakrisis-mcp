"""Semantic deduplication without an embedding service.

Two agents "discovering" the same problem produce near-identical asks. The
gateway has to notice that without calling out to a model provider — a firewall
that depends on the thing it is filtering is not a firewall.

We use a blend of:

* token Jaccard on content words (robust, explainable)
* a character-3-gram cosine (catches reordering + paraphrase of the same nouns)
* same-recipient + same-action hard requirement (an approve ask and an fyi
  about the same file are *not* duplicates)

Both scores are stored so an operator can audit why two signals merged.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass

__all__ = ["Similarity", "similarity", "cluster_key", "STOPWORDS"]

STOPWORDS = frozenset(
    """
    a an the and or but if then than that this these those there here of in on at to
    for from with without by as is are was were be been being am do does did doing
    have has had having i you he she it we they me him her us them my your our their
    not no nor so such only own same too very can will just should now please
    """.split()
)

_TOKEN = re.compile(r"[a-z0-9]+")


# Light, domain-neutral suffix folding. Not a stemmer — just enough so that
# "failing"/"failed"/"fails" and "sessions"/"session" collide. A real stemmer
# here would make the dedup decisions harder to explain, not easier.
_SUFFIXES = ("ing", "edly", "ed", "ies", "es", "s", "ly")


def _fold(token: str) -> str:
    for suf in _SUFFIXES:
        if len(token) > len(suf) + 3 and token.endswith(suf):
            return token[: -len(suf)]
    return token


def _content_tokens(text: str) -> list[str]:
    return [
        _fold(t)
        for t in _TOKEN.findall((text or "").lower())
        if t not in STOPWORDS and len(t) > 1
    ]


def _trigrams(text: str) -> Counter:
    t = re.sub(r"\s+", " ", (text or "").lower().strip())
    if len(t) < 3:
        return Counter([t]) if t else Counter()
    return Counter(t[i : i + 3] for i in range(len(t) - 2))


def _cosine(a: Counter, b: Counter) -> float:
    if not a or not b:
        return 0.0
    dot = sum(v * b.get(k, 0) for k, v in a.items())
    na = math.sqrt(sum(v * v for v in a.values()))
    nb = math.sqrt(sum(v * v for v in b.values()))
    return dot / (na * nb) if na and nb else 0.0


@dataclass
class Similarity:
    jaccard: float
    cosine: float
    score: float
    shared_terms: list[str]

    def as_dict(self) -> dict:
        return {
            "jaccard": round(self.jaccard, 3),
            "cosine": round(self.cosine, 3),
            "score": round(self.score, 3),
            "shared_terms": self.shared_terms,
        }


def similarity(a: str, b: str) -> Similarity:
    """Blend of lexical overlap and character-level similarity."""
    ta, tb = _content_tokens(a), _content_tokens(b)
    sa, sb = set(ta), set(tb)
    jac = len(sa & sb) / len(sa | sb) if (sa | sb) else 0.0
    cos = _cosine(_trigrams(a), _trigrams(b))
    # Cosine carries slightly more weight: independent agents paraphrase the
    # same nouns far more often than they share exact tokens. Jaccard keeps the
    # score honest for short, telegraphic messages where trigrams dominate.
    score = 0.45 * jac + 0.55 * cos
    shared = sorted(sa & sb, key=lambda t: (-len(t), t))[:6]
    return Similarity(jaccard=jac, cosine=cos, score=score, shared_terms=shared)


def cluster_key(goal: str, recipient: str, action: str) -> str:
    """Stable bucket key so we only compare signals that *could* be dupes."""
    toks = sorted(set(_content_tokens(goal)))[:6]
    return f"{recipient}|{action}|{'-'.join(toks)}"
