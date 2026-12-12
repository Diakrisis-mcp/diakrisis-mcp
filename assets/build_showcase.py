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

  /* the sieve sits in the middle of the chute */
  .sieve {
    position: absolute; left: 50%; top: 50%;
    width: 210px; height: 210px; margin: -105px 0 0 -105px;
    z-index: 2;                       /* traffic passes behind the mesh */
    filter: drop-shadow(0 20px 34px rgba(120,70,40,.22));
  }
  .sieve img { width: 100%; height: 100%; display: block; }
  .halo {
    position: absolute; left: 50%; top: 50%;
    width: 260px; height: 260px; margin: -130px 0 0 -130px;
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
    .sieve { width: 150px; height: 150px; margin: -75px 0 0 -75px; }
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
__STAGES__
  ];

  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  // ---------------------------------------------------------- vertical map
  // The chute is a single line of travel: y = 0 at the top of the entry
  // corridor, y = 0.5 at the mesh, y = 1 at the exit. Packets are placed by
  // this fraction, so the whole animation is one number per packet.
  const SIEVE_Y = 0.5;

  // What goes in, and what it becomes. Sentence fragments, because they are
  // what agents actually send.
  const BAD = [
    ["pm", "circle back"],
    ["support", "quick thought…"],
    ["pm", "just bumping"],
    ["eng", "FYI (no ask)"],
    ["lead", "maybe next week?"],
    ["pm", "sorry to ping"],
    ["support", "same outage x3"],
    ["pm", "throwing this over"],
  ];

  const GOOD = [
    ["dana", "approve: pricing"],
    ["ilya", "+2 dup merged"],
    ["dana", "blocked: deploy"],
    ["mira", "queued 09:00"],
  ];

  const chute = document.getElementById("chute");
  const N = reduce ? 0 : 14;

  // A stable ladder of lanes. Random horizontal offsets made packets land on
  // top of each other, which is legible as "noise" for half a second and as a
  // broken layout after that.
  // Alternating sides, so two chips at nearly the same height are never at
  // nearly the same x. This is what stops the stream reading as a pile.
  const LANES = [-1, 0.7, -0.55, 1, -0.8, 0.35, -0.2, 0.85, -0.95, 0.5, -0.7, 0.95, -0.35, 0.6];
  const YJIT = [0, 0.42, 0.17, 0.63, 0.31, 0.55, 0.08, 0.48, 0.26, 0.58, 0.13, 0.38, 0.5, 0.22];

  const packets = [];
  const stack = () => (window.innerWidth < 640 ? 0.72 : 0.62);

  for (let i = 0; i < N; i++) {
    const el = document.createElement("div");
    el.className = "pkt";
    chute.appendChild(el);
    packets.push({
      el,
      t: i / N,                              // progress 0..1
      speed: 0.00135 + (i % 4) * 0.00016,    // varied but never overlapping
      lane: LANES[i % LANES.length],         // deterministic, spread out
      yjit: YJIT[i % YJIT.length],           // offset along the chute
      phase: (i * 2.399) % (Math.PI * 2),
    });
  }

  function place(p, w, h) {
    const inner = chute.clientHeight;
    const midX = w / 2;
    // The per-packet offset is what keeps chips off shared rows; a periodic
    // sine jitter put identical phases on identical lines.
    const y = ((p.t + p.yjit * 0.06) % 1.12) * inner;

    // Before the mesh the traffic is wide and messy; after it, a narrow,
    // orderly column. This is the entire visual thesis of the piece.
    // Before the mesh the traffic starts wide and funnels toward the centre, so
    // the eye follows it into the sieve. After the mesh it is a tight column,
    // because only the fact survives.
    const spread = p.t < SIEVE_Y
      ? 0.04 + 0.50 * Math.pow(1 - p.t / SIEVE_Y, 1.25)
      : 0.018;
    const jitter = reduce ? 0 : Math.sin(p.phase + p.t * 9) * 8 * (p.t < SIEVE_Y ? 1 : 0.2);
    let x = midX + p.lane * w * spread + jitter;

    // Keep every chip fully inside the frame. Text that slides off the edge
    // looks like a rendering fault, not like overflow.
    const half = p.el.getBoundingClientRect().width / 2 + 12;
    x = Math.min(Math.max(x, half), w - half);

    let scale = 1, opacity = 1;
    if (p.t < SIEVE_Y) {
      // approaching: fade in from the top, and thin out as it nears the mesh
      opacity = Math.min(1, p.t / 0.10) * (0.62 + 0.38 * (1 - p.t / SIEVE_Y));
    } else {
      // leaving: dim and shrink, because only the fact survives
      const k = (p.t - SIEVE_Y) / (1 - SIEVE_Y);
      opacity = 1 - k * 0.75;
      scale = 1 - k * 0.12;
    }

    p.el.style.transform = `translate(${x}px, ${y}px) translate(-50%, -50%) scale(${scale}) rotate(${p.t < SIEVE_Y ? p.lane * 1.2 : 0}deg)`;
    p.el.style.opacity = opacity.toFixed(3);
    p.el.classList.toggle("good", p.t > SIEVE_Y);
  }

  // A packet is coarse until it crosses the mesh. Past it, the *same* transit
  // resumes as the fact that survived -- not more junk. Showing junk on the far
  // side was the one thing this animation must not do.
  // Draw from a shuffled queue rather than at random, so the same chip does not
  // appear twice in a row. Repetition is the tell that an animation is fake.
  function deck(list) {
    let pool = [];
    return () => {
      if (!pool.length) {
        pool = list.slice();
        for (let i = pool.length - 1; i > 0; i--) {
          const j = Math.floor(Math.random() * (i + 1));
          [pool[i], pool[j]] = [pool[j], pool[i]];
        }
      }
      return pool.pop();
    };
  }
  const nextBad = deck(BAD);
  const nextGood = deck(GOOD);

  function style(p, fresh) {
    const [who, text] = fresh ? nextBad() : nextGood();
    p.el.innerHTML = fresh
      ? `<span class="tag">${who}</span>${text}`
      : `<span class="tag">→ ${who}</span>${text}`;
    p.el.classList.toggle("good", !fresh);
    p.rewritten = !fresh;
  }

  packets.forEach(p => style(p, true));

  let last = performance.now();
  function frame(now) {
    const dt = Math.min(48, now - last);
    last = now;
    const w = chute.clientWidth;
    for (const p of packets) {
      p.t += p.speed * dt;

      // the crossing: coarse text becomes a fact, once per transit.
      // style() first: the horizontal clamp in place() needs the new width.
      if (p.t >= SIEVE_Y && !p.past) { p.past = true; style(p, false); }

      if (p.t > 1.06) {
        p.t = -0.04;
        p.past = false;
        style(p, true);
        // rotate the lane rather than reshuffling: same spacing, new position
        p.lane = LANES[(LANES.indexOf(p.lane) + 3) % LANES.length];
      }
      place(p, w);
    }
    requestAnimationFrame(frame);
  }
  if (!reduce) requestAnimationFrame(frame);
  else packets.forEach(p => p.el.style.display = "none");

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
