"""Filesystem-backed state for the gateway.

A JSON document on disk is the right shape here: the MVP is a single-process
turnstile in front of a team's channels, the state is small, and operators need
to be able to `cat` the queue at 3 AM when an agent misbehaves. No database.

Writes are atomic (temp file + `os.replace`) so a crashed agent cannot leave a
half-written queue behind.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

__all__ = ["GatewayStore", "DEFAULT_CONFIG"]


DEFAULT_CONFIG: dict[str, Any] = {
    "fluff_threshold": 55.0,
    "importance_threshold": 35.0,
    "char_cap": 240,
    "dedup_similarity": 0.58,
    "dedup_window_hours": 48,
    "digest_interval_hours": 4,
    "quiet_hours": {"start": "22:00", "end": "09:00"},
    "default_timezone": "UTC",
    "conflict_window_hours": 24,
    "strict_schema": True,
    "max_artifact_bytes": 2_000_000,
    "recipients": {},
    "agents": {},
}


def _utcnow() -> datetime:
    return datetime.now(UTC)


class GatewayStore:
    """Single-writer, atomic JSON store with an in-process lock."""

    def __init__(self, root: str | Path, state_file: str = "state.json") -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.artifacts_dir = self.root / "artifacts"
        self.artifacts_dir.mkdir(exist_ok=True)
        self.path = self.root / state_file
        self._lock = threading.RLock()
        self._state = self._load()

    # ---------------------------------------------------------------- io
    def _load_fresh(self) -> dict[str, Any]:
        """Factory defaults with no signals — used by the dashboard's reset."""
        import copy

        state: dict[str, Any] = {
            "config": copy.deepcopy(DEFAULT_CONFIG),
            "signals": {},
            "conflicts": {},
            "batches": {},
            "artifacts": {},
            "audit": [],
            "seq": 0,
            "rejected": {"count": 0, "chars": 0, "by_stage": {}},
            "merges": 0,
        }
        return state

    def _load(self) -> dict[str, Any]:
        if self.path.exists():
            try:
                state = json.loads(self.path.read_text("utf-8"))
            except (json.JSONDecodeError, OSError):
                state = {}
        else:
            state = {}
        state.setdefault("config", json.loads(json.dumps(DEFAULT_CONFIG)))
        for key in ("signals", "conflicts", "batches", "artifacts"):
            state.setdefault(key, {})
        state.setdefault("audit", [])
        state.setdefault("seq", 0)
        state.setdefault("rejected", {"count": 0, "chars": 0, "by_stage": {}})
        state.setdefault("merges", 0)
        # merge any newly-added config keys into older state files
        for k, v in DEFAULT_CONFIG.items():
            state["config"].setdefault(k, json.loads(json.dumps(v)))
        return state

    def save(self) -> None:
        with self._lock:
            fd, tmp = tempfile.mkstemp(dir=str(self.root), suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    json.dump(self._state, fh, indent=2, default=_json_default)
                os.replace(tmp, self.path)
            except BaseException:
                if os.path.exists(tmp):
                    os.unlink(tmp)
                raise

    # ------------------------------------------------------------ config
    @property
    def config(self) -> dict[str, Any]:
        return self._state["config"]

    def update_config(self, **kwargs: Any) -> dict[str, Any]:
        with self._lock:
            for k, v in kwargs.items():
                if k in DEFAULT_CONFIG and v is not None:
                    self.config[k] = v
            self.save()
            return dict(self.config)

    def set_recipient(
        self,
        recipient: str,
        timezone_name: str,
        quiet_start: str | None = None,
        quiet_end: str | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            self.config["recipients"][recipient] = {
                "timezone": timezone_name,
                "quiet_start": quiet_start
                or self.config["quiet_hours"]["start"],
                "quiet_end": quiet_end or self.config["quiet_hours"]["end"],
                "digest_interval_hours": self.config["digest_interval_hours"],
            }
            self.save()
            return self.config["recipients"][recipient]

    def register_agent(
        self, agent_id: str, tier: str = "internal", owner: str = ""
    ) -> dict[str, Any]:
        with self._lock:
            self.config["agents"][agent_id] = {"tier": tier, "owner": owner}
            self.save()
            return self.config["agents"][agent_id]

    def agent_tier(self, agent_id: str) -> str:
        return self.config["agents"].get(agent_id, {}).get("tier", "internal")

    # --------------------------------------------------------------- ids
    def next_id(self, prefix: str) -> str:
        with self._lock:
            self._state["seq"] += 1
            return f"{prefix}_{self._state['seq']:06d}"

    # ----------------------------------------------------------- signals
    @property
    def signals(self) -> dict[str, Any]:
        return self._state["signals"]

    def add_signal(self, signal: dict[str, Any]) -> None:
        with self._lock:
            self._state["signals"][signal["id"]] = signal
            self.save()

    def update_signal(self, signal_id: str, **fields: Any) -> dict[str, Any] | None:
        with self._lock:
            sig = self._state["signals"].get(signal_id)
            if sig is None:
                return None
            sig.update(fields)
            self.save()
            return sig

    def recent_signals(
        self,
        hours: float = 48,
        recipient: str | None = None,
        status: str | None = None,
        now: datetime | None = None,
    ) -> list[dict[str, Any]]:
        """Signals created inside the last `hours`, newest first.

        `now` is the caller's clock, and it should always be passed when the
        caller has one. Signals are stamped with the gateway's injected clock,
        so measuring the window against the wall clock instead makes the window
        move independently of the timestamps: with a frozen test clock, every
        signal ages out of the window as real time passes, and the conflict and
        dedup gates stop firing partway through the day. That is a real fault,
        not only a test artefact — a queue replaying old signals would have
        every one of them silently fall out of the conflict window.
        """
        cutoff = (now or _utcnow()) - timedelta(hours=hours)
        out = []
        for sig in self._state["signals"].values():
            try:
                created = datetime.fromisoformat(sig["created_at"])
            except (KeyError, ValueError):
                continue
            if created.tzinfo is None:
                created = created.replace(tzinfo=UTC)
            if created < cutoff:
                continue
            if recipient and sig.get("recipient") != recipient:
                continue
            if status and sig.get("status") != status:
                continue
            out.append(sig)
        out.sort(key=lambda s: s["created_at"], reverse=True)
        return out

    # --------------------------------------------------------- conflicts
    @property
    def conflicts(self) -> dict[str, Any]:
        return self._state["conflicts"]

    def add_conflict(self, record: dict[str, Any]) -> None:
        with self._lock:
            self._state["conflicts"][record["id"]] = record
            self.save()

    # ---------------------------------------------------------- batches
    @property
    def batches(self) -> dict[str, Any]:
        return self._state["batches"]

    def add_batch(self, batch: dict[str, Any]) -> None:
        with self._lock:
            self._state["batches"][batch["batch_id"]] = batch
            self.save()

    def update_batch(self, batch_id: str, **fields: Any) -> dict[str, Any] | None:
        with self._lock:
            b = self._state["batches"].get(batch_id)
            if b is None:
                return None
            b.update(fields)
            self.save()
            return b

    # -------------------------------------------------------- artifacts
    @property
    def artifacts(self) -> dict[str, Any]:
        return self._state["artifacts"]

    def add_artifact(self, record: dict[str, Any]) -> None:
        with self._lock:
            self._state["artifacts"][record["artifact_id"]] = record
            self.save()

    def update_artifact_release(self, artifact_id: str, by: str = "human") -> None:
        with self._lock:
            rec = self._state["artifacts"].get(artifact_id)
            if rec is None:
                return
            rec["released"] = True
            rec["released_by"] = by
            rec["released_at"] = _utcnow().isoformat()
            self.save()

    def released_artifacts(self) -> list[dict[str, Any]]:
        return [a for a in self._state["artifacts"].values() if a.get("released")]

    # --------------------------------------------------------- rejections
    def record_rejection(self, chars: int, sender: str = "", stage: str = "") -> None:
        """Rejected traffic never becomes a signal, but its *volume* matters.

        The headline promise of the product is "characters that never reached a
        human"; if we do not count what we stopped, that number is a half-truth.
        The per-stage tally is what the dashboard renders as "stopped here".
        """
        with self._lock:
            bucket = self._state.setdefault(
                "rejected", {"count": 0, "chars": 0, "by_stage": {}}
            )
            bucket.setdefault("by_stage", {})
            bucket["count"] += 1
            bucket["chars"] += max(0, int(chars))
            if stage:
                bucket["by_stage"][stage] = bucket["by_stage"].get(stage, 0) + 1
            self.save()

    def record_merge(self) -> None:
        """A merged duplicate never becomes a signal, so it needs its own tally.

        Without this the dedup stage would always read zero on the dashboard,
        which would make the most satisfying gate look like it never fires.
        """
        with self._lock:
            self._state["merges"] = int(self._state.get("merges", 0)) + 1
            self.save()

    @property
    def merges(self) -> int:
        return int(self._state.get("merges", 0))

    @property
    def rejected(self) -> dict[str, Any]:
        bucket = self._state.get("rejected", {"count": 0, "chars": 0, "by_stage": {}})
        bucket.setdefault("by_stage", {})
        return bucket

    # ------------------------------------------------------------ audit
    def audit(self, event: str, **fields: Any) -> None:
        with self._lock:
            self._state["audit"].append(
                {"at": _utcnow().isoformat(), "event": event, **fields}
            )
            # keep the log bounded; this is an MVP turnstile, not a SIEM
            if len(self._state["audit"]) > 5000:
                del self._state["audit"][:1000]
            self.save()

    @property
    def audit_log(self) -> list[dict[str, Any]]:
        return self._state["audit"]

    def reset(self) -> None:
        """Wipe state back to factory defaults, bytes included.

        The dashboard resets before every demo run so verdicts never mix across
        iterations. Clearing the artifact directory matters: a stale
        `plan.md` on disk would make the next run refuse `plan.md` as a
        version copy of a file the operator can no longer see.
        """
        with self._lock:
            self._state = self._load_fresh()
            for child in self.artifacts_dir.iterdir():
                if child.is_file():
                    try:
                        child.unlink()
                    except OSError:
                        pass
            self.save()

    def snapshot(self) -> dict[str, Any]:
        """Read-only view for the dashboard."""
        return json.loads(json.dumps(self._state, default=_json_default))


def _json_default(obj: Any) -> Any:
    if isinstance(obj, datetime):
        return obj.isoformat()
    if hasattr(obj, "value"):  # Enum
        return obj.value
    raise TypeError(f"not JSON serialisable: {type(obj)!r}")
