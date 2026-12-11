#!/usr/bin/env python3
"""Render the Diakrisis sieve mark in real 3D, to PNG.

The SVG mark fakes depth with gradients. This does not: the drum, the bore, the
rim bevel and the wire grid are signed-distance geometry, and every pixel is
ray-marched against it. Shadows are traced by shadow rays, crevice darkening is
sampled ambient occlusion, and the wire gets a specular highlight because it is
the only metal in the scene.

Dev-only. Needs numpy and pillow; the shipped SVG needs neither.

    python assets/render3d.py --size 1024 --out assets/logo-3d.png
"""

from __future__ import annotations

import argparse
import math
import pathlib

import numpy as np
from PIL import Image

# ---------------------------------------------------------------- geometry
R_OUT = 1.0          # outer radius of the drum
R_IN = 0.828         # radius of the bore
HEIGHT = 0.400       # total drum height, base at y = 0
BEVEL = 0.028        # rounding on the rim edges
WIRE_R = 0.0122      # wire thickness
PITCH = 0.1070       # spacing between threads
RECESS = 0.105       # how far the mesh floor sits below the rim
FLOOR = HEIGHT - RECESS

# how far the bore reaches below the floor; only needs to be enough to close it
BORE_DEPTH = 0.30

# ------------------------------------------------------------------ colour
# terra ramp, sRGB 0..1, matching the SVG mark
C_RIM = np.array([0.855, 0.452, 0.302])
C_WALL = np.array([0.741, 0.361, 0.235])
C_INNER = np.array([0.616, 0.271, 0.169])
C_FLOOR = np.array([0.729, 0.345, 0.216])
C_WIRE = np.array([0.937, 0.906, 0.878])

MAT_BODY, MAT_RIM, MAT_INNER, MAT_FLOOR, MAT_WIRE = 1, 2, 3, 4, 5


# ------------------------------------------------------------- primitives
def sd_round_cyl(rad, y, radius, half_h, rnd):
    """Rounded cylinder, axis on Y. rad is distance from the axis."""
    dr = rad - radius + rnd
    dy = np.abs(y) - half_h + rnd
    outside = np.sqrt(np.maximum(dr, 0.0) ** 2 + np.maximum(dy, 0.0) ** 2)
    inside = np.minimum(np.maximum(dr, dy), 0.0)
    return outside + inside - rnd


def sdf(px, py, pz):
    """Distance to the sieve. y is up, base at 0, rim at HEIGHT."""
    rad = np.sqrt(px * px + pz * pz)

    # outer drum, rounded at both edges. Centred on HEIGHT/2 so the base sits
    # at y = 0 and the rim at y = HEIGHT.
    d_body = sd_round_cyl(rad, py - HEIGHT * 0.5, R_OUT, HEIGHT * 0.5, BEVEL)

    # the bore: a cylinder occupying everything above the floor and inside the
    # bore radius. Subtracting it with max(d, -bore) cuts that region away.
    d_bore = np.maximum(rad - R_IN, FLOOR - py)

    d = np.maximum(d_body, -d_bore)

    # wire: square grid lying on the floor, clipped to the bore
    gy = py - FLOOR - WIRE_R          # height above the floor at the thread
    ax = np.abs(px - np.round(px / PITCH) * PITCH)
    az = np.abs(pz - np.round(pz / PITCH) * PITCH)
    edge = np.maximum(rad - (R_IN - 0.020), 0.0)
    wx = np.sqrt(ax * ax + gy * gy) - WIRE_R + edge
    wz = np.sqrt(az * az + gy * gy) - WIRE_R + edge
    d_wire = np.minimum(wx, wz)

    return np.minimum(d, d_wire), d_wire


def normal(px, py, pz, eps=7e-4):
    """Central-difference gradient of the field."""
    d0 = sdf(px, py, pz)[0]
    nx = sdf(px + eps, py, pz)[0] - d0
    ny = sdf(px, py + eps, pz)[0] - d0
    nz = sdf(px, py, pz + eps)[0] - d0
    n = np.stack([nx, ny, nz], axis=-1)
    return n / np.maximum(np.linalg.norm(n, axis=-1, keepdims=True), 1e-9)


# ------------------------------------------------------------------- rays
def march(origins, dirs, steps=110, far=6.0):
    """Sphere-trace a bundle of rays. origins is per-ray, dirs is shared."""
    t = np.zeros(dirs.shape[:-1])
    hit = np.zeros(dirs.shape[:-1], dtype=bool)
    for _ in range(steps):
        d, _ = sdf(
            origins[:, 0] + dirs[..., 0] * t,
            origins[:, 1] + dirs[..., 1] * t,
            origins[:, 2] + dirs[..., 2] * t,
        )
        near = d < 1e-4
        hit |= near
        t = np.where(hit, t, t + np.clip(d, 1e-4, 0.2))
        if np.all(hit | (t > far)):
            break
    return t, hit & (t < far)


def soft_shadow(pts, nrm, light, k=0.020):
    """Visibility along the light direction, 0..1."""
    ro = pts + nrm * 6e-3
    occl = np.zeros(pts.shape[:-1])
    t = np.full(pts.shape[:-1], 0.03)
    done = np.zeros(pts.shape[:-1], dtype=bool)
    for _ in range(36):
        q = ro + light * t[..., None]
        d, _ = sdf(q[..., 0], q[..., 1], q[..., 2])
        occl = np.maximum(occl, k / np.maximum(d, 1e-4))
        t = t + np.clip(d, 0.010, 0.10)
        done |= (t > 2.6) | (d < 1e-4)
        if np.all(done):
            break
    return np.clip(1.0 - 1.9 * occl, 0.0, 1.0)


def ambient_occlusion(pts, nrm, samples=5):
    """Cheap AO: march a few points along the normal and compare to the field."""
    occ = np.zeros(pts.shape[:-1])
    weight = 0.0
    for i in range(1, samples + 1):
        h = 0.012 + 0.048 * i
        q = pts + nrm * h
        d, _ = sdf(q[..., 0], q[..., 1], q[..., 2])
        occ += np.clip((h - d) / h, 0.0, 1.0) * i
        weight += i
    return np.clip(1.0 - 0.9 * occ / max(weight, 1e-9), 0.0, 1.0)


def classify(pts, d_wire):
    """Which material is this hit point?"""
    px, py, pz = pts[..., 0], pts[..., 1], pts[..., 2]
    rad = np.sqrt(px * px + pz * pz)

    mat = np.full(py.shape, MAT_BODY, dtype=np.int8)
    mat = np.where(rad < R_IN - 1e-3, MAT_INNER, mat)
    mat = np.where((rad < R_IN - 1e-3) & (py > FLOOR - 0.006), MAT_FLOOR, mat)
    mat = np.where(py > HEIGHT - BEVEL * 1.4, MAT_RIM, mat)
    mat = np.where(d_wire < 0.0045, MAT_WIRE, mat)
    return mat


def render(size: int, ss: int, azimuth: float, elevation: float) -> Image.Image:
    """Render at size x size, with ss x ss supersampling."""
    n = size * ss
    az, el = math.radians(azimuth), math.radians(elevation)

    # orthographic camera looking down onto the drum: this is the 3/4 view of
    # the reference photographs, and orthographic keeps the silhouette clean
    fwd = np.array([math.sin(az) * math.cos(el), -math.sin(el), math.cos(az) * math.cos(el)])
    right = np.array([math.cos(az), 0.0, -math.sin(az)])
    up = np.cross(right, fwd)
    up /= np.linalg.norm(up)

    centre = np.array([0.0, HEIGHT * 0.40, 0.0])
    half = 1.34

    lin = (np.arange(n) + 0.5) / n * 2.0 - 1.0
    gx, gy = np.meshgrid(lin * half, -lin * half)

    # True orthographic: every pixel looks along the same direction, and the
    # film plane slides sideways. Fanning rays from one point instead gives a
    # perspective view whose framing depends on camera distance, which is how
    # the object ended up occupying a third of its own frame.
    flat = np.broadcast_to(fwd, (n, n, 3)).reshape(-1, 3)
    origin = (
        centre
        - 2.6 * fwd
        + gx.reshape(-1)[:, None] * right
        + gy.reshape(-1)[:, None] * up
    )
    t, hit = march(origin, flat)

    img = np.zeros((flat.shape[0], 4), dtype=np.float32)

    if hit.any():
        pts = origin[hit] + flat[hit] * t[hit][:, None]
        d_wire = sdf(pts[:, 0], pts[:, 1], pts[:, 2])[1]
        nrm = normal(pts[:, 0], pts[:, 1], pts[:, 2])
        mats = classify(pts, d_wire)

        # three lights: key from upper left, cool fill, warm rim from behind
        key = np.array([-0.52, 0.80, -0.55])
        key /= np.linalg.norm(key)
        fill = np.array([-0.80, 0.30, 0.42])
        fill /= np.linalg.norm(fill)
        back = np.array([0.45, 0.55, 0.62])
        back /= np.linalg.norm(back)

        sh = soft_shadow(pts, nrm, key)
        occ = ambient_occlusion(pts, nrm)

        base = np.zeros((pts.shape[0], 3), dtype=np.float32)
        base[mats == MAT_BODY] = C_WALL
        base[mats == MAT_RIM] = C_RIM
        base[mats == MAT_INNER] = C_INNER * 0.92
        base[mats == MAT_FLOOR] = C_FLOOR
        base[mats == MAT_WIRE] = C_WIRE

        ndl = np.clip(nrm @ key, 0.0, 1.0)
        ndf = np.clip(nrm @ fill, 0.0, 1.0)
        ndb = np.clip(nrm @ back, 0.0, 1.0)

        # rim light only catches upward-facing surface
        sky = np.clip(nrm[:, 1] * 0.5 + 0.5, 0.0, 1.0)

        light = (
            0.58 * occ * (0.55 + 0.45 * sky)
            + 1.15 * ndl * sh
            + 0.30 * ndf * occ
            + 0.22 * ndb * (0.3 + 0.7 * occ)
        )

        col = base * light[:, None]

        # specular: the wire is the only metal, so only it gets a highlight
        view = -flat[hit]
        h = key[None, :] + view
        h /= np.maximum(np.linalg.norm(h, axis=-1, keepdims=True), 1e-9)
        spec = np.clip((nrm * h).sum(-1), 0.0, 1.0) ** 48
        wire = (mats == MAT_WIRE)
        col += (spec * sh * 0.55)[:, None] * np.array([1.0, 0.97, 0.93])[None, :] * wire[:, None]

        # a touch of specular on the rim, wide and weak, so it reads as polished
        spec2 = np.clip((nrm * h).sum(-1), 0.0, 1.0) ** 18
        rim = (mats == MAT_RIM) | (mats == MAT_BODY)
        col += (spec2 * sh * 0.10)[:, None] * rim[:, None]

        col = np.clip(col, 0.0, 1.0)
        # filmic-ish toe so the shadowed interior does not go flat grey
        col = col ** (1.0 / 1.12)

        img[hit, :3] = col
        img[hit, 3] = 1.0

    img = img.reshape(n, n, 4)

    # box-filter down to the output size; alpha-weighted so edges stay clean
    if ss > 1:
        img = img.reshape(size, ss, size, ss, 4)
        a = img[..., 3:4]
        rgb = (img[..., :3] * a).sum(axis=(1, 3)) / np.maximum(a.sum(axis=(1, 3)), 1e-6)
        alpha = a.mean(axis=(1, 3))
        img = np.concatenate([rgb, alpha], axis=-1)

    out = (np.clip(img, 0.0, 1.0) ** (1 / 1.0) * 255).astype(np.uint8)
    return Image.fromarray(out, "RGBA")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--size", type=int, default=1024)
    ap.add_argument("--ss", type=int, default=2)
    ap.add_argument("--azimuth", type=float, default=24.0)
    ap.add_argument("--elevation", type=float, default=40.0)
    ap.add_argument("--out", default="assets/logo-3d.png")
    args = ap.parse_args()

    img = render(args.size, args.ss, args.azimuth, args.elevation)
    out = pathlib.Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    print(f"wrote {out}  {img.size[0]}x{img.size[1]}")


if __name__ == "__main__":
    main()
