"""The gateway pipeline.

One function — `submit_signal` — is the whole product. Its steps are ordered
deliberately, cheapest and most decisive first:

    1. schema validation           (reject malformed)
    2. fluff gate                  (reject fluffy, with a rewrite suggested)
    3. char-cap enforcement        (truncate, never trust)
    4. permission check            (tier vs. channel / action)
    5. version-clutter check       (artifacts only)
    6. conflict arbitration        (declared touches)
    7. dedup                       (merge into an existing cluster)
    8. importance scoring          (hold vs. deliver)
    9. quiet hours / batching      (queue vs. interrupt)

Every branch returns a `SignalReceipt` with a machine-readable reason, because
a sender that cannot tell *why* it was blocked will just try again louder.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime
from typing import Any

from .arbiter import arbitration_order, find_conflicts
from .artifacts import (
    classify_kind,
    detect_version_sprawl,
    make_stub,
    sha256_bytes,
)
from .dedup import similarity
from .delivery import (
    build_digest,
    format_digest_json,
    format_digest_markdown,
    queue_delay,
    recipient_policy,
    should_interrupt,
)
from .schemas import (
    Action,
    IntentEnvelope,
    SignalReceipt,
    Tier,
    Urgency,
    Verdict,
)
from .scoring import (
    CHARS_PER_WORD,
    PER_MESSAGE_SECONDS,
    READING_WPM,
    importance_score,
)
from .store import GatewayStore
from .text import analyze_fluff, condense, infer_action, infer_goal

__all__ = ["Gateway", "PermissionPolicy", "PIPELINE_ORDER"]

PIPELINE_ORDER = [
    "schema",
    "fluff",
    "char_cap",
    "permission",
    "version_clutter",
    "conflict",
    "dedup",
    "importance",
    "quiet_hours",
]

# External agents may not summon a human for work; they may only report.
PermissionPolicy: dict[Tier, dict[str, Any]] = {
    Tier.INTERNAL: {"actions": None, "channels": None, "max_urgency": None},
    Tier.CONTRACTOR: {
        "actions": {
            Action.READ,
            Action.REVIEW,
            Action.REPLY,
            Action.CONFIRM,
            Action.FIX,
            Action.SCHEDULE,
        },
        "channels": {"slack", "email", "ticket", "mcp"},
        "max_urgency": Urgency.HIGH,
    },
    Tier.EXTERNAL: {
        "actions": {Action.READ, Action.REPLY, Action.REVIEW, Action.NONE},
        "channels": {"mcp", "ticket"},
        "max_urgency": Urgency.NORMAL,
    },
    Tier.UNTRUSTED: {
        "actions": {Action.READ, Action.NONE},
        "channels": {"ticket"},
        "max_urgency": Urgency.LOW,
    },
}

_URGENCY_RANK = {
    Urgency.FYI: 0,
    Urgency.LOW: 1,
    Urgency.NORMAL: 2,
    Urgency.HIGH: 3,
    Urgency.BLOCKING: 4,
}


def _wall_clock() -> datetime:
    """Real time, but overridable so tests and demos can stand at 03:00."""
    frozen = os.environ.get("DIAKRISIS_NOW")
    if frozen:
        try:
            dt = datetime.fromisoformat(frozen.replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
        except ValueError:
            pass
    return datetime.now(UTC)


def _now(clock=None) -> datetime:
    return clock() if clock is not None else _wall_clock()


def _parse_dt(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt


class Gateway:
    def __init__(self, store: GatewayStore, clock=None) -> None:
        self.store = store
        # injectable clock: the quiet-hours gate is the hardest thing to test
        # and the easiest thing to fake. One seam, used everywhere.
        self.clock = clock

    def now(self) -> datetime:
        """The gateway's own clock. Anything that compares signal timestamps to
        a horizon has to use this, not the wall clock, or the two disagree."""
        return _now(self.clock)

    # ================================================================ config
    @property
    def cfg(self) -> dict[str, Any]:
        return self.store.config

    # ============================================================== pipeline
    def submit(self, envelope: IntentEnvelope | dict[str, Any]) -> SignalReceipt:
        """Run the full turnstile. Never raises for a *sender* error."""
        # ---------- 1. schema
        if isinstance(envelope, dict):
            try:
                envelope = IntentEnvelope.model_validate(envelope)
            except Exception as exc:  # noqa: BLE001 - we report, not crash
                raw = str(envelope)
                self.store.record_rejection(len(raw), stage="schema")
                self.store.audit("schema_rejected", detail=str(exc)[:400])
                return SignalReceipt(
                    verdict=Verdict.REJECTED,
                    reason=f"schema invalid: {_short_err(exc)}",
                    retry_hint=self._schema_hint(),
                    stage="schema",
                )
        env = envelope
        intent = env.intent
        tier = Tier(self.store.agent_tier(env.sender))
        char_cap = int(self.cfg["char_cap"])

        # ---------- 2. fluff gate
        combined = f"{intent.goal}. {intent.summary}"
        report = analyze_fluff(combined, char_cap)
        threshold = float(self.cfg["fluff_threshold"])
        if report.score < threshold:
            suggestion = condense(
                f"{infer_goal(intent.summary)}. {infer_action(intent.summary)}",
                char_cap,
            )
            self.store.record_rejection(len(combined), env.sender, stage="fluff")
            self.store.audit(
                "fluff_rejected",
                sender=env.sender,
                score=report.score,
                reasons=report.reasons,
            )
            return SignalReceipt(
                verdict=Verdict.REJECTED,
                reason=(
                    f"fluff score {report.score:.0f} below threshold {threshold:.0f}: "
                    + "; ".join(report.reasons[:3] or ["no factual payload"])
                ),
                fluff_score=report.score,
                chars=len(combined),
                suggested=strip_none(suggestion) or None,
                retry_hint=(
                    "Resubmit as a fact: goal (one imperative sentence), summary "
                    f"(<= {char_cap} chars, two lines max), expected_action, urgency. "
                    "No self-narration, no hedging, no 'just wanted to'."
                ),
                stage="fluff",
            )

        # ---------- 3. char cap (hard)
        summary = condense(intent.summary, char_cap)
        goal = condense(intent.goal, 200)
        truncated = summary != intent.summary.strip() or goal != intent.goal.strip()

        # ---------- 4. permissions
        perm = PermissionPolicy[tier]
        if perm["actions"] is not None and intent.expected_action not in perm["actions"]:
            self.store.record_rejection(len(combined), env.sender, stage="permission")
            return SignalReceipt(
                verdict=Verdict.BLOCKED,
                reason=(
                    f"tier '{tier.value}' may not request action "
                    f"'{intent.expected_action.value}'. Allowed: "
                    + ", ".join(sorted(a.value for a in perm["actions"]))
                ),
                retry_hint="Downgrade expected_action, or route via an internal agent.",
                stage="permission",
            )
        if perm["channels"] is not None and env.channel not in perm["channels"]:
            return SignalReceipt(
                verdict=Verdict.BLOCKED,
                reason=f"tier '{tier.value}' may not use channel '{env.channel}'",
                retry_hint="Allowed channels: " + ", ".join(sorted(perm["channels"])),
                stage="permission",
            )
        if perm["max_urgency"] is not None and _URGENCY_RANK[intent.urgency] > _URGENCY_RANK[
            perm["max_urgency"]
        ]:
            return SignalReceipt(
                verdict=Verdict.BLOCKED,
                reason=(
                    f"tier '{tier.value}' may not claim urgency "
                    f"'{intent.urgency.value}' (max '{perm['max_urgency'].value}')"
                ),
                retry_hint="External agents cannot declare blocking urgency.",
                stage="permission",
            )

        # ---------- 5. version clutter on declared artifacts
        # An agent that *announces* `plan-v2.md` is already declaring sprawl, so
        # this is checked here as well as at upload time. We compare against
        # both quarantined bytes and filenames declared by recent signals.
        existing_artifacts = [a["name"] for a in self.store.artifacts.values()]
        existing_artifacts += [
            name
            for s in self.store.recent_signals(
                hours=float(self.cfg["dedup_window_hours"]), now=_now(self.clock)
            )
            for name in (s.get("artifacts") or [])
            if _looks_like_filename(name)
        ]
        for art_name in intent.artifacts:
            if not _looks_like_filename(art_name):
                continue  # opaque artifact ids are checked when the bytes arrive
            verdict = detect_version_sprawl(art_name, existing_artifacts)
            if verdict.blocked:
                self.store.record_rejection(len(combined), env.sender, stage="version_clutter")
                self.store.audit(
                    "version_clutter_blocked", sender=env.sender, artifact=art_name
                )
                return SignalReceipt(
                    verdict=Verdict.BLOCKED,
                    reason=verdict.reason,
                    retry_hint=verdict.suggested_patch,
                    stage="version_clutter",
                )

        # ---------- 6. conflict arbitration
        window = float(self.cfg["conflict_window_hours"])
        peers = [
            s
            for s in self.store.recent_signals(hours=window, now=_now(self.clock))
            if s.get("status") in ("delivered", "queued")
        ]
        conflicts = find_conflicts(intent.touches, peers)
        if conflicts:
            self.store.record_rejection(len(combined), env.sender, stage="conflict")
            for c in conflicts:
                rec = {
                    "id": self.store.next_id("cfx"),
                    "resource": c["resource"],
                    "op": c["op"],
                    "proposed_value": c.get("proposed_value"),
                    "existing_signal": c["existing_signal"],
                    # the blocked attempt never becomes a signal, so it has no
                    # signal id; the audit trail carries the attempt identity.
                    "challenger_signal": None,
                    "existing_agent": c["existing_agent"],
                    "challenger_agent": env.sender,
                    "resolved": False,
                    "resolution": "blocked_pending_arbitration",
                    "reason": c["reason"],
                    "created_at": _now(self.clock).isoformat(),
                }
                self.store.add_conflict(rec)
            self.store.audit("conflict_blocked", sender=env.sender, detail=conflicts[0]["reason"])
            return SignalReceipt(
                verdict=Verdict.BLOCKED,
                reason=conflicts[0]["reason"],
                conflicts=[c["existing_signal"] for c in conflicts],
                retry_hint=(
                    "First-write-wins for the conflict window. " + arbitration_order()
                ),
                stage="conflict",
            )

        # ---------- 7. dedup
        dup_of, cluster_id, peer_signal = self._find_duplicate(env, goal, summary)
        if peer_signal is not None:
            self.store.update_signal(
                peer_signal["id"],
                duplicate_count=int(peer_signal.get("duplicate_count", 1)) + 1,
            )
            self.store.record_merge()
            self.store.audit(
                "dedup_merged",
                sender=env.sender,
                into=peer_signal["id"],
                similarity=dup_of,
            )
            return SignalReceipt(
                verdict=Verdict.MERGED,
                signal_id=peer_signal["id"],
                merged_into=peer_signal["id"],
                duplicate_of=[peer_signal["id"]],
                reason=(
                    f"{dup_of:.0%} similar to existing signal {peer_signal['id']} "
                    f"from @{peer_signal['sender']}; folded into its digest entry"
                ),
                importance=float(peer_signal.get("importance", 0.0)),
                fluff_score=report.score,
                chars=len(summary),
                retry_hint=None,
                stage="dedup",
            )

        # ---------- 8. importance
        deadline = _parse_dt(intent.deadline)
        hours_to_deadline = (
            (deadline - _now(self.clock)).total_seconds() / 3600.0 if deadline else None
        )
        now = _now(self.clock)
        policy = recipient_policy(self.cfg, env.recipient)

        importance = importance_score(
            urgency=intent.urgency,
            action=intent.expected_action,
            tier=tier,
            fluff_score=report.score,
            artifacts=len(intent.artifacts),
            has_deadline_hours=hours_to_deadline,
        )

        # ---------- 9. quiet hours / batching
        interrupt, why = should_interrupt(
            importance=importance,
            urgency=intent.urgency.value,
            now=now,
            policy=policy,
        )
        if interrupt:
            # Recompute with the interrupt floor so the stored score agrees
            # with the decision that was actually made.
            importance = importance_score(
                urgency=intent.urgency,
                action=intent.expected_action,
                tier=tier,
                fluff_score=report.score,
                artifacts=len(intent.artifacts),
                has_deadline_hours=hours_to_deadline,
                interrupt=True,
            )
        held_by_threshold = importance < float(self.cfg["importance_threshold"])

        if held_by_threshold:
            verdict = Verdict.HELD
            why = "below_importance_threshold"
        elif interrupt:
            verdict = Verdict.DELIVERED
        else:
            verdict = Verdict.QUEUED

        signal_id = self.store.next_id("sig")
        signal = {
            "id": signal_id,
            "created_at": now.isoformat(),
            "sender": env.sender,
            "recipient": env.recipient,
            "goal": goal,
            "summary": summary,
            "expected_action": intent.expected_action.value,
            "urgency": intent.urgency.value,
            "importance": importance,
            "fluff_score": round(report.score, 2),
            "chars": len(summary),
            # what the sender actually handed us, so compression is measurable
            "raw_chars": len(intent.goal) + len(intent.summary),
            "channel": env.channel,
            "status": verdict.value,
            "cluster_id": cluster_id,
            "duplicate_count": 1,
            "artifacts": list(intent.artifacts),
            "touches": [t.model_dump() for t in intent.touches],
            "tags": [],
            "tier": tier.value,
            "client_trace": env.client_trace,
            "delivery_reason": why,
            "stage": (
                "held"
                if held_by_threshold
                else ("quiet_hours" if why in ("quiet_hours", "batched") else "importance")
            ),
            "truncated": truncated,
        }
        self.store.add_signal(signal)
        self.store.audit(
            "signal_accepted",
            signal_id=signal_id,
            sender=env.sender,
            recipient=env.recipient,
            verdict=verdict.value,
            importance=importance,
            reason=why,
        )

        eta = None
        if verdict is not Verdict.DELIVERED:
            eta = queue_delay(now, policy).isoformat()

        reason = {
            "blocking": "blocking signal, interrupting",
            "blocking_break_glass": (
                "blocking + high importance: interrupting despite quiet hours"
            ),
            "above_interrupt_threshold": "above interrupt threshold",
            "batched": f"batched into next digest ({eta})",
            "quiet_hours": (
                f"quiet hours for @{env.recipient} ({policy['timezone']} "
                f"{policy['quiet_start']}-{policy['quiet_end']}); held for {eta}"
            ),
            "below_importance_threshold": (
                f"importance {importance:.0f} below threshold "
                f"{float(self.cfg['importance_threshold']):.0f}; digest-only"
            ),
        }.get(why, why)

        return SignalReceipt(
            verdict=verdict,
            signal_id=signal_id,
            reason=reason,
            importance=importance,
            fluff_score=round(report.score, 2),
            chars=len(summary),
            suggested=(f"(truncated to {char_cap} chars)" if truncated else None),
            delivery_eta=eta,
            stage=(
                "held"
                if held_by_threshold
                else ("quiet_hours" if why in ("quiet_hours", "batched") else "importance")
            ),
            truncated=truncated,
        )

    # ================================================================= dedup
    def _find_duplicate(
        self, env: IntentEnvelope, goal: str, summary: str
    ) -> tuple[float, str | None, dict | None]:
        window = float(self.cfg["dedup_window_hours"])
        sim_threshold = float(self.cfg["dedup_similarity"])
        candidates = [
            s
            for s in self.store.recent_signals(
                hours=window, recipient=env.recipient, now=_now(self.clock)
            )
            if s.get("status") in ("delivered", "queued", "held")
            and s.get("expected_action") == env.intent.expected_action.value
        ]
        best: tuple[float, dict | None] = (0.0, None)
        for sig in candidates:
            sim = similarity(
                f"{goal} {summary}", f"{sig.get('goal', '')} {sig.get('summary', '')}"
            )
            if sim.score > best[0]:
                best = (sim.score, sig)
        if best[1] is not None and best[0] >= sim_threshold:
            sig = best[1]
            return best[0], sig.get("cluster_id") or sig["id"], sig
        return 0.0, None, None

    # ============================================================= artifacts
    def submit_artifact(
        self,
        *,
        sender: str,
        name: str,
        content: bytes,
        kind: str | None = None,
        summary: str = "",
        declared_artifact_id: str | None = None,
    ) -> dict[str, Any]:
        """Quarantine a file and return the stub that may be shown to humans."""
        existing = [a["name"] for a in self.store.artifacts.values()]
        verdict = detect_version_sprawl(name, existing)
        art_kind = classify_kind(name, kind)
        sha = sha256_bytes(content)

        if verdict.blocked:
            self.store.audit(
                "artifact_version_blocked", sender=sender, name=name, reason=verdict.reason
            )
            return {
                "blocked": True,
                "version_clutter": True,
                "reason": verdict.reason,
                "primary": verdict.primary,
                "suggested_patch": verdict.suggested_patch,
                "stub": "",
            }

        artifact_id = self.store.next_id("art")
        safe = "".join(c if c.isalnum() or c in "._-" else "_" for c in name)
        path = self.store.artifacts_dir / f"{artifact_id}__{safe}"
        path.write_bytes(content)

        clean_summary = condense(summary, 80)
        stub = make_stub(
            artifact_id=artifact_id,
            name=name,
            kind=art_kind,
            sender=sender,
            sha=sha,
            size=len(content),
            summary=clean_summary,
        )
        record = {
            "artifact_id": artifact_id,
            "name": name,
            "kind": art_kind.value,
            "sha256": sha,
            "size": len(content),
            "path": str(path),
            "sender": sender,
            "summary": clean_summary,
            "quarantined": True,
            "released": False,
            "stub": stub,
            "created_at": _now(self.clock).isoformat(),
        }
        self.store.add_artifact(record)
        self.store.audit("artifact_quarantined", artifact_id=artifact_id, sender=sender)
        return {
            "blocked": False,
            "version_clutter": False,
            "artifact_id": artifact_id,
            "name": name,
            "kind": art_kind.value,
            "sha256": sha,
            "bytes": len(content),
            "stub": stub,
            "reason": "quarantined; only the stub may reach shared channels",
        }

    def release_artifact(self, artifact_id: str, by: str = "human") -> dict[str, Any]:
        record = self.store.artifacts.get(artifact_id)
        if not record:
            return {"error": f"unknown artifact {artifact_id}"}
        self.store.update_artifact_release(artifact_id, by=by)
        return {
            "artifact_id": artifact_id,
            "released": True,
            "released_by": by,
            "message": f"{record['name']} released for human review",
        }

    def read_artifact(self, artifact_id: str) -> dict[str, Any]:
        record = self.store.artifacts.get(artifact_id)
        if not record:
            return {"error": f"unknown artifact {artifact_id}"}
        try:
            data = open(record["path"], "rb").read()
        except OSError as exc:
            return {"error": f"artifact bytes unavailable: {exc}"}
        try:
            text = data.decode("utf-8")
            return {**{k: record[k] for k in ("artifact_id", "name", "kind")}, "text": text}
        except UnicodeDecodeError:
            return {
                "artifact_id": artifact_id,
                "name": record["name"],
                "kind": record["kind"],
                "binary": True,
                "bytes": len(data),
            }

    # =============================================================== digests
    def digest(self, recipient: str, markdown: bool = True) -> dict[str, Any]:
        policy = recipient_policy(self.cfg, recipient)
        pending = [
            s
            for s in self.store.recent_signals(
                hours=float(self.cfg["dedup_window_hours"]) * 3,
                recipient=recipient,
                now=_now(self.clock),
            )
            if s.get("status") in ("queued", "held")
        ]
        batch = build_digest(
            recipient=recipient,
            signals=pending,
            policy=policy,
            now=_now(self.clock),
            importance_threshold=float(self.cfg["importance_threshold"]),
        )
        batch_id = self.store.next_id("bth")
        batch["batch_id"] = batch_id
        self.store.add_batch(batch)
        if markdown:
            return {
                "batch_id": batch_id,
                "due_at": batch["due_at"],
                "markdown": format_digest_markdown(batch),
                "signal_count": len(batch["entries"]),
                "suppressed_count": len(batch["suppressed"]),
            }
        return format_digest_json(batch) | {"batch_id": batch_id, "due_at": batch["due_at"]}

    def mark_delivered(self, batch_id: str) -> dict[str, Any]:
        batch = self.store.batches.get(batch_id)
        if not batch:
            return {"error": f"unknown batch {batch_id}"}
        self.store.update_batch(batch_id, delivered=True)
        for entry in batch.get("entries", []):
            self.store.update_signal(entry["signal_id"], status=Verdict.DELIVERED.value)
        self.store.audit("batch_delivered", batch_id=batch_id, count=len(batch.get("entries", [])))
        return {"batch_id": batch_id, "delivered": True, "count": len(batch.get("entries", []))}

    # ================================================================ status
    def stage_counters(self) -> dict[str, Any]:
        """How many signals each of the nine gates *stopped*.

        A gate "stops" a signal either by halting it (rejected/blocked) or by
        diverting it out of the live channel (merged into a duplicate, held
        below the importance floor, queued behind quiet hours). `char_cap`
        is the exception: it compresses rather than diverts, so it reports
        `truncated` and counts as a stop only when nothing else stopped it.
        `delivered` is the count that ran the whole gauntlet untouched.
        """
        counters: dict[str, int] = {name: 0 for name in PIPELINE_ORDER}
        reasons: dict[str, list[str]] = {name: [] for name in PIPELINE_ORDER}

        by_stage = self.store.rejected.get("by_stage", {})
        for stage, n in by_stage.items():
            if stage in counters:
                counters[stage] += int(n)
                reasons[stage].append("fluff" if stage == "fluff" else "halted")

        for sig in self.store.signals.values():
            status = sig.get("status")
            stage = sig.get("stage")
            if status in ("rejected", "blocked"):
                if stage in counters:
                    counters[stage] += 1
                    reasons[stage].append(status)
                continue
            if status == "held" and "importance" in counters:
                counters["importance"] += 1
                reasons["importance"].append("below threshold")
                continue
            if status == "queued" and "quiet_hours" in counters:
                counters["quiet_hours"] += 1
                reasons["quiet_hours"].append("batched")
                continue
            # char_cap *compresses*; it only owns a signal that would otherwise
            # have gone straight through. A held or queued signal was already
            # attributed to the gate that diverted it, so counting it here too
            # would double-count and break the arithmetic on the dashboard.
            if status == "delivered" and sig.get("truncated"):
                counters["char_cap"] += 1
                reasons["char_cap"].append("truncated")

        if self.store.merges:
            counters["dedup"] += self.store.merges
            reasons["dedup"].append(f"{self.store.merges} duplicate(s)")

        counters["delivered"] = sum(
            1
            for x in self.store.signals.values()
            if x.get("status") == "delivered" and not x.get("truncated")
        )
        return {"counters": counters, "reasons": reasons}

    def savings(self) -> dict[str, Any]:
        """The economics of the firewall, in numbers we can actually defend.

        `chars_saved`  characters that never reached a human: everything halted
                       plus the difference between what agents sent and the
                       capped summary that was stored.

        `noise_pct`    share of submitted signals that produced no human-visible
                       entry (halted, merged, held or queued). Merged signals do
                       reach a digest, but folded into another entry, so they add
                       no new line for a human to read.

        `minutes_saved` is the soft one, so it is modelled openly: 45 seconds
                       per suppressed message (open, orient, dismiss) plus real
                       reading time at 200 wpm for the characters we dropped
                       instead of the ones we kept. It is an estimate and the
                       dashboard labels it as one.
        """
        rejected = self.store.rejected
        sigs = list(self.store.signals.values())
        total = len(sigs) + int(rejected["count"])

        halted = int(rejected["count"]) + sum(
            1 for s in sigs if s.get("status") in ("rejected", "blocked")
        )
        no_entry = halted + self.store.merges + sum(
            1 for s in sigs if s.get("status") == "held"
        )
        noise_pct = (no_entry / total * 100.0) if total else 0.0

        kept_chars = sum(int(s.get("chars", 0)) for s in sigs if s.get("status") != "blocked")
        # Saved = everything we halted outright + the difference between what
        # the agent sent and the capped summary a human would have had to read.
        saved_chars = int(rejected["chars"])
        for s in sigs:
            raw = int(s.get("raw_chars") or 0)
            kept = int(s.get("chars", 0))
            if s.get("status") in ("rejected", "blocked"):
                saved_chars += raw or kept
            elif raw > kept:
                saved_chars += raw - kept
        # A wall of text that was rejected was *read* by the sender's agent, not
        # by us; the human cost we avoided is the whole payload.
        minutes = halted * (PER_MESSAGE_SECONDS / 60.0)
        words_dropped = saved_chars / CHARS_PER_WORD
        minutes += words_dropped / READING_WPM

        return {
            "signals_submitted": total,
            "signals_stopped": halted,
            "noise_pct": round(noise_pct, 1),
            "chars_saved": saved_chars,
            "chars_kept": kept_chars,
            "minutes_saved": int(round(minutes)),
            "per_message_seconds": PER_MESSAGE_SECONDS,
            "reading_wpm": READING_WPM,
        }

    def status(self, agent: str | None = None) -> dict[str, Any]:
        sigs = list(self.store.signals.values())
        by_verdict: dict[str, int] = {}
        for s in sigs:
            by_verdict[s["status"]] = by_verdict.get(s["status"], 0) + 1
        blocked_chars = 0
        delivered_chars = 0
        for s in sigs:
            if s["status"] in ("rejected", "blocked"):
                blocked_chars += int(s.get("chars", 0))
            else:
                delivered_chars += int(s.get("chars", 0))
        return {
            "pipeline": PIPELINE_ORDER,
            "config": {
                k: self.cfg[k]
                for k in (
                    "fluff_threshold",
                    "importance_threshold",
                    "char_cap",
                    "dedup_similarity",
                    "digest_interval_hours",
                    "quiet_hours",
                )
            },
            "counts": {
                "signals": len(sigs),
                "by_verdict": by_verdict,
                "conflicts": len(self.store.conflicts),
                "artifacts_quarantined": len(self.store.artifacts),
                "artifacts_released": len(self.store.released_artifacts()),
                "batches": len(self.store.batches),
            },
            "characters": {
                "admitted": delivered_chars,
                "suppressed_at_door": blocked_chars + int(self.store.rejected["chars"]),
            },
            "rejected": dict(self.store.rejected),
            "stages": self.stage_counters(),
            "savings": self.savings(),
            "recent": [
                {
                    "id": s["id"],
                    "sender": s["sender"],
                    "recipient": s["recipient"],
                    "goal": s["goal"],
                    "status": s["status"],
                    "importance": s["importance"],
                    "fluff_score": s["fluff_score"],
                    "created_at": s["created_at"],
                }
                for s in sorted(sigs, key=lambda x: x["created_at"], reverse=True)[:20]
            ],
        }

    # =============================================================== helpers
    def _schema_hint(self) -> str:
        return (
            "Submit this exact shape: "
            '{"sender":"agent-a","recipient":"agent-b","channel":"mcp","intent":'
            '{"goal":"<imperative, 8-200 chars>","summary":"<facts, <=240 chars, <=2 lines>",'
            '"expected_action":"approve|review|decide|schedule|deploy|fix|reply|escalate|'
            'confirm|read|none","urgency":"blocking|high|normal|low|fyi",'
            '"deadline":null,"artifacts":[],"touches":[],"refs":[]}}'
        )


def _looks_like_filename(value: str) -> bool:
    """Distinguish `plan-v2.md` from an opaque `art_000123` handle."""
    return "." in value and " " not in value.strip()


def _short_err(exc: Exception) -> str:
    text = str(exc).replace("\n", " ")
    return text[:300]


def strip_none(s: str) -> str:
    return (s or "").strip()
