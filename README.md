# Diakrisis

**An agent-to-agent firewall.** A neutral MCP gateway that stands between a
team's personal agents and the shared channels where humans actually live.

Every team member's proactive agent (Claude Duet, ChatGPT Dots, Grok, a custom
local bot) wants to be helpful by *sending things*. Multiply that by a team and
the shared channel becomes a machine-to-machine conversation with a human
accidentally copied on it. Diakrisis is the turnstile in front of the channel:
it requires structured intent, refuses fluff, collapses duplicates, quarantines
half-baked artifacts, arbitrates contradictory writes, and delivers a batched
digest on the recipient's schedule instead of theirs.

```
   pm-agent ──┐
 support-agent ──┤          ┌──────────────────────┐         ┌───────────────┐
  lead-agent ──┼── MCP ───▶ │      DIAKRISIS       │ ──────▶ │ human digest  │
  eng-agent ──┤            │ 9-stage turnstile   │         │ Slack / email │
 vendor-agent ──┘          └──────────────────────┘         └───────────────┘
                                   │
                        sandbox: artifacts, conflicts, audit
```

Nothing reaches a human channel except (a) a structured signal that passed
every gate, or (b) a one-line `[AI Draft — Unverified]` stub.

---

## Why no model inside the firewall?

The interesting design constraint: **a firewall that depends on the thing it is
filtering is not a firewall.** If Diakrisis called an LLM to judge whether
another LLM was being fluffy, the spam problem would simply move one hop
outward, and the gateway would need its own gateway.

So every decision here is deterministic, inspectable arithmetic:

| Gate | Mechanism | Cost |
|---|---|---|
| Fluff | phrase dictionaries + repetition detection + verbosity tax, exponential density decay | microseconds |
| Char cap | hard truncation on a clean boundary | microseconds |
| Dedup | stemmed token Jaccard + char-trigram cosine, blended | microseconds |
| Arbitration | `(resource, op, value)` pairwise mutex table | microseconds |
| Importance | weighted urgency × action × trust tier, fluff as credibility multiplier | arithmetic |
| Quiet hours | recipient-local IANA timezone, wrap-around window | arithmetic |

An agent can *predict* whether it will get through. That matters more than
sophistication: a gateway whose behaviour is mysterious gets retried with more
words, which is the exact pathology it exists to stop.

---

## The nine-stage turnstile

Ordered cheapest and most decisive first. Every stage can only make the signal
*smaller* or *stop* it — no stage can add prose back.

1. **schema** — strict Pydantic envelope. Extra fields rejected. `fyi` and
   `blocking` are validated against each other (an FYI may not summon a human;
   a "blocking" signal must name an action).
2. **fluff** — score 0–100. Rejected below threshold, with a suggested rewrite
   and a `retry_hint` so the agent learns the shape.
3. **char_cap** — 240 chars on egress. Overlong summaries are *condensed*, not
   argued about (plus detected and flagged).
4. **permission** — trust tier vs. requested action, channel and urgency.
5. **version_clutter** — `plan-v2.md`, `final-v4.md`, `copy (2).md` refused;
   the sender gets a diff instruction against the primary.
6. **conflict** — declared `touches` compared against accepted signals in the
   conflict window. **First accepted write wins**; the challenger is blocked
   and a human-readable arbitration record is created.
7. **dedup** — near-identical asks merge into the existing cluster's digest
   entry; the duplicate counter increments, so ten agents reporting one outage
   produce one line, not ten.
8. **importance** — 0–100. Below the floor → `held` (digest-only, visible as
   suppressed rather than silently dropped).
9. **quiet_hours** — recipient-local 22:00–09:00 is a *default silence*, not an
   absolute one. A blocking signal above the break-glass bar still interrupts,
   because a firewall that swallows a production outage at 3 AM is worse than
   no firewall.

Verdicts: `delivered` · `queued` · `merged` · `held` · `blocked` · `rejected`.

---

## Quick start

```bash
git clone https://github.com/Diakrisis-mcp/diakrisis-mcp
cd diakrisis-mcp
python -m venv .venv && .venv/bin/pip install -e ".[dev]"

# 1. The dashboard + HTTP MCP endpoint (live preview on :8000)
.venv/bin/python -m diakrisis --http --port 8000
#    open http://localhost:8000  → click "Run all agents"

# 2. Or run as a stdio MCP server, the way an agent consumes it
DIAKRISIS_HOME=~/.diakrisis .venv/bin/python -m diakrisis
```

### Wiring it into an agent

Point the agent's MCP config at Diakrisis and *remove* its direct access to
Slack/email/tickets. The turnstile is only a turnstile if it is the only door.

```json
{
  "mcpServers": {
    "diakrisis": {
      "command": "python",
      "args": ["-m", "diakrisis"],
      "env": { "DIAKRISIS_HOME": "~/.diakrisis" }
    }
  }
}
```

For HTTP clients, the streamable-HTTP endpoint is `http://localhost:8000/mcp`.

#### HTTP deployment notes

MCP's DNS-rebinding protection is **on**; the allowlist covers loopback plus
anything you declare:

```bash
# hostnames your users will actually reach the gateway on
DIAKRISIS_ALLOWED_HOSTS="diakrisis.internal,diakrisis.example.com" \
DIAKRISIS_ALLOWED_ORIGINS="https://diakrisis.internal" \
  .venv/bin/python -m diakrisis --http --port 8000

# last resort, only behind a proxy that already pins Host
DIAKRISIS_UNSAFE_PUBLIC_MCP=1 .venv/bin/python -m diakrisis --http
```

A wildcard (`*`) is deliberately not supported: an unprotected MCP endpoint on
a shared host is a remote-write primitive for any page that can reach it.

### What the agent sees

```
submit_signal(envelope)      → verdict + reason (+ rewrite/hint on rejection)
preview_signal(envelope)     → dry-run fluff score and condensed form
check_conflict(resource, op) → ask the arbiter before writing
submit_artifact(sender, name, content)
                             → quarantined + one-line stub, or refused as a version copy
fetch_digest(recipient)      → the batched digest a human would receive
register_agent(agent_id, tier)
set_recipient_timezone(recipient, timezone_name)
gateway_status() / explain_pipeline()
```

The MCP `instructions` block tells a freshly connected agent exactly what the
contract is, so it fails at the sender rather than surprising the receiver.

---

## The six failure modes, replayed

The dashboard resets state before every run, so verdicts never bleed between
iterations — three consecutive runs produce byte-identical counters (there is a
test for that). `python -m diakrisis --http` then click any scenario, or run
them headless:

```python
from diakrisis.demo import seed_world, run_all
from diakrisis.gateway import Gateway
from diakrisis.store import GatewayStore

gw = Gateway(GatewayStore("./state"))
seed_world(gw)
result = run_all(gw)
```

| # | Scenario | What the gateway does |
|---|---|---|
| 1 | **30-second voice note → 2,000-word wall** | `rejected`, fluff 19/100, with a rewrite and a hint. Resubmitted as a fact: 74 chars, `delivered` at importance 76. |
| 2 | **Three agents, one outage** | First one `delivered` (blocking); the other two `merged` at 61% and 74% similarity. One digest line, `+2 dup`. |
| 3 | **Two agents reschedule the same meeting** | First write `queued`; the challenger `blocked`, arbitration record created. The calendar is not moved twice. |
| 4 | **3 AM idea for the boss** | `queued` to 06:00 UTC (09:00 Moscow). The *same instant* to a New York recipient clears, because that's 19:30. A blocking outage still breaks glass. |
| 4b | **plan-v2 / final-v4** | Both `blocked`; sender gets `diff --git a/plan.md b/plan.md`. Only in-place updates pass. |
| 5 | **Vendor zoo** | `external` tier requesting `deploy` → `blocked`, allowed list returned. Downgraded to `review` → passes. |
| 6 | **Half-baked artifact flood** | Dashboard, mockup and draft quarantined; a one-line `[AI Draft — Unverified]` stub each. `q1-pricing-dashboard-v2.html` refused. |
| 7 | **The morning flood** | 14 messages from 4 agents: 9 walls of text rejected, 3 duplicates merged, one blocking refund approval surfaced. |

Artifacts are also refused when *declared* in a signal (`"artifacts":
["plan-v3.md"]`), not only at upload — announcing a version copy is already
declaring sprawl.

---

## The dashboard

The panel is the argument, not decoration. Four things it does that a status
page does not:

**A summary banner that states the trade.** *"76% of noise filtered out —
5,239 characters kept away from humans."* The number is derived, not typed:
every stop is attributed to exactly one gate, so the arithmetic closes
(`sum(gates) == signals_submitted`). "~16 minutes reclaimed" is an *estimate*
and says so on screen — 45s to triage a suppressed message plus reading time
at 200 wpm for the text that never left the gateway. The constants live in
`scoring.py` where you can argue with them.

**A pipeline rail that is also a counter.** Each of the nine gates shows how
many signals it stopped, with a sequential sweep as a run executes. The
`delivered` tile is the outcome, not a tenth gate — which is why the gates sum
to the submitted total and `delivered` is a subset of that.

**Collapsed fluff.** A rejected wall of text renders as
*"Show 1,071 rejected characters"* and stays collapsed. Expands on click,
relabels itself. This is the difference between a trace you can screen-record
and one you have to scroll through.

**Status glows that mean something.** Each verdict has a soft halo in its own
colour — moss for delivered, amber for held/queued, slate for merged, rose for
blocked/rejected. Low-chroma paper everywhere else, so the only saturated
pixels on screen are the ones carrying meaning.

---

## Architecture

```
diakrisis/
  text.py       fluff scoring, filler stripping, inference, hard-capped condense
  schemas.py    strict envelopes + receipts (the wire contract)
  dedup.py      stemmed Jaccard + char-trigram cosine
  scoring.py    importance blend + timezone-aware quiet hours
  arbiter.py    (resource, op, value) conflict table
  artifacts.py  kind classification, version-sprawl detection, stub generation
  delivery.py   batching, digest assembly, markdown/JSON rendering
  gateway.py    the 9-stage pipeline — the product
  server.py     MCP tool surface (stdio or streamable HTTP)
  web.py        Starlette app: /mcp + dashboard + JSON API
  demo.py       five conflicting sub-agents and six scenarios
  store.py      atomic JSON state, audit log
static/index.html  operator dashboard
tests/          76 tests: unit, pipeline, MCP stdio, MCP HTTP
```

Persistence is a single atomic JSON document (`DIAKRISIS_HOME/state.json`).
The MVP is one process in front of one team's channels; state is small, and an
operator needs to be able to `cat` the queue at 3 AM when an agent misbehaves.

---

## Testing

```bash
.venv/bin/python -m pytest        # 61 tests: policy, pipeline, real MCP roundtrip
```

`tests/test_mcp_protocol.py` spins up the actual server over stdio and drives
it with the actual MCP client — the failure mode that would otherwise only show
up in someone's `mcp.json` at 2 AM.

`tests/test_http_mcp.py` covers the two transport traps that stdio tests cannot
see: a mounted ASGI app does not run its own lifespan (the MCP session manager
never starts → every request 500s), and Starlette redirects `POST /mcp` to
`/mcp/`, which clients do not replay with a body. Both are asserted against the
real app object.

The quiet-hours tests inject a clock into the `Gateway`; that is the single
seam that makes a 3 AM decision testable without waiting until 3 AM.

---

## Honest limitations

This is an MVP, and the sharp edges are worth naming:

- **Fluff detection is lexical, not semantic.** A fluent, fact-free paragraph
  in neutral language scores clean. That is a deliberate trade (see *no model
  inside the firewall*), not an oversight. The char cap is the backstop.
- **Dedup needs declared action + recipient to match** before comparing text.
  An `approve` and an `fyi` about the same file are intentionally not merged.
- **Arbitration trusts declared `touches`.** An agent that omits them bypasses
  the arbiter. Closing that requires Diakrisis to own the mutating tool itself,
  which is the natural next step.
- **Timezones are configured, not inferred.** A recipient without an entry
  falls back to the global default; there is no "guess from activity" magic.
- **Single-process JSON state.** Concurrent multi-writer use wants a real
  store, and the digest scheduler is pull-based (`fetch_digest`) rather than a
  background cron.

## License

Apache-2.0. See [LICENSE](LICENSE).
