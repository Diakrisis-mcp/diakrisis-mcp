"""Signal compression utilities.

Diakrisis' whole job is to stop fluff from leaking out of an agent and into a
human's attention. This module holds the deterministic, dependency-free text
heuristics that make that possible:

* fluff / hedging / filler detection
* sentence + line extraction
* goal + expected-action inference for when an agent refuses to fill the schema
* a hard character-capped condenser

Everything here is pure Python on purpose. It has to run inside the gateway
process at request time, be auditable, and never phone home.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

__all__ = [
    "DEFAULT_CHAR_CAP",
    "FluffReport",
    "analyze_fluff",
    "condense",
    "infer_action",
    "infer_goal",
    "sentence_split",
    "strip_filler",
]


# The contract: a signal that reaches a human may never exceed this many
# characters. Three lines of ~40 chars. Enforced by truncation, not by trust.
DEFAULT_CHAR_CAP = 240

_FILLER = (
    "i just wanted to", "just wanted to", "i wanted to reach out", "reach out",
    "touch base", "circle back", "quick question", "quick note", "quick update",
    "wanted to flag", "wanted to share", "wanted to let you know", "fyi",
    "for what it's worth", "needless to say", "it is worth noting",
    "it's worth noting", "at the end of the day", "when it comes to",
    "in order to", "in terms of", "as you may know", "as we discussed",
    "hope this finds you well", "hope you are well", "hope you're well",
    "hope this helps", "let me know if", "please don't hesitate",
    "don't hesitate to", "feel free to", "going forward", "on the same page",
    "sync up", "align on", "double click on", "deep dive", "low-hanging fruit",
    "move the needle", "boil the ocean", "holistic", "synergy", "leverage",
    "paradigm", "bandwidth", "take it offline", "per my last message",
    "as per", "kindly", "please note that", "i think that", "i believe that",
    "it seems that", "it appears that", "basically", "actually", "literally",
    "very", "really", "quite", "just", "simply", "somewhat", "arguably",
)

_HEDGES = (
    "i think", "i feel", "i believe", "perhaps", "maybe", "possibly",
    "probably", "might", "could be", "would be great", "it would be nice",
    "would be nice", "perhaps we could", "maybe we should", "i guess",
    "sort of", "kind of", "a bit", "a little", "not sure but", "somewhat",
)

# Meta-commentary: an agent narrating its own process instead of stating a fact.
_META = (
    "i've been thinking", "i have been thinking", "let me walk you through",
    "let me explain", "here's what i did", "here is what i did",
    "as an ai", "i am an ai", "in this document", "this document aims",
    "the purpose of this", "to summarize the summary", "first, let me",
    "before we dive in", "in conclusion", "to recap", "as mentioned above",
    "a few thoughts", "some initial thoughts", "thinking out loud",
    "brain dump", "brainstorming", "stream of consciousness",
)

_VOICE_NOTE = (
    "so yeah", "um", "uh", "like i said", "you know", "anyway", "okay so",
    "right so", "and yeah", "blah", "etc", "and so on", "stuff", "things like that",
)

_ACTION_PATTERNS = (
    ("approve", r"\b(accept|approve|sign[- ]?off|green[- ]?light|lgtm)\b"),
    ("review", r"\b(take a look|look over|proofread|read through|eyes on|review the|review this|review it)\b"),
    ("decide", r"\b(decide|decision|choose|pick between|sign off on)\b"),
    ("schedule", r"\b(schedule|reschedule|book|move .*meeting|calendar|invite)\b"),
    ("deploy", r"\b(deploy|ship|release|roll ?back|cut a release|push to prod)\b"),
    ("fix", r"\b(fix|patch|repair|resolve|debug)\b"),
    ("reply", r"\b(reply|respond|answer|get back to)\b"),
    ("escalate", r"\b(escalate|raise with|loop in|copied on|notify)\b"),
    ("confirm", r"\b(confirm|verify|double[- ]check|sanity check)\b"),
    ("ignore", r"\b(no action|nothing needed|ignore|fyi only)\b"),
)

_GOAL_CUES = re.compile(
    r"\b(?:we need to|i need|need to|must|should|the goal is to|goal:|"
    r"let's|lets|please|requesting|request|ask(?:ing)? (?:for|that)|"
    r"blocked on|waiting on|decision needed on)\b[^.!?\n]{0,90}",
    re.IGNORECASE,
)

_URL = re.compile(r"https?://\S+")
_MD_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+", re.MULTILINE)
_MD_BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+", re.MULTILINE)
_MD_EMPHASIS = re.compile(r"(\*\*|__|\*|_|`)")
_CODE_FENCE = re.compile(r"```.*?```", re.DOTALL)
_WHITESPACE = re.compile(r"[ \t]+")
_MULTI_NEWLINE = re.compile(r"\n{2,}")


def _normalize(text: str) -> str:
    """Collapse markdown noise without destroying sentence boundaries."""
    t = _CODE_FENCE.sub(" [code] ", text or "")
    t = _MD_HEADING.sub("", t)
    t = _MD_BULLET.sub("", t)
    t = _MD_EMPHASIS.sub("", t)
    t = _URL.sub(lambda m: m.group(0), t)  # keep links, they carry facts
    t = _WHITESPACE.sub(" ", t)
    t = _MULTI_NEWLINE.sub("\n", t)
    return t.strip()


def sentence_split(text: str) -> list[str]:
    """Split into sentences while keeping URLs and decimals intact."""
    if not text:
        return []
    protected = _URL.sub(lambda m: m.group(0).replace(".", "\x00"), text)
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'\[(])|\n+", protected)
    out: list[str] = []
    for p in parts:
        p = p.replace("\x00", ".").strip()
        if p:
            out.append(p)
    return out


@dataclass
class FluffReport:
    """Everything we know about how fluffy a piece of text is."""

    chars: int = 0
    words: int = 0
    sentences: int = 0
    filler_hits: list[str] = field(default_factory=list)
    hedge_hits: list[str] = field(default_factory=list)
    meta_hits: list[str] = field(default_factory=list)
    voice_hits: list[str] = field(default_factory=list)
    repeated_phrases: list[str] = field(default_factory=list)
    ratio: float = 0.0
    score: float = 100.0
    verdict: str = "clean"
    reasons: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "chars": self.chars,
            "words": self.words,
            "sentences": self.sentences,
            "filler_hits": self.filler_hits,
            "hedge_hits": self.hedge_hits,
            "meta_hits": self.meta_hits,
            "voice_hits": self.voice_hits,
            "repeated_phrases": self.repeated_phrases,
            "ratio": round(self.ratio, 4),
            "score": round(self.score, 2),
            "verdict": self.verdict,
            "reasons": self.reasons,
        }


def _find_all(lowered: str, needles: tuple[str, ...]) -> list[str]:
    """Word-boundary phrase matching.

    Substring matching is a trap here: `um` lives inside `human`, `etc` inside
    `fetch`, and `just` inside `adjust`. A false filler hit is worse than a
    missed one, because it makes the firewall look arbitrary.
    """
    # Longest-first so "just wanted to" shadows "just" instead of double-counting.
    ordered = sorted(needles, key=len, reverse=True)
    hits: list[str] = []
    masked = lowered
    for n in ordered:
        pattern = rf"(?<![a-z0-9]){re.escape(n)}(?![a-z0-9])"
        if re.search(pattern, masked):
            hits.append(n)
            masked = re.sub(pattern, " \x00 ", masked)
    return hits


def analyze_fluff(text: str, char_cap: int = DEFAULT_CHAR_CAP) -> FluffReport:
    """Score text 0-100 for signal density.

    100 = telegraphic fact. 0 = pure fluff. The gateway rejects anything under
    the configured threshold, so this number is the actual gate.
    """
    raw = text or ""
    norm = _normalize(raw)
    lowered = " " + norm.lower() + " "

    rep = FluffReport(chars=len(raw), words=len(re.findall(r"\S+", raw)))
    rep.sentences = len(sentence_split(norm))
    rep.filler_hits = _find_all(lowered, _FILLER)
    rep.hedge_hits = _find_all(lowered, _HEDGES)
    rep.meta_hits = _find_all(lowered, _META)
    rep.voice_hits = _find_all(lowered, _VOICE_NOTE)

    # Repeated 4-grams: the "as I mentioned above, what I mean is" spiral.
    words = re.findall(r"[a-z']+", lowered)
    grams: dict[tuple, int] = {}
    for i in range(len(words) - 3):
        g = tuple(words[i : i + 4])
        grams[g] = grams.get(g, 0) + 1
    # Three occurrences is the bar: twice is normal prose, thrice is a loop.
    rep.repeated_phrases = [" ".join(g) for g, c in grams.items() if c >= 3][:5]

    fluff_count = (
        len(rep.filler_hits)
        + 1.0 * len(rep.hedge_hits)
        + 2.0 * len(rep.meta_hits)
        + 0.75 * len(rep.voice_hits)
        + 2.0 * len(rep.repeated_phrases)
    )
    # Fluff per 100 words, saturating so a long clean doc is not penalized.
    density = (fluff_count / max(rep.words, 1)) * 100.0
    rep.ratio = density

    # Exponential decay in fluff density. Chosen so that a clean fact sits at
    # ~100, one throwaway hedge at ~88, marketing filler at ~60, and a
    # filler-per-clause wall of text collapses toward 0 without ever being
    # indistinguishable from nonsense (we keep the ordering, not just a flag).
    score = 100.0 * math.exp(-density / 26.0)
    # Verbosity tax, separate from fluff: 60 extra words is itself a cost.
    words_over = max(0.0, rep.words - char_cap / 6.5)
    score -= min(40.0, words_over * 0.55)
    rep.score = max(0.0, min(100.0, score))

    if rep.meta_hits:
        rep.reasons.append(f"self-narration: {', '.join(rep.meta_hits[:3])}")
    if rep.hedge_hits:
        rep.reasons.append(f"hedging: {', '.join(rep.hedge_hits[:3])}")
    if rep.filler_hits:
        rep.reasons.append(f"filler: {', '.join(rep.filler_hits[:5])}")
    if rep.repeated_phrases:
        rep.reasons.append(f"repetition: {', '.join(rep.repeated_phrases[:2])}")
    if rep.words > char_cap / 6.5:
        rep.reasons.append(f"verbosity: {rep.words} words for a {char_cap}-char budget")

    if rep.score >= 75:
        rep.verdict = "clean"
    elif rep.score >= 50:
        rep.verdict = "thin"
    elif rep.score >= 25:
        rep.verdict = "fluffy"
    else:
        rep.verdict = "noise"
    return rep


def strip_filler(text: str) -> str:
    """Remove filler phrases; used to build a suggested rewrite."""
    out = text
    for f in sorted(_FILLER, key=len, reverse=True):
        out = re.sub(rf"(?i)\b{re.escape(f)}\b[,\s]*", "", out)
    for f in _META:
        out = re.sub(rf"(?i)\b{re.escape(f)}\b[,\s]*", "", out)
    out = _normalize(out)
    out = re.sub(r"\s+([,.;:!?])", r"\1", out)
    out = re.sub(r"^[,.;:\s]+", "", out)
    return out.strip()


def infer_goal(text: str) -> str:
    """Best-effort extraction of *why* this message exists."""
    norm = _normalize(text)
    m = _GOAL_CUES.search(norm)
    if m:
        g = m.group(0).strip(" ,.;:-")
        return g[0].upper() + g[1:] if g else g
    sents = sentence_split(norm)
    if not sents:
        return ""
    return sents[0][:160]


def infer_action(text: str) -> str:
    """Classify the expected action from verbs in the text."""
    lowered = (text or "").lower()
    for label, pattern in _ACTION_PATTERNS:
        if re.search(pattern, lowered):
            return label
    return "read"


def condense(text: str, max_chars: int = DEFAULT_CHAR_CAP) -> str:
    """Hard-cap text to `max_chars`, ending on a clean boundary.

    This is the last line of defence. Even a well-formed signal can run long;
    nothing leaves the gateway over budget.
    """
    if max_chars <= 0:
        return ""
    clean = strip_filler(text) or _normalize(text)
    clean = re.sub(r"\s+", " ", clean).strip()
    if len(clean) <= max_chars:
        return clean

    # Prefer to cut at a sentence, then a clause, then a word.
    budget = max_chars - 1  # room for the ellipsis
    for sep in (". ", "; ", ", ", " "):
        idx = clean.rfind(sep, 0, budget)
        if idx > budget * 0.55:
            cut = clean[: idx + (1 if sep == ". " else 0)].rstrip()
            return cut[:max_chars]
    return clean[:budget].rstrip() + "\u2026"
