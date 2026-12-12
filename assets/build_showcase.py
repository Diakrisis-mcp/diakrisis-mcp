#!/usr/bin/env python3
"""Build the showcase animation: a single self-contained HTML file.

The piece is vertical on purpose. A sieve only means anything with something
falling through it, so the composition is a chute of agent traffic descending
into the mesh and out the other side. Anything else would be a picture of a
logo with text next to it.

Every number on screen comes from the real pipeline (see NUMBERS below, taken
from `run_all` on the demo world). An animation that shows invented figures is
a lie told at 60 frames per second.
"""

from __future__ import annotations

import base64
import io
import pathlib

from PIL import Image

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "showcase.html"
LOGO = ROOT / "diakrisis" / "webui" / "logo-512.png"   # square, transparent
MARK = ROOT / "assets" / "logo-3d.png"                # the mark's own aspect

# --- real output of run_all on the seeded demo world ---------------------
NUMBERS = {
    "signals": 14,
    "chars_suppressed": 4469,
    "chars_admitted": 1414,
    "delivered": 4,
    "queued": 6,
    "held": 4,
    "rejected": 15,
    "artifacts": 3,
    "conflicts": 1,
}

STAGES = [
    ("schema", "Strict envelope", "goal · summary · action · urgency. Unknown fields rejected."),
    ("fluff", "Fluff wall", "No ask, no fact, no deadline → refused with a rewrite."),
    ("char_cap", "Character cap", "Condensed to 240 chars, or it does not leave."),
    ("permission", "Permission tier", "A contractor cannot approve. An external agent cannot deploy."),
    ("version_clutter", "Version sprawl", "plan-v2, final-v4 → a diff against the primary doc."),
    ("conflict", "Conflict arbiter", "Two agents moving the same meeting: first write wins."),
    ("dedup", "Deduplication", "Same outage from three angles → one line, +2 dup."),
    ("importance", "Importance floor", "Low-value pings are held, not delivered."),
    ("quiet_hours", "Quiet hours", "22:00–09:00 in the recipient's timezone → morning digest."),
]


# The sieve is drawn at 210 CSS px. Embedding it at 96px upscaled it 2.2x on a
# normal display and 4.4x on a retina one, which is why it looked like mush.
# It is embedded at the source resolution (512) and let the browser downscale.
# WebP rather than PNG: at this size PNG costs 205 KB and WebP 47 KB for the
# same pixels, and the whole file is base64-inlined, so a byte is worth 1.33.
LOGO_PX = 512
LOGO_MIME = "image/webp"


def _webp(im: Image.Image, quality: int = 92) -> str:
    buf = io.BytesIO()
    im.save(buf, format="WEBP", quality=quality, method=6)
    return base64.b64encode(buf.getvalue()).decode()


def logo_b64() -> str:
    """The sieve, embedded at source resolution rather than scaled down."""
    with Image.open(LOGO) as im:
        im = im.convert("RGBA")
        if im.size != (LOGO_PX, LOGO_PX):
            im = im.resize((LOGO_PX, LOGO_PX), Image.LANCZOS)
        return _webp(im)


def mark_b64(width: int = 320) -> str:
    """The header mark, cropped to its own aspect.

    Squaring it first left the sieve small inside a field of empty pixels, so
    the header looked like a blurry smudge no matter what resolution it was.
    """
    with Image.open(MARK) as im:
        im = im.convert("RGBA")
        height = round(width * im.height / im.width)
        return _webp(im.resize((width, height), Image.LANCZOS))


def build() -> str:
    logo = logo_b64()
    mark = mark_b64()
    stages_json = ",\n".join(
        f'      {{"id":"{sid}","title":"{title}","blurb":"{blurb}"}}'
        for _, (sid, title, blurb) in enumerate(STAGES)
    )
    return (
        TEMPLATE.replace("__LOGO__", logo)
        .replace("__MIME__", LOGO_MIME)
        .replace("__MARK__", mark)
        .replace("__STAGES__", stages_json)
    )


TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Diakrisis — an agent-to-agent firewall</title>
<style>
  /* --------------------------------------------------------------------
     One palette, three tones of paper and four of meaning. Nothing else
     gets colour, so the only saturated pixels on screen are the ones that
     carry information.
     -------------------------------------------------------------------- */
  :root {
    --paper:   #FDF8F3;
    --paper-2: #F6EEE5;
    --rule:    #E6DCD0;
    --ink:     #26221E;
    --ink-2:   #5B534B;
    --faint:   #948A7E;
    --terra:   #C96442;
    --terra-d: #A94E33;
    --moss:    #4A7C59;
    --amber:   #B07D1F;
    --slate:   #6B7278;
    --rose:    #A8514C;
  }

  * { box-sizing: border-box; }
  html, body { margin: 0; background: var(--paper); }
  body {
    color: var(--ink);
    font: 15px/1.55 ui-sans-serif, -apple-system, "Segoe UI", Inter, system-ui, sans-serif;
    -webkit-font-smoothing: antialiased;
  }
  .serif { font-family: ui-serif, Georgia, "Iowan Old Style", "Times New Roman", serif; }

  .wrap { max-width: 940px; margin: 0 auto; padding: 56px 28px 96px; }

  /* ---------------------------------------------------------------- head */
  header { display: flex; align-items: center; gap: 14px; margin-bottom: 42px; }
  header img { width: 60px; height: auto; display: block;
               filter: drop-shadow(0 3px 7px rgba(120,70,40,.18)); }
  header .name { font-size: 19px; font-weight: 600; letter-spacing: -0.2px; }
  header .sub { font-size: 12px; color: var(--faint); letter-spacing: 0.1px; margin-top: 1px; }

  h1 {
    font-family: ui-serif, Georgia, serif;
    font-size: clamp(30px, 5.2vw, 46px);
    line-height: 1.1; font-weight: 500; letter-spacing: -0.6px;
    margin: 0 0 16px; max-width: 22ch;
  }
  h1 em { font-style: normal; color: var(--terra); }
  .lede { font-size: 16px; color: var(--ink-2); max-width: 58ch; margin: 0 0 8px; }
  .rule { height: 1px; background: var(--rule); margin: 40px 0; }

  /* --------------------------------------------------------------- chute */
  .chute {
    position: relative;
    height: 480px;
    margin: 0 -28px;
    overflow: hidden;
    -webkit-mask-image: linear-gradient(180deg, transparent, #000 7%, #000 93%, transparent);
            mask-image: linear-gradient(180deg, transparent, #000 7%, #000 93%, transparent);
  }
  .pkt {
    position: absolute;
    left: 0; top: 0;
    z-index: 1;
    will-change: transform, opacity;
    font: 11px/1 ui-monospace, "SF Mono", Menlo, monospace;
    padding: 7px 10px;
    border-radius: 7px;
    white-space: nowrap;
    border: 1px solid var(--rule);
    background: #fff;
    color: #3A342E;
    box-shadow: 0 1px 3px rgba(38,34,30,.07);
  }
  .pkt .tag { color: var(--terra-d); margin-right: 6px; opacity: .75; }
  .pkt.good { border-color: #CBDDD1; color: #2E5741; }
  .pkt.good .tag { color: #2E5741; }

  /* The sieve sits in the middle of the chute, and its size is the unit the
     whole animation is measured in: the opening's centre is the drum's centre,
     and the wire is 0.206 of that size below it. One number, so the geometry
     cannot drift out of step with the picture. */
  .sieve {
    --size: 210px;                    /* drawn size; the image is 512px */
    --mesh-below: calc(var(--size) * 0.206);
    position: absolute; left: 50%; top: 50%;
    width: var(--size); height: var(--size);
    margin: calc(var(--size) / -2) 0 0 calc(var(--size) / -2);
    z-index: 2;
    filter: drop-shadow(0 20px 34px rgba(120,70,40,.22));
  }
  .sieve img { width: 100%; height: 100%; display: block; }
  .halo {
    --size: 260px;
    position: absolute; left: 50%; top: 50%;
    width: var(--size); height: var(--size);
    margin: calc(var(--size) / -2) 0 0 calc(var(--size) / -2);
    border-radius: 50%;
    background: radial-gradient(circle, rgba(201,100,66,.20), rgba(201,100,66,0) 68%);
    animation: breathe 4.5s ease-in-out infinite;
  }
  @keyframes breathe { 0%,100% { transform: scale(.9); opacity:.55 } 50% { transform: scale(1.06); opacity:.9 } }

  .aperture {
    position: absolute; left: 8%; right: 8%; top: 50%;
    height: 1px; background: linear-gradient(90deg,
      transparent, rgba(201,100,66,.22) 18%, rgba(201,100,66,.22) 82%, transparent);
  }

  .gate-label {
    position: absolute; left: 50%; top: 14px;
    transform: translateX(-50%);
    z-index: 3;
    font: 10px/1 ui-monospace, Menlo, monospace;
    letter-spacing: .14em; text-transform: uppercase;
    color: var(--terra-d); opacity: .7; white-space: nowrap;
  }

  /* ---------------------------------------------------------------- gate */
  .stage-head { display: flex; align-items: baseline; gap: 12px; margin-bottom: 18px; }
  .stage-head .n { font: 11px/1 ui-monospace, Menlo, monospace; color: var(--terra); }
  .stage-head .t { font-size: 15px; font-weight: 600; }
  .stage-head { flex-wrap: wrap; row-gap: 2px; }
  .stage-head .b { font-size: 12.5px; color: var(--faint); flex-basis: 100%; padding-left: 38px; }

  .gates { display: grid; gap: 7px; }
  .gate {
    display: grid; grid-template-columns: 26px 1fr auto;
    align-items: center; gap: 12px;
    padding: 11px 14px;
    border: 1px solid var(--rule);
    border-radius: 9px;
    background: var(--paper-2);
    transition: background .35s, border-color .35s, transform .35s;
  }
  .gate .idx { font: 11px/1 ui-monospace, Menlo, monospace; color: var(--faint); }
  .gate .nm { display: block; font-size: 13.5px; }
  .gate .bl { display: block; font-size: 12px; color: var(--faint); margin-top: 2px; }
  .gate .bar { width: 54px; height: 3px; border-radius: 2px; background: var(--rule); overflow: hidden; }
  .gate .bar i { display: block; height: 100%; width: 0; background: var(--slate); transition: width .5s ease; }

  .gate.on { background: #fff; border-color: var(--terra); transform: translateX(3px); }
  .gate.on .bar i { width: 100%; }

  .gate.stop { background: #fff; border-color: var(--rose); }
  .gate.stop .bar i { width: 100%; background: var(--rose); }

  /* --------------------------------------------------------------- stats */
  .stats { display: grid; grid-template-columns: repeat(4, 1fr); gap: 14px; }
  .stat { padding: 18px 16px; border: 1px solid var(--rule); border-radius: 10px; background: #fff; }
  .stat .v { font-family: ui-serif, Georgia, serif; font-size: 30px; line-height: 1; letter-spacing: -1px; }
  .stat .k { font-size: 11.5px; color: var(--faint); margin-top: 8px; letter-spacing: .04em; text-transform: uppercase; }
  .stat.moss .v { color: var(--moss); }
  .stat.rose .v { color: var(--rose); }
  .stat.amber .v { color: var(--amber); }
  .stat.slate .v { color: var(--slate); }

  /* -------------------------------------------------------------- verdict */
  .verdict-row { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 18px; }
  .chip {
    display: inline-flex; align-items: center; gap: 8px;
    padding: 7px 12px; border-radius: 999px;
    border: 1px solid var(--rule); background: #fff;
    font: 12px/1 ui-monospace, Menlo, monospace; color: var(--ink-2);
  }
  .dot { width: 7px; height: 7px; border-radius: 50%; }
  .dot.d { background: var(--moss) }
  .dot.q { background: var(--amber) }
  .dot.h { background: var(--slate) }
  .dot.r { background: var(--rose) }

  footer { margin-top: 56px; padding-top: 22px; border-top: 1px solid var(--rule);
           display: flex; justify-content: space-between; gap: 16px; flex-wrap: wrap;
           font-size: 12px; color: var(--faint); }

  @media (max-width: 640px) {
    .stats { grid-template-columns: repeat(2, 1fr); }
    .chute { height: 400px; }
    .pkt { font-size: 10px; padding: 5px 8px; }
    .sieve { --size: 156px; }
    .halo { --size: 200px; }
  }

  @media (prefers-reduced-motion: reduce) {
    .halo { animation: none; }
    .pkt { display: none; }
  }
</style>
</head>
<body>
<div class="wrap">

  <header>
    <img src="data:__MIME__;base64,__MARK__" alt="">
    <div>
      <div class="name serif">Diakrisis</div>
      <div class="sub">an agent-to-agent firewall</div>
    </div>
  </header>

  <h1>Every agent wants to <em>send something</em>.</h1>
  <p class="lede">
    Multiply that by a team and the shared channel becomes a machine-to-machine
    conversation with a human accidentally copied on it. Diakrisis is the only
    door out: nine deterministic gates between an agent's intent and your
    attention. No model inside — rules, so the behaviour is auditable.
  </p>

  <div class="rule"></div>

  <!-- the chute: traffic descends into the mesh, and only facts come out -->
  <div class="chute" id="chute" aria-hidden="true">
    <div class="halo"></div>
    <div class="aperture"></div>
    <div class="sieve"><img src="data:__MIME__;base64,__LOGO__" alt=""></div>
    <div class="gate-label" id="gateLabel">schema</div>
  </div>

  <div class="rule"></div>

  <div class="stage-head">
    <span class="n">gate <span id="gateN">01</span></span>
    <span class="t" id="gateT">Strict envelope</span>
    <span class="b" id="gateB"></span>
  </div>

  <div class="gates" id="gates"></div>

  <div class="rule"></div>

  <div class="stats">
    <div class="stat moss"><div class="v" data-n="__DELIVERED__">0</div><div class="k">delivered</div></div>
    <div class="stat amber"><div class="v" data-n="__QUEUED__">0</div><div class="k">queued to digest</div></div>
    <div class="stat slate"><div class="v" data-n="__HELD__">0</div><div class="k">held, low value</div></div>
    <div class="stat rose"><div class="v" data-n="__REJECTED__">0</div><div class="k">rejected at the door</div></div>
  </div>

  <div class="verdict-row">
    <span class="chip"><span class="dot r"></span>__CHARS_SUPPRESSED__ chars suppressed</span>
    <span class="chip"><span class="dot d"></span>__CHARS_ADMITTED__ chars admitted</span>
    <span class="chip"><span class="dot q"></span>__ARTIFACTS__ drafts quarantined</span>
    <span class="chip"><span class="dot h"></span>__CONFLICTS__ conflict arbitrated</span>
  </div>

  <footer>
    <span>One process, one team, one shared channel.</span>
    <span>Anthropic MCP · Apache-2.0</span>
  </footer>
</div>

<script>
(() => {
  "use strict";

  const STAGES = [
      {"id":"schema","title":"Strict envelope","blurb":"goal · summary · action · urgency. Unknown fields rejected."},
      {"id":"fluff","title":"Fluff wall","blurb":"No ask, no fact, no deadline → refused with a rewrite."},
      {"id":"char_cap","title":"Character cap","blurb":"Condensed to 240 chars, or it does not leave."},
      {"id":"permission","title":"Permission tier","blurb":"A contractor cannot approve. An external agent cannot deploy."},
      {"id":"version_clutter","title":"Version sprawl","blurb":"plan-v2, final-v4 → a diff against the primary doc."},
      {"id":"conflict","title":"Conflict arbiter","blurb":"Two agents moving the same meeting: first write wins."},
      {"id":"dedup","title":"Deduplication","blurb":"Same outage from three angles → one line, +2 dup."},
      {"id":"importance","title":"Importance floor","blurb":"Low-value pings are held, not delivered."},
      {"id":"quiet_hours","title":"Quiet hours","blurb":"22:00–09:00 in the recipient's timezone → morning digest."}
  ];

  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  // ---------------------------------------------------------- vertical map
  // The chute is a single line of travel: y = 0 at the top of the entry
  // corridor, y = 0.5 at the mesh, y = 1 at the exit. Packets are placed by
  // this fraction, so the whole animation is one number per packet.
  const SIEVE_Y = 0.5;

  // What goes in, and what it becomes. Sentence fragments, because they are
  // what agents actually send.
  // Both lists are deliberately longer than the number of chips that can be on
  // screen at once. With four outgoing phrases and six slots, the deck has to
  // reshuffle mid-flight and the same chip appears twice -- which reads as a
  // rendering bug even though it is faithful to the queue.
  const BAD = [
    ["pm", "circle back"],
    ["support", "quick thought…"],
    ["pm", "just bumping"],
    ["eng", "FYI (no ask)"],
    ["lead", "maybe next week?"],
    ["pm", "sorry to ping"],
    ["support", "same outage x3"],
    ["pm", "throwing this over"],
    ["eng", "wanted to flag…"],
    ["lead", "circling again"],
    ["pm", "quick sync?"],
    ["support", "any update?"],
  ];

  const GOOD = [
    ["dana", "approve: pricing"],
    ["ilya", "+2 dup merged"],
    ["dana", "blocked: deploy"],
    ["mira", "queued 09:00"],
    ["ilya", "diff plan.md"],
    ["dana", "held: importance 28"],
    ["mira", "delivered: outage"],
    ["ilya", "conflict: calendar"],
    ["dana", "rewritten to 74 chars"],
  ];

  const chute = document.getElementById("chute");
  const sieve = document.querySelector(".sieve");
  const N = reduce ? 0 : 16;

  // Alternating sides, so two chips at nearly the same height are never at
  // nearly the same x. This is what stops the stream reading as a pile.
  const LANES = [-1, 0.7, -0.55, 1, -0.8, 0.35, -0.2, 0.85, -0.95, 0.5, -0.7, 0.95, -0.35, 0.6];

  // Each chip does one journey: in through the top opening, out through the
  // mesh. It does not loop continuously past the sieve -- it is absorbed at the
  // opening and re-emitted below the wire, which is the point being made.
  const packets = [];

  function meshPoint() {
    // The near edge of the wire, measured from the container, in px.
    const c = chute.getBoundingClientRect();
    const r = sieve.getBoundingClientRect();
    const size = r.height;
    return {
      x: r.left - c.left + size / 2,
      y: r.top - c.top + size / 2 + size * 0.206,
      size,
    };
  }

  // ------------------------------------------------------------ the journey
  // Two linear segments rather than one easing curve, because the two halves
  // mean different things:
  //
  //   IN   0 .. 0.55   starts wide and high, converges on the opening's centre,
  //                    and fades to nothing exactly at the wire. It never
  //                    passes behind the drum, so it cannot clip.
  //   OUT  0.60 .. 1   begins at the wire with no opacity at all, grows from
  //                    0.92 to 1 while it fades in, and drops away below the
  //                    rim so it never crosses the dark band.
  const IN_END = 0.56;
  // The outbound band is shorter than the inbound one on purpose: the space
  // under the wire is only about 197px, which holds five chips comfortably and
  // seven not at all. Measured at seven, the last chip was permanently sawn in
  // half by the bottom edge.
  const OUT_START = 0.62;
  const SPREAD_TOP = 0.44;   // fraction of the chute width, at the very top
  const SPREAD_OUT = 0.10;   // the outgoing column is narrow: only the fact

  function journey(p, w, h) {
    const m = meshPoint();

    if (p.t <= IN_END) {
      // ---- inbound: converge into the top opening ----------------------
      const k = p.t / IN_END;                       // 0 at entry, 1 at the wire
      const ease = Math.pow(k, 1.55);               // hang wide, then commit

      // Start off-centre by the lane, arrive dead centre. The lane itself
      // widens slightly on the way down and then snaps inward, which reads as
      // a funnel rather than as a straight diagonal.
      const x0 = w / 2 + p.lane * w * SPREAD_TOP;
      const bow = Math.sin(k * Math.PI) * p.lane * w * 0.035;
      const x = x0 + (m.x - x0) * ease + bow;

      // Along the same line, from above the frame to the mouth. It stops at
      // the top of the opening rather than plunging to the wire: a chip that is
      // still 20% opaque while visually inside the drum reads as clipping, not
      // as entering. It is absorbed AT the mouth.
      const yStart = -0.10 * h;
      // Where the journey ends. The mouth is the top edge of the opening
      // (d = -0.42); the wire is at d = -0.16. A chip that stops at the mouth
      // never fades at all, because its depth never leaves zero -- which is
      // what happened when this was set to -0.42. It is absorbed partway into
      // the mesh, at the point where it would otherwise start to overlap the
      // far rim.
      const MOUTH_D = -0.42;
      const ABSORB_D = -0.26;
      const yEnd = m.y + m.size * ABSORB_D;
      const y = yStart + (yEnd - yStart) * ease;
      const d = (y - m.y) / m.size;                 // signed distance from centre

      // Opacity is keyed to depth inside the opening, not to the journey:
      // solid until the mouth, then out over the throat. Keying it to k faded
      // along the wrong axis and left a chip 58% opaque exactly where it
      // needed to be gone.
      const depth = Math.min(1, Math.max(0,
        (MOUTH_D - d) / (MOUTH_D - ABSORB_D)));
      const opacity = 1 - Math.pow(depth, 1.35);
      const scale = 1 - 0.16 * k;

      return { x, y, opacity, scale, phase: p.phase, good: false };
    }

    if (p.t < OUT_START) {
      // ---- absorbed: nothing on screen between the two segments --------
      return null;
    }

    // ---- outbound: emerge from the wire, not from behind the drum ------
    const k = (p.t - OUT_START) / (1 - OUT_START);
    const ease = Math.pow(k, 0.85);                 // drift, decelerating

    const drift = p.lane * m.size * SPREAD_OUT;
    const x = m.x + drift * (0.35 + 0.65 * ease);

    // Starts a clear half-chip below the wire and only ever moves down, so it
    // cannot overlap the dark rim above it even at the instant it appears.
    // Starting exactly on the wire put a chip's top edge 3px from it, which
    // reads as touching rather than emerging.
    const startGap = 26;
    const y = m.y + startGap + (h - m.y) * ease;

    // Arrives from nothing (opacity 0 at the wire, full by a third of the way)
    // and leaves into nothing: a chip that reaches the bottom edge still fully
    // opaque is cut in half by the frame, which reads as a layout fault rather
    // than as traffic leaving. The last 46px is a fade, not a clip.
    const leave = Math.min(1, (h - y) / 46);
    const opacity = Math.min(1, k / 0.30) * Math.max(0, leave);
    // and grows into itself
    const scale = 0.92 + 0.08 * Math.min(1, k / 0.45);

    return { x, y, opacity, scale, phase: p.phase, good: true };
  }

  for (let i = 0; i < N; i++) {
    const el = document.createElement("div");
    el.className = "pkt";
    chute.appendChild(el);
    packets.push({
      el,
      // stagger the start so the stream is continuous from the first frame
      t: (i / N) * 1.05 - 0.02,
      // One speed for every chip. Varied speeds let two chips drift into each
      // other over a couple of minutes and then sit exactly on top of each
      // other -- measured at 97% overlap. With a single speed the train keeps
      // its spacing forever, and the rhythm comes from the lane instead.
      speed: 0.0024,
      lane: LANES[i % LANES.length],
      phase: (i * 2.399) % (Math.PI * 2),
    });
  }

  function style(p, good) {
    // free the phrase this chip was carrying, so it can be reused after the
    // chip has gone rather than while it is still visible
    if (p.text) (p.good ? nextGood : nextBad).release(p.text);

    const [who, text] = (good ? nextGood : nextBad).take();
    p.text = text;
    p.good = good;
    p.el.innerHTML = good
      ? `<span class="tag">→ ${who}</span>${text}`
      : `<span class="tag">${who}</span>${text}`;
    p.el.classList.toggle("good", good);
  }

  // Draw from a shuffled queue rather than at random, and never hand out a
  // phrase that is already on screen. A shuffled deck alone still repeats when
  // it reshuffles mid-flight, and two identical chips side by side reads as a
  // copy-paste bug rather than as a busy queue.
  function deck(list) {
    let pool = [];
    const live = new Set();
    return {
      take() {
        for (let attempt = 0; attempt < 40; attempt++) {
          if (!pool.length) {
            pool = list.filter((item) => !live.has(item[1]));
            for (let i = pool.length - 1; i > 0; i--) {
              const j = Math.floor(Math.random() * (i + 1));
              [pool[i], pool[j]] = [pool[j], pool[i]];
            }
          }
          const pick = pool.pop();
          if (pick && !live.has(pick[1])) { live.add(pick[1]); return pick; }
        }
        return list[Math.floor(Math.random() * list.length)];
      },
      release(text) { live.delete(text); },
    };
  }
  const nextBad = deck(BAD);
  const nextGood = deck(GOOD);

  packets.forEach(p => style(p, false));

  let last = performance.now();
  function frame(now) {
    const dt = Math.min(48, now - last);
    last = now;
    const w = chute.clientWidth;
    const h = chute.clientHeight;

    for (const p of packets) {
      const before = p.t;
      p.t += p.speed * dt;

      // arriving at the wire: swap the label once, at the moment of crossing
      if (before <= IN_END && p.t > IN_END) style(p, true);

      if (p.t > 1.04) {
        p.t = -0.03;
        style(p, false);
        p.lane = LANES[(LANES.indexOf(p.lane) + 3) % LANES.length];
      }

      const st = journey(p, w, h);
      if (!st) { p.el.style.opacity = 0; continue; }

      const half = p.el.getBoundingClientRect().width / 2 + 12;
      const x = Math.min(Math.max(st.x, half), w - half);

      p.el.style.opacity = st.opacity.toFixed(3);
      p.el.style.transform =
        `translate(${x}px, ${st.y}px) translate(-50%, -50%) scale(${st.scale.toFixed(3)})`;
    }
    requestAnimationFrame(frame);
  }
  if (!reduce) requestAnimationFrame(frame);
  else packets.forEach(p => (p.el.style.display = "none"));

  // ------------------------------------------------------------- gate list
  const gatesEl = document.getElementById("gates");
  const gateLabel = document.getElementById("gateLabel");
  const gateN = document.getElementById("gateN");
  const gateT = document.getElementById("gateT");
  const gateB = document.getElementById("gateB");
  let active = 0;

  STAGES.forEach((s, i) => {
    const d = document.createElement("div");
    d.className = "gate";
    d.innerHTML =
      `<span class="idx">${String(i + 1).padStart(2, "0")}</span>` +
      `<span><span class="nm">${s.title}</span><span class="bl">${s.blurb}</span></span>` +
      `<span class="bar"><i></i></span>`;
    gatesEl.appendChild(d);
    s.el = d;
  });

  // The gate list doubles as a spotlight: one gate at a time, because nine
  // highlights at once highlight nothing.
  function tick() {
    STAGES.forEach((s, i) => { s.el.className = "gate" + (i === active ? " on" : ""); });
    const s = STAGES[active];
    gateLabel.textContent = s.id;
    gateN.textContent = String(active + 1).padStart(2, "0");
    gateT.textContent = s.title;
    gateB.textContent = s.blurb;
    active = (active + 1) % STAGES.length;
  }
  tick();
  setInterval(tick, 1750);

  // ------------------------------------------------------------ stat count
  function count(el) {
    const target = +el.dataset.n;
    const t0 = performance.now();
    const dur = 900;
    function step(now) {
      const k = Math.min(1, (now - t0) / dur);
      const eased = 1 - Math.pow(1 - k, 3);
      el.textContent = Math.round(target * eased);
      if (k < 1) requestAnimationFrame(step);
    }
    if (reduce) { el.textContent = target; return; }
    requestAnimationFrame(step);
  }

  // Count only when visible: a stat that finished before you scrolled to it
  // is a stat you never saw.
  const io = new IntersectionObserver((entries) => {
    for (const e of entries) {
      if (e.isIntersecting) { count(e.target); io.unobserve(e.target); }
    }
  }, { threshold: 0.6 });
  document.querySelectorAll(".stat .v").forEach(el => io.observe(el));

  // Fallback: a stat that never fires its observer would sit at 0 forever, and
  // "0 rejected" is the opposite of the claim this page makes. If anything is
  // still zero after four seconds, fill it in.
  setTimeout(() => {
    document.querySelectorAll(".stat .v").forEach(el => {
      if (el.textContent === "0" && el.dataset.n !== "0") {
        el.textContent = el.dataset.n;
        io.unobserve(el);
      }
    });
  }, 4000);
})();
</script>
</body>
</html>
"""


def main() -> None:
    html = build()
    html = (
        html.replace("__DELIVERED__", str(NUMBERS["delivered"]))
        .replace("__QUEUED__", str(NUMBERS["queued"]))
        .replace("__HELD__", str(NUMBERS["held"]))
        .replace("__REJECTED__", str(NUMBERS["rejected"]))
        .replace("__CHARS_SUPPRESSED__", f"{NUMBERS['chars_suppressed']:,}")
        .replace("__CHARS_ADMITTED__", f"{NUMBERS['chars_admitted']:,}")
        .replace("__ARTIFACTS__", str(NUMBERS["artifacts"]))
        .replace("__CONFLICTS__", str(NUMBERS["conflicts"]))
    )
    OUT.write_text(html, encoding="utf-8")
    print(f"wrote {OUT}  {len(html)/1024:.0f} KB")


if __name__ == "__main__":
    main()
