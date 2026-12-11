# Diakrisis API

Diakrisis exposes three surfaces over the same pipeline:

| Surface | Endpoint | For |
|---|---|---|
| MCP stdio | `python -m diakrisis` | an agent's local MCP client |
| MCP streamable HTTP | `POST /mcp` | remote/hosted agent runtimes |
| Operator JSON/HTTP | `/api/*` + dashboard at `/` | humans watching the firewall |

Every surface calls the same `Gateway.submit`.

---

## 1. The envelope

This is the strict contract. `extra="forbid"` — unknown keys are rejected, not
ignored, because an agent that "adds a note" is an agent that will smuggle prose.

```jsonc
{
  "sender": "pm-agent",          // ^[a-z0-9][a-z0-9._-]*$
  "recipient": "dana",
  "channel": "slack",            // slack | email | ticket | mcp | sms
  "client_trace": "run-8842",    // optional idempotency key
  "intent": {
    "goal": "Approve the enterprise pricing tier before Friday.",   // 8..200 on egress
    "summary": "Pricing draft ready. Enterprise tier undecided; blocks launch.", // <=240 chars, <=2 lines
    "expected_action": "approve",  // approve review decide schedule deploy fix reply
                                   // escalate confirm read none
    "urgency": "high",             // blocking high normal low fyi
    "deadline": "2026-12-12T17:00:00Z",   // optional, ISO-8601
    "artifacts": ["plan.md"],             // quarantined on arrival
    "touches": [                          // shared-resource mutations, for arbitration
      { "resource": "calendar:architecture-review", "op": "reschedule", "value": "tue-10:00" }
    ],
    "refs": []
  }
}
```

`touches[].op` ∈ `create update delete reschedule cancel approve reject merge`.

### Cross-field rules the schema enforces

- `urgency: "fyi"` may not request `approve/decide/…` — an FYI must not summon
  a human. Allowed actions are `read` and `none`.
- `urgency: "blocking"` must request an action — if nobody must do anything,
  nothing is blocking.
- `goal` and `summary` are limited to two non-empty lines.

---

## 2. Verdicts

| Verdict | Meaning | What the sender should do |
|---|---|---|
| `delivered` | Cleared to interrupt now. | Nothing. |
| `queued` | Accepted; held for the next digest window. | Nothing; it is in the queue. |
| `merged` | Duplicate of an existing signal; folded into its digest entry. | Stop. Do not resend. |
| `held` | Accepted but below the importance floor; digest-only. | Nothing, but consider whether it needed sending. |
| `blocked` | Conflict, permission, or version sprawl. | Read `reason` and `retry_hint`; do not retry verbatim. |
| `rejected` | Malformed or too fluffy. | **Compress**, per `suggested` / `retry_hint`. |

Every receipt carries `reason`. Rejections additionally carry `suggested`
(the compressed rewrite) and `retry_hint` (the shape to resubmit).

---

## 3. MCP tools

| Tool | Arguments | Returns |
|---|---|---|
| `submit_signal` | `envelope` | the receipt |
| `preview_signal` | `envelope` | dry-run fluff score + condensed goal/summary; submits nothing |
| `check_conflict` | `resource`, `op`, `value?`, `sender?` | `would_conflict`, matching conflicts, tie-break rule |
| `submit_artifact` | `sender`, `name`, `content`, `kind?`, `summary?`, `base64_encoded?` | `stub` or refusal with a diff instruction |
| `release_artifact` | `artifact_id`, `by?` | marks released for human review (does not post) |
| `fetch_digest` | `recipient`, `markdown?` | the batch: entries, suppressed low-importance items |
| `mark_digest_delivered` | `batch_id` | closes the batch, flips its signals to `delivered` |
| `set_recipient_timezone` | `recipient`, `timezone_name`, `quiet_start?`, `quiet_end?` | stored policy |
| `register_agent` | `agent_id`, `tier`, `owner?` | stored trust tier |
| `gateway_status` | — | counters, thresholds, recent signals |
| `explain_pipeline` | — | ordered stages, thresholds, an example envelope |

### Trust tiers

| Tier | Allowed actions | Channels | Max urgency |
|---|---|---|---|
| `internal` | all | all | `blocking` |
| `contractor` | read review reply confirm fix schedule | slack email ticket mcp | `high` |
| `external` | read reply review none | mcp ticket | `normal` |
| `untrusted` | read none | ticket | `low` |

Unregistered agents default to `internal`. **Register every agent that sends
through the gateway** — a vendor bot that forgets to register gets internal
privileges, which is the opposite of what you want.

---

## 4. HTTP operator API

| Method | Path | Returns |
|---|---|---|
| `GET` | `/health` | liveness |
| `GET` | `/api/state` | full snapshot: status, config, signals, conflicts, artifacts, batches, audit, and the dashboard's `status.stages` / `status.savings` blocks |
| `GET` | `/api/scenarios` | the six demo scenarios |
| `GET` | `/api/demo` | seeds the agent cast and runs everything |
| `GET` | `/api/demo/{scenario}` | runs one scenario, returns the step-by-step trace |
| `POST` | `/api/submit` | submits one envelope (same verdicts as MCP) |
| `GET` | `/api/digest/{recipient}` | digest as JSON |
| `GET` | `/api/digest/{recipient}.md` | digest as Markdown |
| `POST` | `/api/reset` | wipes state and quarantine bytes (operator only; the dashboard calls this before every demo run) |

```bash
curl -s localhost:8000/api/submit -H 'content-type: application/json' -d '{
  "sender":"pm-agent","recipient":"dana","channel":"slack",
  "intent":{"goal":"Approve the enterprise pricing tier.","summary":"Blocks Friday launch.",
            "expected_action":"approve","urgency":"high"}
}'
```

---

## 5. Instrumentation

`GET /api/state` carries two blocks the dashboard renders. Both are derived
from receipts already returned to senders — nothing is recomputed separately.

`status.stages.counters` — how many signals each gate stopped:

```jsonc
{ "schema": 1, "fluff": 9, "char_cap": 1, "permission": 2,
  "version_clutter": 2, "conflict": 1, "dedup": 3, "importance": 4,
  "quiet_hours": 6, "delivered": 3 }
```

The nine gate counters always sum to `savings.signals_submitted`: every signal
is accounted for by exactly one gate, or it ran all nine. `delivered` is the
subset that ran the whole gauntlet unmodified, so it is *not* part of that sum.
`char_cap` only owns a signal that would otherwise have passed untouched —
otherwise a held signal would be counted twice.

`status.savings` — the economics:

| Field | Meaning |
|---|---|
| `signals_submitted` | accepted + rejected, this run only |
| `signals_stopped` | halted outright (rejected/blocked) |
| `noise_pct` | share that produced no new human-visible entry (halted + merged + held) |
| `chars_saved` | halted payloads + the compression the char cap applied |
| `minutes_saved` | `stopped × 45s` + reading time for saved chars at 200 wpm |
| `per_message_seconds`, `reading_wpm` | the constants used, surfaced so the estimate is auditable |

## 6. HTTP transport configuration

| Env var | Purpose |
|---|---|
| `DIAKRISIS_HOME` | state directory (default `~/.diakrisis`) |
| `DIAKRISIS_ALLOWED_HOSTS` | comma-separated hostnames for DNS-rebinding protection; loopback is always allowed |
| `DIAKRISIS_ALLOWED_ORIGINS` | comma-separated origins, for browser-based MCP clients |
| `DIAKRISIS_UNSAFE_PUBLIC_MCP=1` | disable rebinding protection entirely |
| `DIAKRISIS_NOW` | pin the gateway clock (ISO-8601), for reproducing quiet-hours behaviour |

`POST /mcp` is served directly — no 307 to `/mcp/`. Foreign `Host` headers get
`421`. There is no wildcard option.

## 7. Thresholds

Adjustable in `state.json` under `config` (or via `GatewayStore.update_config`):

| Key | Default | Effect |
|---|---|---|
| `fluff_threshold` | 55 | minimum fluff score to pass stage 2 |
| `char_cap` | 240 | hard egress character cap |
| `importance_threshold` | 35 | below this → `held` |
| `dedup_similarity` | 0.58 | merge threshold for stage 7 |
| `dedup_window_hours` | 48 | how far back dedup looks |
| `conflict_window_hours` | 24 | how long first-write-wins holds |
| `digest_interval_hours` | 4 | digest grid |
| `quiet_hours` | 22:00–09:00 | global default, overridable per recipient |
| `max_artifact_bytes` | 2,000,000 | quarantine size limit |
