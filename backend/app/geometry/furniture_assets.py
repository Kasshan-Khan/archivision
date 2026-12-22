"""
Furniture models, built from code: no downloads and no licences to worry about.

Every piece stands on y = 0, is centred on x and z, and faces +z.
"""
import math
from functools import lru_cache
from pathlib import Path
from typing import Callable, Dict, List, Sequence, Tuple

import trimesh

from app.geometry import furniture_shapes
from app.geometry.furniture_shapes import cushion, cylinder, join, leaf, rounded_box, stretched, tube, turned

ASSETS_DIR = Path(__file__).resolve().parent.parent.parent / "assets" / "furniture"

# Canonical [width_x, height_y, depth_z] in meters for each furniture asset
FURNITURE_DIMENSIONS: Dict[str, List[float]] = {
    "single_bed": [1.05, 0.95, 2.0],
    "double_bed": [1.65, 1.0, 2.05],
    "bed": [1.65, 1.0, 2.05],
    "wardrobe": [1.35, 2.05, 0.58],
    "nightstand": [0.48, 0.55, 0.44],
    "desk": [1.3, 0.76, 0.65],
    "chair": [0.52, 0.88, 0.52],
    "sofa": [2.1, 0.85, 0.92],
    "coffee_table": [1.05, 0.42, 0.6],
    "tv_unit": [1.6, 1.15, 0.44],
    "armchair": [0.85, 0.85, 0.85],
    "bookshelf": [1.0, 1.9, 0.36],
    "kitchen_counter": [2.0, 1.08, 0.64],
    "stove": [0.75, 0.92, 0.64],
    "refrigerator": [0.78, 1.88, 0.72],
    "dining_table": [1.5, 0.76, 0.9],
    "dining_chair": [0.46, 0.86, 0.48],
    "toilet": [0.44, 0.78, 0.68],
    "washbasin": [0.72, 1.25, 0.48],
    "shower": [0.9, 2.1, 0.9],
    "bathtub": [1.65, 0.58, 0.76],
    "ceiling_light": [0.45, 0.14, 0.45],
    "ceiling_fan": [1.15, 0.35, 1.15],
    "plant": [0.42, 0.95, 0.42],
    "rug": [2.0, 0.02, 1.4],
}
# What stands on top of a piece and so reaches above its own height, in metres above the floor
EXTRA_HEIGHT = {"nightstand": 0.95, "desk": 1.3, "washbasin": 1.95}

Mesh = trimesh.Trimesh
Size = Tuple[float, float, float]


def _legs(w: float, d: float, h: float, radius: float, material: str, taper: float = 0.65) -> List[Mesh]:
    """Four turned legs at the corners of a w x d rectangle."""
    profile = [(0, 0), (radius * taper, 0), (radius, h), (0, h)]
    return [turned(profile, (sx * w / 2, 0, sz * d / 2), material, 14) for sx in (-1, 1) for sz in (-1, 1)]


def _panels(width: float, height: float, x: float, y: float, z: float, columns: int, rows: int, material: str, gap: float = 0.004, t: float = 0.02) -> List[Mesh]:
    """Cabinet fronts with even gaps. (x, y) is the middle of the whole field."""
    w, h = width / columns, height / rows
    return [
        rounded_box((w - gap, h - gap, t), (x - width / 2 + w * (i + 0.5), y - height / 2 + h * (j + 0.5), z), material, 0.003)
        for i in range(columns) for j in range(rows)
    ]


def _bar_handle(x: float, y: float, z: float, length: float, upright: bool, material: str = "black_metal") -> List[Mesh]:
    h = length / 2
    ends = [(x, y - h, z), (x, y + h, z)] if upright else [(x - h, y, z), (x + h, y, z)]
    bar = tube([(ends[0][0], ends[0][1], z), (ends[0][0], ends[0][1], z + 0.024), (ends[1][0], ends[1][1], z + 0.024), (ends[1][0], ends[1][1], z)], 0.005, material, 8)
    return bar


def _bed(size: Size) -> List[Mesh]:
    w, h, d = size
    front = d / 2
    parts = [
        rounded_box((w, h - 0.12, 0.09), (0, (h - 0.12) / 2 + 0.12, -front + 0.045), "upholstery", 0.03, 3),
        rounded_box((w, 0.2, d - 0.09), (0, 0.24, 0.045), "upholstery", 0.02, 2),
        *_legs(w - 0.16, d - 0.2, 0.15, 0.022, "walnut"),
        rounded_box((w - 0.06, 0.24, d - 0.14), (0, 0.42, 0.045), "linen", 0.06, 3),
        # Duvet, folded back below the pillows, with a throw over the foot
        rounded_box((w - 0.015, 0.2, d * 0.63), (0, 0.475, front - d * 0.315 - 0.004), "linen", 0.07, 3),
        rounded_box((w - 0.012, 0.05, d * 0.12), (0, 0.562, front - d * 0.63 + 0.05), "blanket", 0.022, 3),
        rounded_box((w - 0.008, 0.21, d * 0.24), (0, 0.477, front - d * 0.21), "blanket", 0.07, 3),
    ]
    # Channels sewn into the headboard
    channels = max(3, round(w / 0.27))
    for i in range(channels):
        cw = (w - 0.06) / channels
        parts.append(rounded_box((cw - 0.006, h - 0.6, 0.05), (-w / 2 + 0.03 + cw * (i + 0.5), h - (h - 0.6) / 2 - 0.03, -front + 0.09), "upholstery", 0.024, 3))
    places = (-w * 0.235, w * 0.235) if w > 1.3 else (0.0,)
    for x in places:
        pw = min(0.68, w * 0.43 if len(places) == 2 else w * 0.66)
        parts.append(cushion((pw, 0.2, 0.46), (x, 0.66, -front + 0.31), "linen", (28, 0, 0)))
        parts.append(cushion((pw * 0.62, 0.16, 0.36), (x, 0.69, -front + 0.46), "accent", (48, 0, 0)))
    return parts


def _seating(size: Size, seats: int) -> List[Mesh]:
    w, h, d = size
    arm = 0.17 if seats > 1 else 0.13
    inner = w - 2 * arm
    parts = [
        rounded_box((w - 0.04, 0.17, d - 0.08), (0, 0.205, 0), "upholstery", 0.03, 2),
        *_legs(w - 0.2, d - 0.2, 0.13, 0.02, "walnut"),
        rounded_box((w - 0.02, h - 0.2, 0.2), (0, 0.13 + (h - 0.2) / 2, -d / 2 + 0.1), "upholstery", 0.07, 4),
    ]
    for s in (-1, 1):
        parts.append(rounded_box((arm, 0.46, d - 0.02), (s * (w - arm) / 2, 0.36, 0), "upholstery", 0.06, 4))
    cw = inner / seats
    for i in range(seats):
        x = -inner / 2 + cw * (i + 0.5)
        parts.append(rounded_box((cw - 0.008, 0.17, d - 0.2), (x, 0.365, 0.085), "upholstery", 0.05, 4))
        parts.append(rounded_box((cw - 0.012, 0.4, 0.17), (x, h - 0.235, -d / 2 + 0.255), "upholstery", 0.07, 4, (-11, 0, 0)))
    if seats > 1:
        parts.append(cushion((0.44, 0.17, 0.44), (-inner / 2 + 0.22, 0.655, 0.04), "accent", (68, 14, 0)))
        parts.append(cushion((0.42, 0.16, 0.42), (inner / 2 - 0.22, 0.645, 0.05), "blanket", (66, -16, 0)))
    else:
        parts.append(cushion((0.4, 0.15, 0.36), (0, 0.63, 0.03), "accent", (68, 0, 0)))
    return parts


def _wardrobe(size: Size) -> List[Mesh]:
    w, h, d = size
    parts = [
        rounded_box((w - 0.04, 0.07, d - 0.06), (0, 0.035, -0.01), "black_metal", 0.003),
        rounded_box((w, h - 0.07, d - 0.03), (0, 0.07 + (h - 0.07) / 2, -0.015), "oak", 0.004),
        *_panels(w - 0.03, h - 0.1, 0, 0.07 + (h - 0.07) / 2, d / 2 - 0.02, 3, 1, "lacquer"),
    ]
    door = (w - 0.03) / 3
    for x in (-door / 2 - 0.04, -door / 2 + 0.04, door / 2 + 0.04):
        parts += _bar_handle(x, 1.05, d / 2 - 0.024, 0.32, True)
    return parts


def _nightstand(size: Size) -> List[Mesh]:
    w, h, d = size
    parts = [
        rounded_box((w, h - 0.15, d - 0.02), (0, 0.15 + (h - 0.15) / 2, -0.01), "oak", 0.006),
        *_legs(w - 0.1, d - 0.1, 0.16, 0.016, "black_metal"),
        *_panels(w - 0.04, h - 0.19, 0, 0.15 + (h - 0.15) / 2, d / 2 - 0.018, 1, 2, "lacquer"),
    ]
    for y in (0.255, 0.44):
        parts += _bar_handle(0, y, d / 2 - 0.02, 0.12, False)
    parts += [
        turned([(0, 0), (0.06, 0), (0.06, 0.012), (0.012, 0.022), (0.03, 0.09), (0.036, 0.13), (0.02, 0.19), (0.008, 0.21), (0, 0.21)], (0.06, h, -0.04), "ceramic", 28),
        turned([(0.125, 0.19), (0.09, 0.39), (0.088, 0.39), (0.123, 0.19)], (0.06, h, -0.04), "lamp", 32),
        cylinder(0.03, 0.05, (0.06, h + 0.27, -0.04), "lamp"),
        rounded_box((0.13, 0.022, 0.19), (-0.13, h + 0.011, 0.04), "book_blue", 0.003, 1, (0, 12, 0)),
    ]
    return parts


def _table(size: Size, top: str, legs: str) -> List[Mesh]:
    w, h, d = size
    parts = [
        rounded_box((w, 0.034, d), (0, h - 0.017, 0), top, 0.01, 2),
        *_legs(w - 0.17, d - 0.17, h - 0.034, 0.03, legs),
    ]
    for s in (-1, 1):
        parts.append(rounded_box((w - 0.22, 0.07, 0.02), (0, h - 0.07, s * (d - 0.17) / 2), top, 0.003))
        parts.append(rounded_box((0.02, 0.07, d - 0.22), (s * (w - 0.17) / 2, h - 0.07, 0), top, 0.003))
    return parts


def _dining_table(size: Size) -> List[Mesh]:
    h = size[1]
    bowl = [(0, 0), (0.06, 0), (0.15, 0.07), (0.143, 0.07), (0.055, 0.012), (0, 0.012)]
    return _table(size, "oak", "oak") + [turned(bowl, (0, h, 0), "clay", 32)]


def _desk(size: Size) -> List[Mesh]:
    w, h, d = size
    x = w / 2 - 0.23
    parts = [
        rounded_box((w, 0.028, d), (0, h - 0.014, 0), "oak", 0.006),
        rounded_box((0.4, h - 0.1, d - 0.08), (x, 0.07 + (h - 0.1) / 2, -0.01), "lacquer", 0.005),
        *_panels(0.39, h - 0.12, x, 0.07 + (h - 0.1) / 2, d / 2 - 0.045, 1, 3, "lacquer"),
        *[turned([(0, 0), (0.014, 0), (0.02, h - 0.028), (0, h - 0.028)], (-w / 2 + 0.07, 0, s * (d / 2 - 0.07)), "black_metal", 14) for s in (-1, 1)],
        *[cylinder(0.018, 0.07, (x + sx * 0.16, 0.035, sz * (d / 2 - 0.09)), "black_metal") for sx in (-1, 1) for sz in (-1, 1)],
        # Screen, keyboard and mouse
        rounded_box((0.24, 0.01, 0.17), (-0.12, h + 0.005, -d / 2 + 0.17), "steel", 0.004),
        rounded_box((0.045, 0.2, 0.014), (-0.12, h + 0.1, -d / 2 + 0.14), "steel", 0.004),
        rounded_box((0.61, 0.36, 0.022), (-0.12, h + 0.32, -d / 2 + 0.16), "black_metal", 0.007),
        rounded_box((0.594, 0.344, 0.004), (-0.12, h + 0.32, -d / 2 + 0.172), "black_glass", 0.001),
        rounded_box((0.42, 0.016, 0.13), (-0.14, h + 0.008, 0.08), "lacquer", 0.005),
        rounded_box((0.06, 0.028, 0.1), (0.15, h + 0.014, 0.09), "lacquer", 0.013, 3),
    ]
    for i in range(3):
        parts += _bar_handle(x, 0.08 + (h - 0.12) / 3 * (i + 0.72), d / 2 - 0.04, 0.12, False)
    return parts


def _chair(size: Size, legs: str) -> List[Mesh]:
    w, h, d = size
    seat = 0.45
    parts = [
        rounded_box((w - 0.05, 0.055, d - 0.07), (0, seat, 0.015), "upholstery_dark", 0.024, 3),
        rounded_box((w - 0.07, 0.3, 0.035), (0, h - 0.16, -d / 2 + 0.05), "upholstery_dark", 0.016, 3, (-8, 0, 0)),
    ]
    for s in (-1, 1):
        x = s * (w / 2 - 0.05)
        parts.append(turned([(0, 0), (0.011, 0), (0.018, seat - 0.02), (0, seat - 0.02)], (x, 0, d / 2 - 0.07), legs, 12))
        parts += tube([(x, 0, -d / 2 + 0.025), (x, seat - 0.02, -d / 2 + 0.085), (x, h - 0.08, -d / 2 + 0.045)], 0.013, legs)
        parts += tube([(x, 0.2, d / 2 - 0.07), (x, 0.2, -d / 2 + 0.052)], 0.008, legs)
    return parts


def _coffee_table(size: Size) -> List[Mesh]:
    w, h, d = size
    return [
        rounded_box((w, 0.03, d), (0, h - 0.015, 0), "walnut", 0.012, 2),
        rounded_box((w - 0.16, 0.016, d - 0.16), (0, 0.14, 0), "walnut", 0.005),
        *_legs(w - 0.14, d - 0.14, h - 0.03, 0.02, "black_metal", 0.8),
        rounded_box((0.27, 0.025, 0.2), (-0.22, h + 0.0125, 0.03), "book_sand", 0.004, 1, (0, 8, 0)),
        rounded_box((0.24, 0.022, 0.17), (-0.22, h + 0.036, 0.03), "book_red", 0.004, 1, (0, -6, 0)),
        turned([(0, 0), (0.04, 0), (0.085, 0.05), (0.08, 0.05), (0.036, 0.008), (0, 0.008)], (0.24, h, -0.02), "ceramic", 28),
    ]


def _tv_unit(size: Size) -> List[Mesh]:
    w, h, d = size
    parts = [
        rounded_box((w, 0.32, d - 0.02), (0, 0.29, -0.01), "walnut", 0.006),
        *_panels(w - 0.05, 0.28, 0, 0.29, d / 2 - 0.018, 3, 1, "lacquer"),
        *_legs(w - 0.24, d - 0.12, 0.14, 0.016, "black_metal"),
        rounded_box((1.22, 0.69, 0.028), (0, h - 0.345, -0.07), "black_metal", 0.007),
        rounded_box((1.204, 0.674, 0.004), (0, h - 0.345, -0.055), "black_glass", 0.001),
    ]
    for s in (-1, 1):
        parts.append(rounded_box((0.02, 0.03, 0.2), (s * 0.42, 0.457, -0.07), "black_metal", 0.004))
    parts.append(rounded_box((0.86, 0.05, 0.08), (0, 0.475, 0.08), "black_metal", 0.016, 3))
    return parts


def _bookshelf(size: Size) -> List[Mesh]:
    w, h, d = size
    t = 0.024
    parts = [rounded_box((t, h, d), (s * (w - t) / 2, h / 2, 0), "oak", 0.003) for s in (-1, 1)]
    parts.append(rounded_box((w - 2 * t, h - 0.04, 0.01), (0, h / 2, -d / 2 + 0.01), "oak", 0.002))
    levels = [0.06 + (h - 0.06 - t) * i / 5 for i in range(6)]
    parts += [rounded_box((w - 2 * t, t, d - 0.012), (0, y + t / 2, 0.004), "oak", 0.003) for y in levels]
    colors = ("book_red", "book_sand", "book_blue", "lacquer", "clay", "upholstery_dark")
    # A fixed pattern of widths and heights, so the model is the same every time
    k = 0
    for row, y in enumerate(levels[:-1]):
        x, stop = -w / 2 + t + 0.012, (w / 2 - t - 0.02) - (0.34 if row % 2 else 0.12)
        while x < stop:
            bw = 0.02 + 0.007 * ((k * 5) % 4)
            bh = 0.2 + 0.018 * ((k * 7) % 5)
            bd = 0.17 + 0.012 * ((k * 3) % 4)
            parts.append(rounded_box((bw - 0.002, bh, bd), (x + bw / 2, y + t + bh / 2, d / 2 - 0.05 - bd / 2), colors[(k * 11 + row) % 6], 0.003))
            x += bw
            k += 1
        if row % 2:
            vase = [(0, 0), (0.045, 0), (0.07, 0.07), (0.05, 0.14), (0.025, 0.17), (0.032, 0.19), (0.026, 0.19), (0, 0.17)]
            parts.append(turned(vase, (w / 2 - 0.16, y + t, 0.02), "clay" if row == 1 else "ceramic", 24))
    return parts


def _counter(size: Size) -> List[Mesh]:
    w, h, d = size
    top = 0.9
    # The worktop is laid around the sink, so the bowl is really open
    sx, sw, sd, sz = -0.42, 0.52, 0.38, 0.03
    left, right = sx - sw / 2, sx + sw / 2
    y, t = top - 0.015, 0.03
    parts = [
        rounded_box((w - 0.02, 0.1, d - 0.1), (0, 0.05, -0.04), "black_metal", 0.003),
        rounded_box((w, top - 0.13 - 0.2, d - 0.05), (0, 0.1 + (top - 0.33) / 2, -0.025), "lacquer", 0.004),
        rounded_box((w, 0.2, 0.03), (0, top - 0.13, d / 2 - 0.045), "lacquer", 0.004),
        *[rounded_box((0.02, 0.21, d - 0.05), (s * (w / 2 - 0.01), top - 0.135, -0.025), "lacquer", 0.003) for s in (-1, 1)],
        *_panels(w, top - 0.14, 0, 0.1 + (top - 0.14) / 2, d / 2 - 0.02, 4, 1, "lacquer"),
        rounded_box((left + w / 2, t, d), ((left - w / 2) / 2, y, 0), "stone", 0.003),
        rounded_box((w / 2 - right, t, d), ((right + w / 2) / 2, y, 0), "stone", 0.003),
        rounded_box((sw + 0.004, t, d / 2 + sz - sd / 2), (sx, y, (-d / 2 + sz - sd / 2) / 2), "stone", 0.003),
        rounded_box((sw + 0.004, t, d / 2 - sz - sd / 2), (sx, y, (d / 2 + sz + sd / 2) / 2), "stone", 0.003),
        rounded_box((sw, 0.006, sd), (sx, top - 0.17, sz), "steel", 0.002),
        cylinder(0.035, 0.006, (sx, top - 0.165, sz), "chrome"),
    ]
    for s in (-1, 1):
        parts.append(rounded_box((0.008, 0.18, sd), (sx + s * sw / 2, top - 0.085, sz), "steel", 0.002))
        parts.append(rounded_box((sw, 0.18, 0.008), (sx, top - 0.085, sz + s * sd / 2), "steel", 0.002))
    back = sz - sd / 2 - 0.05
    arc = [(sx, top + 0.1 + 0.08 * math.sin(a), back + 0.08 - 0.08 * math.cos(a)) for a in (math.pi * i / 8 for i in range(9))]
    parts += [cylinder(0.022, 0.02, (sx, top + 0.01, back), "chrome"), *tube([(sx, top, back), *arc, (sx, top + 0.07, back + 0.16)], 0.01, "chrome")]
    parts += tube([(sx + 0.02, top + 0.03, back), (sx + 0.075, top + 0.05, back)], 0.006, "chrome")
    for i in range(4):
        parts += _bar_handle(-w / 2 + w / 4 * (i + 0.5), top - 0.09, d / 2 - 0.015, 0.2, False)
    # Chopping board and jars against the wall
    parts += [
        rounded_box((0.26, 0.16, 0.018), (0.28, top + 0.08, -d / 2 + 0.05), "oak", 0.006, 2, (-8, 0, 0)),
        *[cylinder(0.04, 0.11 - 0.02 * i, (0.62 + 0.1 * i, top + (0.11 - 0.02 * i) / 2, -d / 2 + 0.09), "ceramic", 0.008) for i in range(3)],
    ]
    return parts


def _stove(size: Size) -> List[Mesh]:
    w, h, d = size
    z = d / 2 - 0.02
    parts = [
        rounded_box((w - 0.02, 0.07, d - 0.08), (0, 0.035, -0.02), "black_metal", 0.003),
        rounded_box((w, h - 0.09, d - 0.04), (0, 0.07 + (h - 0.09) / 2, -0.02), "steel", 0.005),
        rounded_box((w, 0.012, d), (0, h - 0.014, 0), "black_glass", 0.004),
        rounded_box((w - 0.03, 0.46, 0.03), (0, 0.41, z), "steel", 0.006),
        rounded_box((w - 0.16, 0.28, 0.006), (0, 0.4, z + 0.015), "black_glass", 0.002),
        rounded_box((w - 0.03, 0.1, 0.02), (0, 0.13, z), "steel", 0.004),
        *_bar_handle(0, 0.6, z + 0.013, w - 0.2, False, "chrome"),
    ]
    for i in range(5):
        knob = cylinder(0.02, 0.022, (0, 0, 0), "black_metal")
        knob.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 2, [1, 0, 0]))
        knob.apply_translation(((i - 2) * 0.12, 0.76, z + 0.008))
        parts.append(knob)
    for x, zz, r in ((-0.18, -0.13, 0.085), (0.18, -0.13, 0.105), (-0.18, 0.13, 0.105), (0.18, 0.13, 0.085)):
        parts.append(turned([(r - 0.004, 0), (r - 0.004, 0.0016), (r, 0.0016), (r, 0)], (x, h - 0.0082, zz), "steel", 36))
    return parts


def _refrigerator(size: Size) -> List[Mesh]:
    w, h, d = size
    z = d / 2 - 0.055
    split = 0.72
    parts = [
        rounded_box((w - 0.04, 0.05, d - 0.12), (0, 0.025, -0.03), "black_metal", 0.003),
        rounded_box((w, h - 0.05, d - 0.09), (0, 0.05 + (h - 0.05) / 2, -0.045), "steel", 0.006),
        rounded_box((w - 0.004, split - 0.06, 0.05), (0, 0.055 + (split - 0.06) / 2, z), "steel", 0.012, 2),
    ]
    for s in (-1, 1):
        parts.append(rounded_box((w / 2 - 0.005, h - split - 0.012, 0.05), (s * w / 4, split + (h - split) / 2, z), "steel", 0.012, 2))
        parts += _bar_handle(s * 0.04, split + 0.42, z + 0.024, 0.6, True, "chrome")
    parts += _bar_handle(0, split - 0.09, z + 0.024, w - 0.25, False, "chrome")
    return parts


def _toilet(size: Size) -> List[Mesh]:
    w, h, d = size
    rim = 0.4
    seat = (0, 0, 0.09)
    squash = 1.24
    r = 0.18
    bowl = [(0, 0), (0.1, 0), (0.105, 0.05), (0.1, 0.14), (0.135, 0.27), (r - 0.004, rim - 0.04), (r, rim - 0.02), (r - 0.01, rim), (0.125, rim), (0.11, rim - 0.1), (0.05, rim - 0.18), (0, rim - 0.19)]
    ring = [(0.12, rim), (r + 0.004, rim), (r + 0.006, rim + 0.014), (r - 0.004, rim + 0.022), (0.125, rim + 0.022), (0.12, rim)]
    back = -d / 2
    # The lid is open and leans against the cistern
    lid = turned([(0, 0), (r - 0.01, 0), (r, 0.008), (r - 0.008, 0.016), (0, 0.016)], (0, 0, 0), "lacquer", 40, 1.12)
    lid.apply_transform(trimesh.transformations.rotation_matrix(math.radians(-96), [1, 0, 0]))
    lid.apply_translation((0, rim + 0.21, back + 0.205))
    return [
        turned(bowl, seat, "ceramic", 40, squash),
        turned(ring, seat, "lacquer", 40, squash),
        turned([(0, 0), (0.108, 0)][::-1], (0, rim - 0.12, 0.09), "water", 32, squash),
        rounded_box((0.2, rim - 0.02, 0.26), (0, (rim - 0.02) / 2, back + 0.15), "ceramic", 0.03, 3),
        rounded_box((w - 0.06, h - rim - 0.03, 0.17), (0, rim + (h - rim - 0.03) / 2, back + 0.09), "ceramic", 0.025, 3),
        rounded_box((w - 0.04, 0.032, 0.185), (0, h - 0.018, back + 0.0935), "ceramic", 0.012, 2),
        cylinder(0.022, 0.008, (0, h + 0.001, back + 0.09), "chrome"),
        lid,
    ]


def _washbasin(size: Size) -> List[Mesh]:
    w, h, d = size
    top = 0.84
    z = d / 2
    basin = [(0, 0.02), (0.09, 0.02), (0.17, 0.05), (0.185, 0.12), (0.19, 0.125), (0.197, 0.12), (0.18, 0.045), (0.1, 0), (0, 0)][::-1]
    parts = [
        rounded_box((w, 0.5, d - 0.03), (0, top - 0.28, -0.015), "oak", 0.005),
        *_panels(w - 0.02, 0.48, 0, top - 0.28, z - 0.022, 1, 2, "oak"),
        rounded_box((w, 0.025, d), (0, top - 0.0125, 0), "stone", 0.004),
        turned(basin, (0, top, 0.03), "ceramic", 40, 0.85),
        cylinder(0.02, 0.004, (0, top + 0.023, 0.03), "chrome"),
        cylinder(0.02, 0.015, (0, top + 0.0075, -0.175), "chrome"),
        *tube([(0, top, -0.175), (0, top + 0.2, -0.175), (0, top + 0.2, -0.04), (0, top + 0.17, -0.03)], 0.011, "chrome"),
        # Mirror with a thin frame
        rounded_box((w - 0.08, 0.76, 0.02), (0, 1.55, -d / 2 + 0.012), "black_metal", 0.004),
        rounded_box((w - 0.1, 0.74, 0.004), (0, 1.55, -d / 2 + 0.024), "mirror", 0.001),
    ]
    for y in (top - 0.4, top - 0.16):
        parts += _bar_handle(0, y, z - 0.014, 0.2, False)
    return parts


def _shower(size: Size) -> List[Mesh]:
    w, h, d = size
    x, z = w / 2, d / 2
    pole_x, pole_z = -0.2, -z + 0.05
    parts = [
        rounded_box((w, 0.05, d), (0, 0.025, 0), "ceramic", 0.012, 2),
        cylinder(0.045, 0.004, (0, 0.051, 0), "chrome"),
        rounded_box((0.008, h - 0.15, d - 0.04), (x - 0.012, 0.05 + (h - 0.15) / 2, 0), "glass", 0.001),
        rounded_box((w * 0.52, h - 0.15, 0.008), (x - w * 0.26 - 0.01, 0.05 + (h - 0.15) / 2, z - 0.012), "glass", 0.001),
        *tube([(pole_x, 0.95, pole_z), (pole_x, h - 0.06, pole_z), (pole_x, h - 0.06, pole_z + 0.3), (pole_x, h - 0.1, pole_z + 0.3)], 0.011, "chrome"),
        cylinder(0.12, 0.012, (pole_x, h - 0.106, pole_z + 0.3), "chrome", 0.004, 36),
        rounded_box((0.26, 0.045, 0.05), (pole_x, 1.05, pole_z), "chrome", 0.018, 3),
        *_bar_handle(x - w * 0.52 + 0.05, 1.05, z - 0.009, 0.3, True, "chrome"),
    ]
    parts += tube([(x - 0.012, h - 0.09, -z + 0.02), (x - 0.012, h - 0.09, z - 0.012), (x - w * 0.52, h - 0.09, z - 0.012)], 0.009, "chrome")
    return parts


def _bathtub(size: Size) -> List[Mesh]:
    w, h, d = size
    # Rounded rectangles stacked from the foot, over the rim and down inside
    rings = [
        (w / 2 - 0.1, d / 2 - 0.08, 0.0), (w / 2 - 0.06, d / 2 - 0.05, 0.06), (w / 2 - 0.02, d / 2 - 0.02, h - 0.05),
        (w / 2, d / 2, h - 0.025), (w / 2 - 0.002, d / 2 - 0.002, h - 0.005), (w / 2 - 0.02, d / 2 - 0.02, h),
        (w / 2 - 0.05, d / 2 - 0.05, h - 0.004), (w / 2 - 0.065, d / 2 - 0.065, h - 0.03),
        (w / 2 - 0.12, d / 2 - 0.1, 0.2), (w / 2 - 0.2, d / 2 - 0.17, 0.14), (0.0, 0.0, 0.13),
    ]
    return [
        furniture_shapes.lofted(rings, (0, 0, 0), "ceramic"),
        cylinder(0.025, 0.004, (w / 2 - 0.35, 0.142, 0), "chrome"),
        *tube([(-w / 2 + 0.03, h - 0.01, 0.0), (-w / 2 + 0.03, h + 0.12, 0.0), (-w / 2 + 0.17, h + 0.12, 0.0), (-w / 2 + 0.17, h + 0.09, 0.0)], 0.013, "chrome"),
        *[cylinder(0.02, 0.04, (-w / 2 + 0.03, h + 0.015, s * 0.09), "chrome") for s in (-1, 1)],
    ]


def _ceiling_light(size: Size) -> List[Mesh]:
    r, h = size[0] / 2, size[1]
    return [
        cylinder(r * 0.98, 0.02, (0, h - 0.01, 0), "black_metal", 0.004, 40),
        turned([(0, 0), (r * 0.6, 0.008), (r * 0.9, 0.035), (r * 0.94, h - 0.02), (0, h - 0.02)], (0, 0, 0), "lamp", 40),
    ]


def _ceiling_fan(size: Size) -> List[Mesh]:
    r, h = size[0] / 2, size[1]
    hub = 0.09
    parts = [
        cylinder(0.06, 0.04, (0, h - 0.02, 0), "black_metal"),
        cylinder(0.012, h - 0.12, (0, 0.1 + (h - 0.12) / 2, 0), "black_metal"),
        turned([(0, 0.02), (0.05, 0.022), (hub, 0.05), (hub, 0.1), (0.05, 0.13), (0, 0.13)], (0, 0, 0), "black_metal", 32),
        turned([(0, 0), (0.05, 0.006), (0.066, 0.025), (0, 0.03)], (0, 0, 0), "lamp", 28),
    ]
    for i in range(3):
        blade = rounded_box((r - hub + 0.01, 0.008, 0.13), ((r + hub - 0.01) / 2, 0, 0), "walnut", 0.003, 1, (10, 0, 0))
        blade.apply_transform(trimesh.transformations.rotation_matrix(2 * math.pi / 3 * i, [0, 1, 0]))
        blade.apply_translation((0, 0.075, 0))
        parts.append(blade)
    return parts


def _plant(size: Size) -> List[Mesh]:
    w, h, _ = size
    pot = [(0, 0), (0.105, 0), (0.14, 0.27), (0.143, 0.285), (0.13, 0.285), (0.125, 0.25), (0, 0.25)]
    parts = [turned(pot, (0, 0, 0), "clay", 32), turned([(0.127, 0), (0, 0.006)], (0, 0.252, 0), "soil", 24)]
    golden = math.pi * (3 - math.sqrt(5))
    count = 22
    for i in range(count):
        t = i / (count - 1)
        heading = i * golden
        root = (0.025 * math.cos(heading), 0.26 + 0.3 * t, 0.025 * math.sin(heading))
        rise = math.radians(28 + 52 * t)
        length = min(0.34, (w / 2 - 0.03) / math.cos(rise * 0.6))
        parts.append(leaf(root, heading, length, 0.085, rise, 0.42 * (1 - t) + 0.05, "leaf" if i % 3 else "leaf_light"))
    parts.append(cylinder(0.012, 0.32, (0, 0.41, 0), "leaf"))
    # Tall enough to match its listed height, without stretching the pot
    top = max(float(p.bounds[1][1]) for p in parts)
    return parts[:2] + [stretched(p, 0.26, (h - 0.26) / (top - 0.26)) for p in parts[2:]]


def _rug(size: Size) -> List[Mesh]:
    w, h, d = size
    return [
        rounded_box((w, h * 0.6, d), (0, h * 0.3, 0), "rug_border", 0.004),
        rounded_box((w - 0.16, h * 0.6, d - 0.16), (0, h * 0.5, 0), "rug", 0.004),
        rounded_box((w - 0.36, h * 0.5, d - 0.36), (0, h * 0.62, 0), "rug_border", 0.003),
        rounded_box((w - 0.4, h * 0.5, d - 0.4), (0, h * 0.67, 0), "rug", 0.003),
    ]


BUILDERS: Dict[str, Callable[[Size], Sequence[Mesh]]] = {
    "single_bed": _bed, "double_bed": _bed, "bed": _bed,
    "wardrobe": _wardrobe, "nightstand": _nightstand, "desk": _desk, "bookshelf": _bookshelf,
    "chair": lambda s: _chair(s, "black_metal"), "dining_chair": lambda s: _chair(s, "oak"),
    "sofa": lambda s: _seating(s, 3), "armchair": lambda s: _seating(s, 1),
    "coffee_table": _coffee_table, "tv_unit": _tv_unit, "dining_table": _dining_table,
    "kitchen_counter": _counter, "stove": _stove, "refrigerator": _refrigerator,
    "toilet": _toilet, "washbasin": _washbasin, "shower": _shower, "bathtub": _bathtub,
    "ceiling_light": _ceiling_light, "ceiling_fan": _ceiling_fan, "plant": _plant, "rug": _rug,
}


@lru_cache(maxsize=None)
def _parts(kind: str) -> Tuple[Mesh, ...]:
    w, h, d = FURNITURE_DIMENSIONS[kind]
    return tuple(join(BUILDERS[kind]((w, h, d))))


def build_furniture_parts(kind: str) -> List[trimesh.Trimesh]:
    """The model as one mesh per material. The meshes are shared: copy them before changing them."""
    return list(_parts(kind))


def ensure_furniture_glb(kind: str) -> Path:
    """The model as a file, rebuilt when the code that makes it is newer."""
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    out = ASSETS_DIR / f"{kind}.glb"
    newest = max(Path(f).stat().st_mtime for f in (__file__, furniture_shapes.__file__))
    if out.exists() and out.stat().st_mtime >= newest:
        return out
    scene = trimesh.Scene()
    for m in build_furniture_parts(kind):
        name = f"{kind}_{m.visual.material.name.removeprefix('furniture_')}"
        scene.add_geometry(m, node_name=name, geom_name=name)
    data = scene.export(file_type="glb", include_normals=True)
    # Written next to it and swapped in, so a request never reads half a file
    tmp = out.with_suffix(".tmp")
    tmp.write_bytes(data)
    tmp.replace(out)
    return out


def ensure_all_furniture_glbs() -> None:
    for kind in FURNITURE_DIMENSIONS:
        ensure_furniture_glb(kind)
