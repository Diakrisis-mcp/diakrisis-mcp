#!/usr/bin/env python3
"""Generate the Diakrisis sieve mark as exact SVG geometry.

Hand-writing coordinates for a perspective weave is how you get a logo that
looks subtly wrong forever, so the geometry is computed:

  * the opening is an ellipse foreshortened to the three-quarter angle of the
    reference photographs (ry / rx ~= 0.65)
  * the mesh is concentric rings crossed by radial warp, because a sieve's wire
    is woven in circles, not squares. Rings also degrade gracefully: squared
    grids alias into moire when downscaled
  * the drum wall is the front half of the opening pushed down, so the
    silhouette is one continuous vessel rather than a stack of ellipses

Three flat tones and no outlines. An outlined, shaded sieve turns into a jar
lid by about 48px; a three-tone silhouette with the mesh knocked out in paper
reads at any size.

Three variants, chosen by intended size:
  logo.svg          512px and up  (9 rings + 20 spokes)
  logo-compact.svg  48px and down (5 bolder rings, no spokes)
  logo-mono.svg     single-colour, for stamps and favicons

Run:  python assets/make_logo.py
"""

from __future__ import annotations

import math
import pathlib

SOURCE = pathlib.Path(__file__).parent
# The dashboard serves exactly one directory (static/), so the shipped copies
# live there. Regenerating writes both, because a build script that produces a
# file somewhere the app cannot see it is a build script that lies.
STATIC = SOURCE.parent / "static"

# Palette: these three tones are the mark. Nothing else carries meaning.
RIM_TOP = "#C96442"      # lit top surface of the rim
WALL = "#A94E33"         # drum wall, in shadow
FLOOR = "#B8573A"        # interior, between the two
MESH = "#FDF6F1"         # paper showing through the mesh
INK = "#1F1E1C"          # monochrome variant

S = 512
CX, CY = 256, 236        # centre of the opening
RX = 170                 # outer radius, x
FLAT = 0.655             # foreshortening
RY = RX * FLAT
RIM_T = 26               # rim thickness measured along x
IN_RX = RX - RIM_T
IN_RY = RY - RIM_T * FLAT
WALL_H = 74              # visible height of the drum below the rim
MESH_INSET = 6
M_RX = IN_RX - MESH_INSET
M_RY = IN_RY - MESH_INSET * FLAT

# Mesh density per size tier. These are three genuinely different drawings, not
# one drawing scaled three ways: a 9-ring weave at 16px is 2.5px of wire per
# ring, which fuses into a flat disc. Measured by rendering each tier at the
# sizes it is meant for and comparing.
#
#   tier      rings  spokes  stroke  opacity   use
#   master      9     20      2.6     0.62     >= 128px
#   compact     7     14      4.0     0.85     48-128px
#   icon        4     10      7.0     1.00     16-48px
TIERS = {
    "logo.svg":          (9, 20, 2.6, 0.62),
    "logo-compact.svg":  (7, 14, 4.0, 0.85),
    "logo-icon.svg":     (4, 10, 7.0, 1.00),
}

# Which variants the dashboard serves. favicon.ico is built separately by
# tools/build_favicon.sh because an ICO is a raster container, not SVG.
SHIPPED = {"logo.svg", "logo-compact.svg", "logo-icon.svg"}


def _front_arc(rx: float, ry: float, cy: float) -> str:
    """Left-to-right arc across the front (lower) half of an ellipse."""
    return (
        f"M{CX - rx:.1f} {cy:.1f}"
        f"A{rx:.1f} {ry:.1f} 0 0 0 {CX + rx:.1f} {cy:.1f}"
    )


def mesh_weave(rings: int, spokes: int) -> str:
    """Concentric rings, plus radial warp threads if requested.

    Each ring is two elliptical arcs, because SVG cannot draw a closed ellipse
    inside a single path segment. Vertical squash is applied by ry, so the
    whole weave inherits the same tilt as the rim.
    """
    parts: list[str] = []
    for ring in range(1, rings + 1):
        rad = ring / (rings + 1)
        rx, ry = M_RX * rad, M_RY * rad
        parts.append(
            f"M{CX - rx:.1f} {CY:.1f}"
            f"A{rx:.1f} {ry:.1f} 0 1 0 {CX + rx:.1f} {CY:.1f}"
            f"A{rx:.1f} {ry:.1f} 0 1 0 {CX - rx:.1f} {CY:.1f}"
        )
    for k in range(spokes):
        a = 2 * math.pi * k / spokes
        parts.append(
            f"M{CX:.1f} {CY:.1f}"
            f"L{CX + M_RX * math.cos(a):.1f} {CY + M_RY * math.sin(a):.1f}"
        )
    return " ".join(parts)


def build(
    monochrome: bool = False,
    rings: int = 9,
    spokes: int = 20,
    stroke: float = 2.6,
    alpha: float = 0.62,
) -> str:
    rim = INK if monochrome else RIM_TOP
    wall = INK if monochrome else WALL
    floor = MESH if monochrome else FLOOR
    mesh = "#FFFFFF" if monochrome else MESH

    weave = mesh_weave(rings, spokes)

    drum = (
        f"{_front_arc(RX, RY, CY)}"
        f"L{CX + RX:.1f} {CY + WALL_H}"
        f"A{RX:.1f} {RY:.1f} 0 0 1 {CX - RX:.1f} {CY + WALL_H}Z"
    )

    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {S} {S}"
     width="{S}" height="{S}" role="img" aria-labelledby="title desc">
  <title id="title">Diakrisis</title>
  <desc id="desc">A round sieve seen from above: a rim, a drum wall, and a fine mesh floor.</desc>

  <defs>
    <ellipse id="inner" cx="{CX}" cy="{CY}" rx="{IN_RX:.1f}" ry="{IN_RY:.1f}"/>
    <clipPath id="meshClip"><use href="#inner"/></clipPath>
  </defs>

  <!-- drum wall: the silhouette that makes it a vessel, not a ring -->
  <path d="{drum}" fill="{wall}"/>

  <!-- top surface of the rim, with the interior punched out of it -->
  <ellipse cx="{CX}" cy="{CY}" rx="{RX:.1f}" ry="{RY:.1f}" fill="{rim}"/>
  <use href="#inner" fill="{floor}"/>

  <!-- the mesh: concentric rings, the way sieve wire is actually woven -->
  <g clip-path="url(#meshClip)" stroke="{mesh}" stroke-width="{stroke}"
     stroke-linecap="round" fill="none" opacity="{alpha}">
    <path d="{weave}"/>
  </g>

  <!-- the interior recedes: a whisper of shadow under the far rim -->
  <path d="M{CX - IN_RX:.1f} {CY:.1f}
           A{IN_RX:.1f} {IN_RY:.1f} 0 0 1 {CX + IN_RX:.1f} {CY:.1f}"
        fill="none" stroke="{wall}" stroke-width="9"
        stroke-linecap="round" opacity="0.30"/>
</svg>
'''


def main() -> None:
    written: list[str] = []
    for name, (rings, spokes, stroke, alpha) in TIERS.items():
        svg = build(rings=rings, spokes=spokes, stroke=stroke, alpha=alpha)
        (SOURCE / name).write_text(svg, encoding="utf-8")
        if name in SHIPPED:
            (STATIC / name).write_text(svg, encoding="utf-8")
        written.append(name)

    # single-colour lockup, for stamps, favicons and one-colour print
    (SOURCE / "logo-mono.svg").write_text(build(monochrome=True), encoding="utf-8")
    written.append("logo-mono.svg")

    print(f"opening {2 * RX:.0f}x{2 * RY:.0f}px  rim {RIM_T}px  wall {WALL_H}px")
    for name, (rings, spokes, stroke, alpha) in TIERS.items():
        print(f"  {name:<18} {rings} rings + {spokes} spokes, {stroke}px @ {alpha}")
    print("wrote " + ", ".join(written))


if __name__ == "__main__":
    main()
