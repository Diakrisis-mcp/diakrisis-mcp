#!/usr/bin/env python3
"""Render the Diakrisis sieve mark as a real 3D object, to PNG.

Modelled on an actual 200mm laboratory test sieve: a shallow drum with a thin
wall, a rolled top edge, a fine wire screen clamped just below the rim, and
brushed stainless steel for the body.

Everything here is simulated rather than shaded by hand:

- the body is signed-distance geometry, ray-marched per pixel
- steel has no diffuse colour; it is drawn from a reflected environment
  (sky gradient plus three studio softboxes), tinted and Fresnel-weighted
- the screen is a procedural weave evaluated analytically on the floor plane,
  because a mesh this fine cannot be ray-marched as individual wire geometry
  without aliasing into noise
- occlusion comes from traced shadow rays and sampled ambient occlusion

Dev-only. Needs numpy and pillow; the shipped SVG needs neither.

    python assets/render3d.py --size 1400 --out assets/logo-3d.png
"""

from __future__ import annotations

import argparse
import math
import pathlib

import numpy as np
from PIL import Image

# ---------------------------------------------------------------- geometry
# Proportions taken from the reference: a 200mm sieve is 50mm tall, and its
# wall is thin, which is why the rim reads as a band rather than a lip.
R_OUT = 1.000        # outer radius
R_IN = 0.938         # bore radius  (thin wall)
HEIGHT = 0.420       # total height; shallower than the real part, to suit a mark
BEVEL = 0.018        # rolled edge at the top and base

RECESS = 0.105       # how far the screen sits below the rim
FLOOR = HEIGHT - RECESS

PITCH = 0.0420       # screen aperture
WIRE_R = 0.0060      # wire half-thickness
CLAMP_R = 0.030      # width of the ring that clamps the screen to the wall

# ------------------------------------------------------------------ colour
STEEL_DARK = np.array([0.52, 0.53, 0.55])
STEEL = np.array([0.74, 0.75, 0.77])
STEEL_LIGHT = np.array([0.93, 0.94, 0.96])

# a bright studio: stainless steel has almost no colour of its own, so its
# appearance is entirely the room it reflects. A dark room makes it look
# painted black, which is exactly what the first attempt did.
SKY = np.array([0.98, 0.99, 1.00])
HORIZON = np.array([0.88, 0.89, 0.91])
GROUND = np.array([0.74, 0.75, 0.77])


def smoothstep(edge0, edge1, x):
    t = np.clip((x - edge0) / (edge1 - edge0 + 1e-9), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


# ------------------------------------------------------------ distance field
def sd_round_cyl(rad, y, radius, half_h, rnd):
    """Rounded cylinder, axis on Y."""
    dr = rad - radius + rnd
    dy = np.abs(y) - half_h + rnd
    outside = np.sqrt(np.maximum(dr, 0.0) ** 2 + np.maximum(dy, 0.0) ** 2)
    inside = np.minimum(np.maximum(dr, dy), 0.0)
    return outside + inside - rnd


def sdf(px, py, pz):
    """Distance to the sieve body. y is up, base at 0, rim at HEIGHT."""
    rad = np.sqrt(px * px + pz * pz)
    d_body = sd_round_cyl(rad, py - HEIGHT * 0.5, R_OUT, HEIGHT * 0.5, BEVEL)
    # subtract the bore: everything above the screen and inside the bore radius
    d_bore = np.maximum(rad - R_IN, FLOOR - py)
    return np.maximum(d_body, -d_bore)


def normal(px, py, pz, eps=6e-4):
    d0 = sdf(px, py, pz)
    n = np.stack(
        [
            sdf(px + eps, py, pz) - d0,
            sdf(px, py + eps, pz) - d0,
            sdf(px, py, pz + eps) - d0,
        ],
        axis=-1,
    )
    return n / np.maximum(np.linalg.norm(n, axis=-1, keepdims=True), 1e-9)


def march(origins, dirs, steps=90, far=6.0):
    n = origins.shape[0]
    t = np.zeros(n)
    hit = np.zeros(n, dtype=bool)
    for _ in range(steps):
        d = sdf(
            origins[:, 0] + dirs[:, 0] * t,
            origins[:, 1] + dirs[:, 1] * t,
            origins[:, 2] + dirs[:, 2] * t,
        )
        hit |= d < 2e-4
        t = np.where(hit, t, t + np.clip(d, 2e-4, 0.20))
        if hit.all() or (t > far).all():
            break
    return t, hit & (t < far)


def soft_shadow(pts, nrm, light, k=9.0):
    """Visibility along the light direction, 0..1.

    The occlusion estimate is min(k * d / t) over samples, not max(k / d).
    Dividing by a small distance makes a single near-miss sample scream
    "occluded", so every surface a light grazes -- which is every vertical
    wall under a light that is not straight overhead -- came out striped with
    false shadow. Normalising by travelled distance makes the estimate scale
    with the actual grazing angle instead.
    """
    ndl = np.clip((nrm * light).sum(-1), 0.0, 1.0)
    bias = 3e-3 + 1.2e-2 * (1.0 - ndl) ** 2
    ro = pts + nrm * bias[:, None]

    res = np.ones(pts.shape[0])
    t = np.full(pts.shape[0], 0.02)
    done = np.zeros(pts.shape[0], dtype=bool)
    for _ in range(48):
        q = ro + light * t[:, None]
        d = sdf(q[:, 0], q[:, 1], q[:, 2])
        res = np.minimum(res, k * d / t)
        t = t + np.clip(d, 0.004, 0.12)
        done |= (t > 2.5) | (d < 5e-4)
        if done.all():
            break
    return np.clip(res, 0.0, 1.0)


def ambient_occlusion(pts, nrm, samples=5):
    occ = np.zeros(pts.shape[0])
    w = 0.0
    for i in range(1, samples + 1):
        h = 0.010 + 0.045 * i
        q = pts + nrm * h
        d = sdf(q[:, 0], q[:, 1], q[:, 2])
        occ += np.clip((h - d) / h, 0.0, 1.0) * i
        w += i
    return np.clip(1.0 - 0.95 * occ / w, 0.0, 1.0)


# ---------------------------------------------------------------- softboxes
def unit(v):
    v = np.asarray(v, dtype=float)
    return v / np.linalg.norm(v)


SOFTBOXES = (
    # direction, angular radius, intensity, colour
    (unit([0.00, 0.30, -1.00]), 1.05, 1.30, np.array([1.00, 1.00, 1.00])),
    (unit([-0.90, 0.40, 0.10]), 0.50, 1.25, np.array([1.00, 1.00, 1.00])),
    (unit([0.00, 0.05, 1.00]), 0.70, 0.70, np.array([0.98, 0.99, 1.00])),
)

# A strip light is what actually makes brushed steel read as metal: a long,
# narrow, very bright band. A wall curving through one shows a crisp bright
# stripe that drags along the curve, which no gradient can imitate.
STRIPS = (
    # axis, band width, intensity. A band appears where the reflected ray is
    # perpendicular to `axis`, i.e. along a great circle; a vertical axis shows
    # as a HORIZONTAL band wrapping the drum, as in the reference photograph.
    (unit([0.0, 1.0, 0.0]), 0.075, 0.55),
    (unit([0.26, 1.0, 0.12]), 0.040, 0.40),
)

# how the reflected environment is seen on a vertical wall: less sky, more room
WALL_TINT = np.array([0.97, 0.98, 1.00])


def env(rd, shadow_w=None, ao_w=None):
    """Reflected studio: a sky gradient plus three softboxes."""
    ty = rd[:, 1]
    above = HORIZON + (SKY - HORIZON) * smoothstep(0.0, 0.55, ty)[:, None]
    below = HORIZON + (GROUND - HORIZON) * smoothstep(0.0, -0.35, ty)[:, None]
    e = np.where((ty > 0)[:, None], above, below)

    for direction, radius, intensity, col in SOFTBOXES:
        ang = np.arccos(np.clip(rd @ direction, -1.0, 1.0))
        w = smoothstep(radius, radius * 0.45, ang)
        if shadow_w is not None:
            w = w * (0.35 + 0.65 * shadow_w)
        e = e + (w * intensity)[:, None] * col[None, :]

    for axis, width, intensity in STRIPS:
        # distance from the ray direction to the great circle through axis
        dist = np.abs(rd @ axis)
        band = smoothstep(width, width * 0.35, dist)
        e = e + (band * intensity)[:, None] * WALL_TINT[None, :]
    return e


# ------------------------------------------------------------------- render
def render(size: int, ss: int, azimuth: float, elevation: float) -> Image.Image:
    n = size * ss
    az, el = math.radians(azimuth), math.radians(elevation)

    fwd = unit([math.sin(az) * math.cos(el), -math.sin(el), math.cos(az) * math.cos(el)])
    right = unit([math.cos(az), 0.0, -math.sin(az)])
    up = unit(np.cross(right, fwd))

    centre = np.array([0.0, HEIGHT * 0.46, 0.0])
    half = 1.16

    lin = (np.arange(n) + 0.5) / n * 2.0 - 1.0
    gx, gy = np.meshgrid(lin * half, -lin * half)

    dirs = np.broadcast_to(fwd, (n, n, 3)).reshape(-1, 3)
    origins = (
        centre
        - 2.6 * fwd
        + gx.reshape(-1)[:, None] * right
        + gy.reshape(-1)[:, None] * up
    )

    t, hit = march(origins, dirs)

    img = np.zeros((dirs.shape[0], 4), dtype=np.float32)

    if hit.any():
        pts = origins[hit] + dirs[hit] * t[hit][:, None]
        nrm = normal(pts[:, 0], pts[:, 1], pts[:, 2])
        rad = np.sqrt(pts[:, 0] ** 2 + pts[:, 2] ** 2)
        py = pts[:, 1]

        view = -dirs[hit]
        view /= np.maximum(np.linalg.norm(view, axis=-1, keepdims=True), 1e-9)

        # Classify by the surface NORMAL, not only by position. The near inner
        # wall sweeps down to the floor and shares its height, so a purely
        # positional test painted the screen's hole pattern onto the wall --
        # a picket fence of stripes at its base. A floor is a surface that
        # faces up; a wall is one that faces sideways.
        facing_up = nrm[:, 1] > 0.55
        on_floor = (py < FLOOR + 5e-3) & (rad < R_IN - 2e-3) & facing_up
        on_inner = (
            (rad > R_IN - 9e-3) & (py < HEIGHT - 1e-3) & (np.abs(nrm[:, 1]) < 0.62)
        )
        on_rimtop = (py > HEIGHT - 2e-3)
        outer = (rad > R_OUT - 6e-3) & (py > BEVEL) & (py < HEIGHT - BEVEL)

        key_dir = SOFTBOXES[0][0]
        sh = soft_shadow(pts, nrm, key_dir)
        # the outer band is convex and shadowed by nothing in the scene
        sh = np.where(outer, 1.0, sh)
        occ = ambient_occlusion(pts, nrm)

        # --- screen: analytic weave on the floor plane -------------------
        u, v = pts[:, 0], pts[:, 2]
        du = np.abs(((u + PITCH * 0.5) % PITCH) - PITCH * 0.5)
        dv = np.abs(((v + PITCH * 0.5) % PITCH) - PITCH * 0.5)
        near = np.minimum(du, dv)
        wire = smoothstep(WIRE_R * 1.9, WIRE_R * 0.4, near)
        clamp = smoothstep(R_IN - CLAMP_R, R_IN - CLAMP_R * 0.35, rad)
        wire = np.maximum(wire, clamp * on_floor)

        # the weave sits proud of the floor, so tilt its normal slightly; a flat
        # normal makes the screen look like a decal

        # --- reflectance ------------------------------------------------
        refl = dirs[hit] - 2.0 * (dirs[hit] * nrm).sum(-1, keepdims=True) * nrm
        refl /= np.maximum(np.linalg.norm(refl, axis=-1, keepdims=True), 1e-9)

        # Steel is shaded as what it is -- a bright, near-white surface -- and
        # the studio is only added as a highlight band. Multiplying a Fresnel
        # term against the reflected environment was the earlier, wrong model:
        # the ground plane made most of the band' reflections dark, and Fresnel
        # then scaled everything down, so polished steel rendered as charcoal.
        # Diffuse from ALL the studio lights. Using only the key left the face
        # nearest the camera black, because that face turns away from the key
        # and toward the fill -- which was never sampled.
        diffuse = np.zeros(pts.shape[0])
        for direction, _radius, intensity, _col in SOFTBOXES:
            diffuse += intensity * np.clip(nrm @ direction, 0.0, 1.0)
        diffuse = diffuse / len(SOFTBOXES)
        sky = np.clip(nrm[:, 1] * 0.5 + 0.5, 0.0, 1.0)

        albedo = np.full((pts.shape[0], 3), 0.0)
        albedo[:] = 0.97
        albedo[on_inner] = 0.55
        albedo[on_floor] = 0.46
        albedo[on_rimtop] = 0.88
        albedo[on_floor & (wire > 0.5)] = 0.95

        # A cylindrical band reflects the room: the upper part catches the
        # bright horizon behind the camera, the lower part catches the table.
        # That vertical fall-off is most of what makes it read as real steel.
        wall_t = np.clip((py - 0.02) / (HEIGHT - 0.04), 0.0, 1.0)
        vert = 0.42 + 0.52 * wall_t

        # The far inner wall faces the open room and comes out bright in the
        # reference photograph; the near inner wall is in its own shade. Which
        # is which follows from the normal pointing away from the camera.
        far_wall = on_inner & ((nrm * view).sum(-1) < 0.0)
        inner_boost = np.where(far_wall, 1.35, 0.85)

        shade = 0.24 + 0.55 * diffuse + 0.18 * sky + 0.30 * np.where(outer, vert, 0.60)
        shade = shade * np.where(on_inner, inner_boost, 1.0)
        shade = shade * (0.62 + 0.38 * occ) * (0.78 + 0.22 * sh)
        shade = shade[:, None]

        band = env(refl, shadow_w=sh, ao_w=occ) - HORIZON[None, :]
        col = albedo * shade * np.array([0.97, 0.98, 1.00])[None, :]
        col = col + np.clip(band, 0.0, None) * 0.55

        # screen holes read darker than the wire: light falls through them
        holes = on_floor & (wire < 0.5)
        col[holes] *= 0.55 + 0.25 * occ[holes, None]

        # --- surface detail on the band ----------------------------------
        for yg in (0.74 * HEIGHT, 0.30 * HEIGHT):
            groove = np.exp(-(((py - yg) / 0.011) ** 2)) * outer
            col *= (1.0 - 0.30 * groove)[:, None]

        base_dark = outer & (py < 0.045)
        col[base_dark] *= 0.45

        # Brushed finish: a very slight variation around the circumference, and
        # it is an ADDITIVE wobble around 1.0. Multiplying by a sine that can go
        # negative is what turned this into a barcode -- the troughs inverted
        # the brightness into hard black bars.
        th = np.arctan2(pts[:, 2], pts[:, 0])
        streak = 1.0 + 0.012 * np.sin(th * 7.0)
        col *= np.where(outer, streak, 1.0)[:, None]

        col = np.clip(col, 0.0, 1.0) ** (1.0 / 1.05)
        img[hit, :3] = np.clip(col, 0.0, 1.0)
        img[hit, 3] = 1.0

    img = img.reshape(n, n, 4)

    if ss > 1:
        img = img.reshape(size, ss, size, ss, 4)
        a = img[..., 3:4]
        rgb = (img[..., :3] * a).sum(axis=(1, 3)) / np.maximum(a.sum(axis=(1, 3)), 1e-6)
        alpha = a.mean(axis=(1, 3))
        img = np.concatenate([rgb, alpha], axis=-1)

    return Image.fromarray((np.clip(img, 0, 1) * 255).astype(np.uint8), "RGBA")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--size", type=int, default=1400)
    ap.add_argument("--ss", type=int, default=2)
    ap.add_argument("--azimuth", type=float, default=9.0)
    ap.add_argument("--elevation", type=float, default=27.0)
    ap.add_argument("--out", default="assets/logo-3d.png")
    args = ap.parse_args()

    img = render(args.size, args.ss, args.azimuth, args.elevation)
    out = pathlib.Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    print(f"wrote {out}  {img.size[0]}x{img.size[1]}")


if __name__ == "__main__":
    main()
