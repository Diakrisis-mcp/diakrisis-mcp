#!/usr/bin/env python3
"""Generate the Diakrisis sieve mark as exact SVG geometry.

Hand-writing coordinates for a projected mesh is how you get a logo that looks
subtly wrong forever, so the geometry is computed.

Two things this gets right, because the obvious versions get them wrong:

1. **The weave is square, not radial.** Wheel-style concentric rings crossed by
   radial spokes converge on a single centre point, which reads as a spider
   web. A real sieve is a square weave; a sheared square has no implied centre.

2. **The mesh sits inside the drum, not on top of it.** Looking down into a
   cylinder at an angle compresses the far half of the floor and shifts the
   whole plane down by an amount proportional to depth. FLOOR_DROP and
   FLOOR_FLAT are that projection, which is why the weave reads as recessed
   behind the rim rather than painted across the opening.

Three size tiers, each a genuinely different drawing rather than one drawing
scaled: a 9x9 weave at 16px is under 2px of wire per thread and fuses into a
flat disc.

Run:  python assets/make_logo.py
"""

from __future__ import annotations

import math
import pathlib

SOURCE = pathlib.Path(__file__).parent
# The dashboard serves exactly one directory (static/), so the shipped copies
# live there too. A build script that writes a file the app cannot serve is a
# build script that lies.
STATIC = SOURCE.parent / "static"

# Palette: these three tones are the mark. Nothing else carries meaning.
RIM_TOP = "#C96442"      # lit top surface of the rim
WALL = "#A94E33"         # drum wall, in shadow
FLOOR = "#B8573A"        # interior wall, between the two
MESH = "#FDF6F1"         # paper showing through the mesh
INK = "#1F1E1C"          # monochrome variant

S = 512
CX, CY = 256, 236        # centre of the opening
RX = 170                 # outer radius, x
FLAT = 0.655             # foreshortening of the opening
RY = RX * FLAT
RIM_T = 26               # rim thickness measured along x
IN_RX = RX - RIM_T
IN_RY = RY - RIM_T * FLAT
WALL_H = 78              # visible height of the drum below the rim

# The floor is a smaller circle, sunk below the rim. Two numbers define it:
# how far down it sits, and how much the projection squashes it.
FLOOR_DROP = 44
FLOOR_FLAT = 0.48
MESH_INSET = 12
M_RX = IN_RX - MESH_INSET

# Divisions per axis. A square weave needs fewer than a radial one to read
# correctly, and too many turn the floor into a grey field.
TIERS = {
    "logo.svg": 9,
    "logo-compact.svg": 7,
    "logo-icon.svg": 5,
}
SHIPPED = {"logo.svg", "logo-compact.svg", "logo-icon.svg"}

# Per-tier stroke weights, tuned by rendering each at the size it ships for.
STROKE = {"logo.svg": (2.3, 0.55), "logo-compact.svg": (3.4, 0.75), "logo-icon.svg": (6.0, 0.95)}


def _front_arc(rx: float, ry: float, cy: float) -> str:
    """Left-to-right arc across the front (lower) half of an ellipse."""
    return f"M{CX - rx:.1f} {cy:.1f}A{rx:.1f} {ry:.1f} 0 0 0 {CX + rx:.1f} {cy:.1f}"


def project(u: float, v: float) -> tuple[float, float]:
    """Map a point on the flat floor plane to its place in the drum."""
    return (CX + u, CY + FLOOR_DROP + v * FLOOR_FLAT)


def mesh_weave(divisions: int) -> str:
    """A uniform square weave, projected onto the sunken floor.

    Horizontal threads are chords of the floor circle at constant v; vertical
    threads are the floor circle's span at constant u. Both are straight lines
    under this projection, so each is one path segment.
    """
    parts: list[str] = []
    for i in range(1, divisions):
        v = -M_RX + 2 * M_RX * i / divisions
        half = math.sqrt(max(0.0, M_RX**2 - v**2))
        x0, y = project(-half, v)
        x1, _ = project(half, v)
        parts.append(f"M{x0:.1f} {y:.1f}H{x1:.1f}")
    for j in range(1, divisions):
        u = -M_RX + 2 * M_RX * j / divisions
        span = math.sqrt(max(0.0, M_RX**2 - u**2))
        x, y0 = project(u, -span)
        _, y1 = project(u, span)
        parts.append(f"M{x:.1f} {y0:.1f}V{y1:.1f}")
    return " ".join(parts)


def build(monochrome: bool = False, divisions: int = 9, tier: str = "logo.svg") -> str:
    rim = INK if monochrome else RIM_TOP
    wall = INK if monochrome else WALL
    floor = MESH if monochrome else FLOOR
    mesh = "#FFFFFF" if monochrome else MESH
    stroke, alpha = STROKE.get(tier, (2.3, 0.55))

    weave = mesh_weave(divisions)
    drum = (
        f"{_front_arc(RX, RY, CY)}"
        f"L{CX + RX:.1f} {CY + WALL_H}"
        f"A{RX:.1f} {RY:.1f} 0 0 1 {CX - RX:.1f} {CY + WALL_H}Z"
    )

    dy = CY + FLOOR_DROP
    frx, fry = M_RX, M_RX * FLOOR_FLAT

    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {S} {S}"
     width="{S}" height="{S}" role="img" aria-labelledby="title desc">
  <title id="title">Diakrisis</title>
  <desc id="desc">A round sieve seen from above: a rim, a drum wall, and a recessed wire mesh floor.</desc>

  <defs>
    <ellipse id="rimIn" cx="{CX}" cy="{CY}" rx="{IN_RX:.1f}" ry="{IN_RY:.1f}"/>
    <ellipse id="floor" cx="{CX}" cy="{dy:.1f}" rx="{frx:.1f}" ry="{fry:.1f}"/>
    <clipPath id="floorClip"><use href="#floor"/></clipPath>
    <clipPath id="rimInClip"><use href="#rimIn"/></clipPath>
    <linearGradient id="wallShade" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#7E3722" stop-opacity="0.62"/>
      <stop offset="1" stop-color="#7E3722" stop-opacity="0.10"/>
    </linearGradient>
  </defs>

  <!-- drum wall: makes it a vessel rather than a ring -->
  <path d="{drum}" fill="{wall}"/>

  <!-- top surface of the rim -->
  <ellipse cx="{CX}" cy="{CY}" rx="{RX:.1f}" ry="{RY:.1f}" fill="{rim}"/>

  <!-- the inside of the drum, seen through the opening. The far wall is in
       shadow, which is what sells the depth. -->
  <use href="#rimIn" fill="{floor}"/>
  <g clip-path="url(#rimInClip)">
    <path d="{drum}" fill="url(#wallShade)"/>
  </g>

  <!-- the mesh floor, sunk below the rim -->
  <use href="#floor" fill="#7E3722" opacity="0.42"/>
  <g clip-path="url(#floorClip)" stroke="{mesh}" stroke-width="{stroke}"
     stroke-linecap="round" fill="none" opacity="{alpha}">
    <path d="{weave}"/>
  </g>
  <!-- the floor's own rim, where it meets the wall -->
  <use href="#floor" fill="none" stroke="{wall}" stroke-width="5" opacity="0.42"/>
</svg>
'''


def main() -> None:
    written: list[str] = []
    for name, divisions in TIERS.items():
        svg = build(divisions=divisions, tier=name)
        (SOURCE / name).write_text(svg, encoding="utf-8")
        if name in SHIPPED:
            (STATIC / name).write_text(svg, encoding="utf-8")
        written.append(name)

    mono = build(monochrome=True)
    (SOURCE / "logo-mono.svg").write_text(mono, encoding="utf-8")
    written.append("logo-mono.svg")

    print(f"opening {2 * RX:.0f}x{2 * RY:.0f}px  rim {RIM_T}px  wall {WALL_H}px")
    print(f"floor sunk {FLOOR_DROP}px, squashed to {FLOOR_FLAT}")
    for name, divisions in TIERS.items():
        print(f"  {name:<18} {divisions}x{divisions} weave")
    print("wrote " + ", ".join(written))


if __name__ == "__main__":
    main()
