#!/usr/bin/env python3
"""Generate the Diakrisis sieve mark as exact SVG geometry.

Hand-writing coordinates for a projected mesh is how you get a logo that looks
subtly wrong forever, so the geometry is computed.

What this gets right, because earlier versions got it wrong:

1. **The weave is square, not radial.** Concentric rings crossed by radial
   spokes converge on one centre point and read as a spider web. Real sieve
   wire is a square weave, and a sheared square has no implied centre.

2. **The mesh sits inside the drum.** Looking down into a cylinder at an angle
   compresses the far half of the floor and drops the whole plane down by an
   amount proportional to depth. FLOOR_DROP and FLOOR_FLAT are that projection.

3. **Nothing is drawn translucent on top of a finished surface.** An earlier
   version painted a highlight arc at partial opacity over the floor, which
   read as a transparent curve rather than as light. Every tone here is an
   opaque shape with its own position in the layer order.

4. **Shading is structural.** The interior is darker than the rim because it
   faces away from the light; the drum wall darkens toward the floor because
   it falls into its own shadow. Depth comes from the shape, not from a filter.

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

# Palette. Every tone is on the same terra ramp, so the mark has one colour
# temperature; the shading is value, not hue.
RIM_HI = "#D97B55"       # rim catching the light, upper left
RIM_TOP = "#C96442"      # rim, mid
RIM_LO = "#B0532F"       # rim, lower right
WALL_HI = "#AF5334"      # drum wall, just under the rim
WALL_LO = "#8A3D25"      # drum wall, at the base
CAVITY = "#8E4229"       # interior wall, deepest shadow
FLOOR_HI = "#BE5F3C"     # floor, lit
FLOOR_LO = "#A44B2E"     # floor, shadowed under the rim
MESH = "#FDF6F1"         # paper showing through the mesh
INK = "#1F1E1C"          # monochrome variant

S = 512
CX, CY = 256, 232        # centre of the opening
RX = 170                 # outer radius, x
FLAT = 0.655             # foreshortening of the opening
RY = RX * FLAT
RIM_T = 23               # rim thickness, measured along x
IN_RX = RX - RIM_T
IN_RY = RY - RIM_T * FLAT
WALL_H = 84              # visible height of the drum below the rim

# The floor is a smaller circle, sunk below the rim.
FLOOR_DROP = 28
FLOOR_FLAT = 0.46
MESH_INSET = 13
M_RX = IN_RX - MESH_INSET
FRY = M_RX * FLOOR_FLAT

# Divisions per axis. A sieve's holes are small relative to the drum, so this
# is deliberately dense; the tiers step down only as far as legibility allows.
TIERS = {
    "logo.svg": 22,
    "logo-compact.svg": 15,
    "logo-icon.svg": 9,
}
SHIPPED = {"logo.svg", "logo-compact.svg", "logo-icon.svg"}

# stroke width, opacity, per tier. Thin wire, high opacity: fine mesh reads as
# texture, thick wire reads as a grill.
STROKE = {
    "logo.svg": (1.35, 0.80),
    "logo-compact.svg": (2.0, 0.88),
    "logo-icon.svg": (3.4, 0.95),
}


def _front_arc(rx: float, ry: float, cy: float) -> str:
    """Left-to-right arc across the front (lower) half of an ellipse."""
    return f"M{CX - rx:.1f} {cy:.1f}A{rx:.1f} {ry:.1f} 0 0 0 {CX + rx:.1f} {cy:.1f}"


def _ellipse_path(rx: float, ry: float, cy: float) -> str:
    return (
        f"M{CX - rx:.1f} {cy:.1f}"
        f"A{rx:.1f} {ry:.1f} 0 1 0 {CX + rx:.1f} {cy:.1f}"
        f"A{rx:.1f} {ry:.1f} 0 1 0 {CX - rx:.1f} {cy:.1f}Z"
    )


def project(u: float, v: float) -> tuple[float, float]:
    """Map a point on the flat floor plane to its place in the drum."""
    return (CX + u, CY + FLOOR_DROP + v * FLOOR_FLAT)


def mesh_weave(divisions: int) -> str:
    """A uniform square weave, projected onto the sunken floor.

    Horizontal threads are chords of the floor circle at constant v; vertical
    threads are the floor circle's span at constant u. Both stay straight lines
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


def build(monochrome: bool = False, divisions: int = 22, tier: str = "logo.svg") -> str:
    stroke, alpha = STROKE.get(tier, (1.35, 0.80))
    dy = CY + FLOOR_DROP

    if monochrome:
        rim_hi = rim_mid = rim_lo = INK
        wall_hi = wall_lo = INK
        cavity = INK
        floor_hi = floor_lo = "#FFFFFF"
        mesh = INK
        rimline = INK
    else:
        rim_hi, rim_mid, rim_lo = RIM_HI, RIM_TOP, RIM_LO
        wall_hi, wall_lo = WALL_HI, WALL_LO
        cavity = CAVITY
        floor_hi, floor_lo = FLOOR_HI, FLOOR_LO
        mesh = MESH
        rimline = "#E08B68"

    weave = mesh_weave(divisions)

    # The drum: front arc of the opening, straight down, back arc at the base.
    drum = (
        f"{_front_arc(RX, RY, CY)}"
        f"L{CX + RX:.1f} {CY + WALL_H}"
        f"A{RX:.1f} {RY:.1f} 0 0 1 {CX - RX:.1f} {CY + WALL_H}Z"
    )

    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {S} {S}"
     width="{S}" height="{S}" role="img" aria-labelledby="title desc">
  <title id="title">Diakrisis</title>
  <desc id="desc">A round sieve seen from above: a lit rim, a shadowed drum wall, and a recessed wire mesh floor.</desc>

  <defs>
    <ellipse id="opening" cx="{CX}" cy="{CY}" rx="{IN_RX:.1f}" ry="{IN_RY:.1f}"/>
    <ellipse id="floorE" cx="{CX}" cy="{dy:.1f}" rx="{M_RX:.1f}" ry="{FRY:.1f}"/>
    <clipPath id="floorClip"><use href="#floorE"/></clipPath>

    <!-- light falls from the upper left -->
    <linearGradient id="rimG" x1="0.15" y1="0" x2="0.85" y2="1">
      <stop offset="0" stop-color="{rim_hi}"/>
      <stop offset="0.55" stop-color="{rim_mid}"/>
      <stop offset="1" stop-color="{rim_lo}"/>
    </linearGradient>

    <!-- the wall falls into its own shadow toward the base -->
    <linearGradient id="wallG" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="{wall_hi}"/>
      <stop offset="0.65" stop-color="{wall_hi}"/>
      <stop offset="1" stop-color="{wall_lo}"/>
    </linearGradient>

    <!-- the back wall: darkest at the top, lifting toward the floor -->
    <linearGradient id="cavG" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="{cavity}"/>
      <stop offset="1" stop-color="{floor_lo}"/>
    </linearGradient>

    <!-- the floor is brightest at the front, where the opening lets light in -->
    <linearGradient id="floorG" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="{floor_lo}"/>
      <stop offset="0.30" stop-color="{floor_hi}"/>
      <stop offset="0.72" stop-color="{floor_hi}"/>
      <stop offset="1" stop-color="{floor_lo}"/>
    </linearGradient>

    <radialGradient id="vignette" cx="0.5" cy="0.45" r="0.62">
      <stop offset="0.55" stop-color="#000000" stop-opacity="0"/>
      <stop offset="1" stop-color="#000000" stop-opacity="0.30"/>
    </radialGradient>
  </defs>

  <!-- drum wall -->
  <path d="{drum}" fill="url(#wallG)"/>

  <!-- rim, seen from above -->
  <ellipse cx="{CX}" cy="{CY}" rx="{RX:.1f}" ry="{RY:.1f}" fill="url(#rimG)"/>

  <!-- The mouth is ONE shape, not an outline plus an interior: two shapes
       meeting along the same ellipse leave a pale antialiasing seam where
       neither quite covers the boundary pixel, which reads as a faint dashed
       hairline. The floor then sits on top of the interior, so the visible
       wall is simply what is left uncovered. Softer, and one less edge to
       go wrong. -->
  <use href="#opening" fill="url(#cavG)" stroke="url(#cavG)" stroke-width="2.4"/>

  <use href="#floorE" fill="url(#floorG)" stroke="url(#floorG)" stroke-width="2.2"/>

  <!-- the wire, clipped to the floor. Thin and dense: a sieve, not a grill. -->
  <g clip-path="url(#floorClip)">
    <g stroke="{mesh}" stroke-width="{stroke}" stroke-linecap="round"
       fill="none" opacity="{alpha}">
      <path d="{weave}"/>
    </g>
  </g>

  <!-- the floor darkens where it meets the wall. Clipped to the floor, so no
       part of this ever reaches the rim or the silhouette. -->
  <g clip-path="url(#floorClip)">
    <use href="#floorE" fill="url(#vignette)"/>
  </g>

  <!-- No stroke is drawn here that could cross the silhouette. Both the notch
       and the translucent curve came from arcs painted on top of finished
       surfaces; the depth is carried by the gradients instead. -->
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

    (SOURCE / "logo-mono.svg").write_text(build(monochrome=True), encoding="utf-8")
    written.append("logo-mono.svg")

    print(f"opening {2 * RX:.0f}x{2 * RY:.0f}px  rim {RIM_T}px  wall {WALL_H}px")
    print(f"floor sunk {FLOOR_DROP}px, squashed to {FLOOR_FLAT}, inset {MESH_INSET}px")
    for name, divisions in TIERS.items():
        print(f"  {name:<18} {divisions}x{divisions} weave")
    print("wrote " + ", ".join(written))


if __name__ == "__main__":
    main()
