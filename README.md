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

```mermaid
flowchart LR
    subgraph agents["Personal agents · one per person, any vendor"]
        direction TB
        A1["pm-agent"]
        A2["support-agent"]
        A3["lead-agent"]
        A4["eng-agent<br/><i>contractor</i>"]
        A5["vendor-agent<br/><i>external</i>"]
    end

    subgraph gw["Diakrisis · the only door out"]
        direction TB
        T["Intent turnstile<br/>9 gates, deterministic"]
        S[("Sandbox<br/>artifact bytes<br/>conflict ledger<br/>audit trail")]
    end

    A1 & A2 & A3 & A4 & A5 -->|"MCP · structured intent"| T
    T -->|"quarantined bytes"| S
    T ==>|"one digest, batched"| H["Human<br/>Slack · email · tickets"]
    S -.->|"stub only:<br/>[AI Draft — Unverified]"| H

    classDef agent fill:#f4f2ec,stroke:#d8d2c6,color:#45413c
    classDef door fill:#fdf3ee,stroke:#c96442,color:#1f1e1c
    classDef sand fill:#faf1dd,stroke:#b07d1f,color:#1f1e1c
    classDef human fill:#eaf2ec,stroke:#4a7c59,color:#1f1e1c
    class A1,A2,A3,A4,A5 agent
    class T door
    class S sand
    class H human
```

> **The one rule:** nothing reaches a human channel except (a) a structured
> signal that passed every gate, or (b) a one-line `[AI Draft — Unverified]`
> stub. Agents never talk to Slack, email or the tracker directly.

---

## How it works, in plain language

Six steps, in the order they happen. Each one is a sentence you could say out
loud to a colleague.

**1. The agent has to knock, not barge in.**
Agents are not given Slack credentials. They are given *one* MCP server —
Diakrisis — and one tool, `submit_signal`. To use it they must fill in a strict
form: a `goal` (one imperative sentence), a `summary` (hard facts, 240 chars,
two lines max), the one `expected_action` a human should take, and how `urgent`
it really is. No form, no delivery.

**2. The form is checked before the prose is read.**
Cheapest gate first. If a field is missing, a key is extra, or the agent claims
`fyi` while demanding approval, the signal is rejected instantly, and the reply
contains the exact shape to resubmit. Catching this first means we never spend
effort scoring a message that was malformed anyway.

**3. Fluff is measured, then refused.**
The `goal` and `summary` are scored 0–100 for signal density: hedging ("I
think", "perhaps"), filler ("just wanted to", "circle back"), self-narration
("I've been thinking"), repetition (the same 4-word phrase three times), and
verbosity. Below 55 the message is rejected — *with a compressed rewrite of its
own content* attached, so the agent learns the shape rather than resending it
louder.

**4. Then four gates ask whether this message has the right to exist.**
`char_cap` truncates anything over 240 chars on a clean sentence boundary.
`permission` compares the sender's trust tier against the action, the channel
and the urgency it claimed — an external vendor may file a ticket but may not
request a production deploy. `version_clutter` refuses `plan-v2.md` and
`final-v4.md` and hands back a `diff --git` instruction instead. `conflict`
checks declared `touches` against writes already accepted in the window; the
first write wins, and the challenger gets a ledger entry rather than silently
moving the meeting a second time.

**5. Duplicates collapse; importance decides.**
A near-identical ask (≥ 58% similar, same recipient, same action) is `merged`
into the existing digest entry — ten agents reporting one outage produce one
line, not ten. Survivors are scored for importance, and anything under the floor
is `held`: still recorded, still visible as "suppressed" in the digest, just
not allowed to interrupt.

**6. The clock has the final say.**
Recipient-local quiet hours (default 22:00–09:00) turn a would-be ping into a
`queued` item for the next digest window. One exception, deliberately narrow: a
signal that is *both* blocking and highly important breaks the glass, because a
firewall that swallows a production outage at 3 AM is worse than no firewall.

**What a human then sees** is one batched digest: goal + summary lines, sorted
blocking-first, duplicates collapsed into `+2 dup`, low-importance items listed
under "suppressed" rather than deleted. Every message in it is ≤ 240 characters
because nothing else was allowed through.

**What happens to everything else** is the point. Rejected walls of text,
blocked writes and quarantined artifacts never touch the channel. The agent gets
a receipt explaining precisely which gate stopped it and what to do instead.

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

```mermaid
flowchart TD
    IN(["Agent submits an envelope<br/>goal · summary · action · urgency"])

    IN --> G1{"01 schema<br/>all fields present?"}
    G1 -->|"missing / extra"| X1(["REJECTED<br/>returns the exact shape"])
    G1 -->|"valid"| G2{"02 fluff<br/>score ≥ 55?"}
    G2 -->|"hedging, filler, loops"| X2(["REJECTED<br/>+ compressed rewrite"])
    G2 -->|"clean"| G3["03 char_cap<br/>240 chars, clean cut"]
    G3 --> G4{"04 permission<br/>tier allows this?"}
    G4 -->|"no"| X3(["BLOCKED<br/>+ allowed list"])
    G4 -->|"yes"| G5{"05 version_clutter<br/>plan-v2.md?"}
    G5 -->|"copy of a primary"| X4(["BLOCKED<br/>+ diff instruction"])
    G5 -->|"new or in-place"| G6{"06 conflict<br/>same resource, other value?"}
    G6 -->|"contradicts an accepted write"| X5(["BLOCKED<br/>+ ledger entry"])
    G6 -->|"clear"| G7{"07 dedup<br/>≥ 58% similar?"}
    G7 -->|"duplicate"| X6(["MERGED<br/>folds into existing entry"])
    G7 -->|"distinct"| G8{"08 importance<br/>≥ 35?"}
    G8 -->|"yes"| G9{"09 quiet_hours<br/>recipient awake?"}
    G8 -->|"no"| X7(["HELD<br/>digest-only, still visible"])
    G9 -->|"asleep"| X8(["QUEUED<br/>next digest window"])
    G9 -->|"awake, or break-glass"| OK(["DELIVERED<br/>may interrupt"])

    classDef stop fill:#fbebe8,stroke:#a8443c,color:#8a2f28
    classDef soft fill:#faf1dd,stroke:#b07d1f,color:#7a5510
    classDef pass fill:#f4f2ec,stroke:#d8d2c6,color:#45413c
    classDef ok fill:#eaf2ec,stroke:#4a7c59,color:#23583a
    classDef io fill:#ffffff,stroke:#c96442,color:#1f1e1c

    class X1,X2,X3,X4,X5 stop
    class X6,X7,X8 soft
    class G1,G2,G3,G4,G5,G6,G7,G8,G9 pass
    class OK ok
    class IN io
```

Read it as one question per stage: *is this well-formed, is it factual, is it
small enough, is it allowed, does it exist already as a copy, does it contradict
someone, is it a duplicate, does it matter, and is now a reasonable time?*
Anything that fails a question leaves through the side door with a receipt.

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

## The mark

<img src="assets/logo-3d.png" alt="Diakrisis" width="260" align="right">

A sieve, because it is the oldest filter there is and everyone already knows how
one works: coarse material stays behind, only what is fine enough falls through.
That is the entire product, so the logo does not have to explain it.

It is **generated geometry, not a drawing** (`assets/make_logo.py`, no
dependencies). Two details carry it, and both had to be corrected:

- **The weave is square.** Concentric rings crossed by radial spokes converge
  on one centre point and read as a spider web. A real sieve is a square weave;
  a sheared square has no implied centre.
- **The mesh sits inside the drum.** Looking down into a cylinder at an angle
  compresses the far half of the floor and shifts the whole plane down by an
  amount proportional to depth. That projection (`FLOOR_DROP`, `FLOOR_FLAT`) is
  what makes the weave read as recessed behind the rim rather than painted
  across the opening.
- **Nothing is translucent.** Every tone is an opaque shape in the layer order.
  An earlier version painted a highlight arc at partial opacity over the floor,
  and it read as a transparent curve rather than as light. Depth comes from
  shading — the interior is darker because it faces away from the light, and
  the drum wall darkens toward its base — not from blending.
- **No stroke crosses the silhouette.** A stroked arc on the rim's front edge
  pushed half its width past the outline and left notches at the sides.

Three size tiers, because a 22x22 weave at 16px is under 1px of wire per thread
and fuses into a flat disc. Each tier was rendered at the sizes it is meant for
and compared before being committed:

| File | Weave | Use at |
|---|---|---|
| `logo.svg` | 22 × 22 | ≥ 128px |
| `logo-compact.svg` | 15 × 15 | 48–128px |
| `logo-icon.svg` | 9 × 9 | 16–48px, favicon |
| `logo-mono.svg` | single colour | stamps, one-colour print |

`favicon.ico` carries 16, 32, 48 and 256px in one file. The dashboard serves all
of these from `static/`; `assets/` holds the source and the generator.

For contexts that want a photographic mark rather than a vector — a README
banner, a slide, a store listing — `assets/logo-3d.png` is a **real render**,
not a shaded SVG. `assets/render3d.py` models an actual laboratory test sieve:
a thin steel band with a rolled edge, a fine screen clamped just below the rim,
brushed stainless for the body. The drum, bore and edge are signed-distance
geometry ray-marched per pixel; the screen is a procedural weave evaluated
analytically, because a mesh that fine cannot be marched as individual wire
without aliasing into noise. Dev-only (numpy + pillow, about a minute at
1400px); the shipped SVG needs neither.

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
