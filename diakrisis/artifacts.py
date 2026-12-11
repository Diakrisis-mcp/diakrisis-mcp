"""Artifact quarantine and version-clutter defence.

Two distinct failure modes live here:

1. **Half-baked artifacts.** An agent renders a dashboard, a 3D mockup and a
   draft in twenty minutes and posts all three to Slack. The volume reads as
   productivity. Diakrisis writes the bytes to a sandbox and emits a stub.

2. **Version sprawl.** Agents are reluctant to edit the original, so you get
   `plan.md`, `plan-v2.md`, `plan-v3.md`, `final-v4.md`. Diakrisis refuses the
   copy and hands back a patch instruction instead: apply a diff to the primary.

Naming rules are deliberately conservative — if a human could reasonably call
two files "the same document, again", we treat them as versions.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

from .schemas import ArtifactKind

__all__ = [
    "VersionVerdict",
    "classify_kind",
    "detect_version_sprawl",
    "make_stub",
    "scan_versions",
    "VERSION_SUFFIX",
]

# plan-v2.md, plan_v3.md, plan.v4.md, plan copy 2.md, plan (1).md,
# plan-final.md, plan-FINAL-v2.md, plan.2024-01-02.md, plan_draft3.md
_VERSION_CORE = (
    r"v\d+",
    r"version[-_ ]?\d+",
    r"final(?:[-_ ]?v?\d+)?",
    r"draft(?:[-_ ]?\d+)?",
    r"rev(?:ision)?[-_ ]?\d+",
    r"copy(?:[-_ ]?\d+)?",
    r"\(\d+\)",
    r"\d{4}-\d{2}-\d{2}",
    r"new",
    r"latest",
    r"updated",
    r"old",
    r"backup",
)
VERSION_SUFFIX = re.compile(
    r"""(?ix)
    [._\- ] (?: """ + "|".join(_VERSION_CORE) + r""" ) (?:[._\- ]?\d+)* $
    """
)


@dataclass
class VersionVerdict:
    blocked: bool
    primary: str | None
    reason: str
    suggested_patch: str | None = None

    def as_dict(self) -> dict:
        return {
            "blocked": self.blocked,
            "primary": self.primary,
            "reason": self.reason,
            "suggested_patch": self.suggested_patch,
        }


def _stem_parts(name: str) -> tuple[str, str]:
    p = Path(name)
    return p.stem, p.suffix


def canonical_stem(name: str) -> str:
    """Strip every version marker to get the base document identity."""
    stem, _ = _stem_parts(name)
    prev = None
    cur = stem
    # peel repeatedly: final-v4 -> final -> (base)
    while cur != prev:
        prev = cur
        cur = re.sub(VERSION_SUFFIX, "", cur, count=1).strip(" ._-")
        cur = re.sub(r"(?i)[._\- ](?:copy|backup|old|new|latest|updated)$", "", cur).strip(
            " ._-"
        )
    return (cur or stem).lower()


def scan_versions(name: str) -> str | None:
    """Return the version token found, if any (used for the reason string)."""
    stem, _ = _stem_parts(name)
    m = re.search(VERSION_SUFFIX, stem)
    if m:
        return m.group(0).strip(" ._-")
    if re.search(r"(?i)(final|draft|copy|backup|old|latest)", stem) and canonical_stem(
        name
    ) != stem.lower():
        return "version-marker"
    return None


def detect_version_sprawl(name: str, existing_names: list[str]) -> VersionVerdict:
    """Should this filename be allowed to exist as a new artifact?

    Allowed:
      * a brand-new document (`roadmap.md` when nothing similar exists)
      * replacing the primary itself (`plan.md` when `plan.md` already exists —
        that is an update, handled by the diff path)

    Blocked:
      * any version-suffixed variant of an existing primary
      * any name whose canonical stem collides with an existing artifact
    """
    base = canonical_stem(name)
    marker = scan_versions(name)

    for other in existing_names:
        if Path(other).name.lower() == Path(name).name.lower():
            if marker:
                return VersionVerdict(
                    blocked=True,
                    primary=other,
                    reason=(
                        f"{name!r} already exists and carries a version marker "
                        f"({marker}); edit the primary in place"
                    ),
                    suggested_patch=_patch_hint(other),
                )
            # same name, no marker -> normal update, let it through
            return VersionVerdict(blocked=False, primary=other, reason="in-place update")

    for other in existing_names:
        if canonical_stem(other) == base and Path(other).name.lower() != name.lower():
            return VersionVerdict(
                blocked=True,
                primary=other,
                reason=(
                    f"{name!r} is a version copy of {other!r} (marker: {marker or 'repeated-stem'}). "
                    "Diakrisis does not accept parallel versions; apply a diff to the primary."
                ),
                suggested_patch=_patch_hint(other),
            )
    return VersionVerdict(blocked=False, primary=None, reason="new primary")


def _patch_hint(primary: str) -> str:
    return (
        f"Emit a unified diff against {primary} (`diff --git a/{primary} b/{primary}`) "
        "and submit it as an update. Do not create a new file."
    )


_KIND_MAP: list[tuple[re.Pattern, ArtifactKind]] = [
    (re.compile(r"(?i)\.(html?|jsx?|tsx?|vue|svelte)$"), ArtifactKind.DASHBOARD),
    (re.compile(r"(?i)\.(obj|stl|glb|gltf|blend|fbx|step)$"), ArtifactKind.MOCKUP),
    (re.compile(r"(?i)\.(png|jpe?g|gif|webp|svg|fig|sketch)$"), ArtifactKind.MOCKUP),
    (re.compile(r"(?i)\.(py|ts|js|go|rs|rb|java|sh|c|cpp|h)$"), ArtifactKind.CODE),
    (re.compile(r"(?i)\.(md|txt|rst|docx?|pdf|rtf)$"), ArtifactKind.DOC),
    (re.compile(r"(?i)\.(csv|json|ndjson|parquet|xlsx?|sqlite?|db)$"), ArtifactKind.DATA),
    (re.compile(r"(?i)(draft|wip|mock|stub)"), ArtifactKind.DRAFT),
]


def classify_kind(name: str, declared: str | None = None) -> ArtifactKind:
    if declared:
        try:
            return ArtifactKind(declared)
        except ValueError:
            pass
    for pattern, kind in _KIND_MAP:
        if pattern.search(name):
            return kind
    return ArtifactKind.OTHER


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


KIND_LABEL = {
    ArtifactKind.DRAFT: "draft",
    ArtifactKind.DASHBOARD: "dashboard",
    ArtifactKind.MOCKUP: "mockup",
    ArtifactKind.CODE: "code",
    ArtifactKind.DOC: "doc",
    ArtifactKind.DATA: "data",
    ArtifactKind.OTHER: "file",
}


def make_stub(
    *,
    artifact_id: str,
    name: str,
    kind: ArtifactKind,
    sender: str,
    sha: str,
    size: int,
    summary: str = "",
) -> str:
    """The only representation allowed into a shared channel.

    One line, tagged unverified, with a handle a human can open *if they choose*.
    """
    label = KIND_LABEL.get(kind, "file")
    tail = f" \u2014 {summary}" if summary else ""
    return (
        f"[AI Draft \u2014 Unverified] {label} `{name}` from @{sender} "
        f"({size:,} B, {artifact_id}, sha {sha[:8]}){tail}"
    )
