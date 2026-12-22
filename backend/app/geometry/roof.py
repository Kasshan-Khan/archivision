"""
Pitched roofs (gable / hip) over an arbitrary building footprint.

Method: rectilinear footprints are covered by their largest inscribed rectangles and each
rectangle gets its own gable or hip roof at the same pitch. Where wings overlap, the higher
surface is the visible one, which produces the usual valleys of an L- or T-shaped house.
Convex non-rectangular footprints get a hip roof with one plane per wall. Anything else
(concave with angled walls) falls back to a flat roof, and the caller is told so.
"""
import math
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np
from shapely.geometry import MultiPolygon, Polygon, box
from shapely.geometry.polygon import orient
from shapely.ops import unary_union

Pt = Tuple[float, float]
OVERHANG = 0.4
SHEET = 0.14
MIN_WING = 1.2


def _clip_halfplane(poly: List[Pt], a: float, b: float, c: float) -> List[Pt]:
    """Part of a convex polygon where a*x + b*z + c >= 0."""
    out: List[Pt] = []
    for i, p in enumerate(poly):
        q = poly[(i + 1) % len(poly)]
        dp, dq = a * p[0] + b * p[1] + c, a * q[0] + b * q[1] + c
        if dp >= -1e-9:
            out.append(p)
        if (dp > 1e-9 and dq < -1e-9) or (dp < -1e-9 and dq > 1e-9):
            t = dp / (dp - dq)
            out.append((p[0] + t * (q[0] - p[0]), p[1] + t * (q[1] - p[1])))
    return out


def _edge_planes(ring: List[Pt]) -> List[Tuple[float, float, float]]:
    """Inward distance functions (a, b, c) for each edge of a CCW convex ring."""
    planes = []
    for i, p in enumerate(ring):
        q = ring[(i + 1) % len(ring)]
        length = math.hypot(q[0] - p[0], q[1] - p[1])
        if length < 1e-6:
            continue
        a, b = -(q[1] - p[1]) / length, (q[0] - p[0]) / length
        planes.append((a, b, -(a * p[0] + b * p[1])))
    return planes


class _MeshBuilder:
    def __init__(self) -> None:
        self.vertices: List[float] = []
        self.indices: List[int] = []

    def tri(self, *pts: Tuple[float, float, float]) -> None:
        base = len(self.vertices) // 3
        for p in pts:
            self.vertices.extend(round(v, 4) for v in p)
        self.indices.extend([base, base + 1, base + 2])

    def sheet(self, ring: List[Pt], height: Callable[[float, float], float], thickness: float) -> None:
        """A convex plan polygon lifted onto a plane, closed below and at the sides."""
        # CCW in (x, z) has a downward normal in a Y-up right-handed system
        ring = [(float(x), float(z)) for x, z in orient(Polygon(ring)).exterior.coords[:-1]]
        low = [(x, height(x, z), z) for x, z in ring]
        top = [(x, y + thickness, z) for x, y, z in low]
        n = len(ring)
        for i in range(1, n - 1):
            self.tri(top[0], top[i + 1], top[i])
            self.tri(low[0], low[i], low[i + 1])
        for i in range(n):
            j = (i + 1) % n
            self.tri(low[i], top[j], low[j])
            self.tri(low[i], top[i], top[j])

    def mesh(self) -> Dict[str, Any]:
        return {"vertices": self.vertices, "indices": self.indices}


def _clustered(values: List[float], tol: float = 0.12) -> List[float]:
    out: List[List[float]] = []
    for v in sorted(values):
        if out and v - out[-1][-1] <= tol:
            out[-1].append(v)
        else:
            out.append([v])
    return [sum(c) / len(c) for c in out]


def _is_rectilinear(poly: Polygon) -> bool:
    pts = list(poly.exterior.coords)
    skewed = 0.0
    for (x0, z0), (x1, z1) in zip(pts, pts[1:]):
        dx, dz = abs(x1 - x0), abs(z1 - z0)
        if min(dx, dz) > 0.04 * max(dx, dz) + 0.05:
            skewed += math.hypot(dx, dz)
    return skewed < 0.02 * poly.length


def covering_rectangles(poly: Polygon) -> List[Tuple[float, float, float, float]]:
    """Few large rectangles (x0, z0, x1, z1) that together cover a rectilinear polygon."""
    xs = _clustered([p[0] for p in poly.exterior.coords])
    zs = _clustered([p[1] for p in poly.exterior.coords])
    if len(xs) > 24 or len(zs) > 24 or len(xs) < 2 or len(zs) < 2:
        return []
    inside = np.zeros((len(xs) - 1, len(zs) - 1), dtype=bool)
    grown = poly.buffer(0.02)
    for i in range(len(xs) - 1):
        for j in range(len(zs) - 1):
            cell = box(xs[i], zs[j], xs[i + 1], zs[j + 1])
            inside[i, j] = grown.intersection(cell).area > 0.6 * cell.area
    candidates = []
    for i0 in range(inside.shape[0]):
        for j0 in range(inside.shape[1]):
            j_end = inside.shape[1]
            for i1 in range(i0, inside.shape[0]):
                run = j0
                while run < j_end and inside[i1, run]:
                    run += 1
                j_end = run
                if j_end == j0:
                    break
                x0, z0, x1, z1 = xs[i0], zs[j0], xs[i1 + 1], zs[j_end]
                if min(x1 - x0, z1 - z0) >= MIN_WING:
                    candidates.append(box(x0, z0, x1, z1))
    chosen: List[Polygon] = []
    remaining = poly
    # Prefer the rectangle covering the most uncovered area, then the larger one
    while remaining.area > 0.01 * poly.area and candidates:
        best = max(candidates, key=lambda c: (round(c.intersection(remaining).area, 3), c.area))
        if best.intersection(remaining).area < 0.005 * poly.area:
            break
        chosen.append(best)
        remaining = remaining.difference(best)
    if remaining.area > 0.03 * poly.area:
        return []
    return [c.bounds for c in chosen]


def _hip(builder: _MeshBuilder, ring: List[Pt], slope: float, base_y: float) -> float:
    planes = _edge_planes(ring)
    peak = base_y
    for i, (a, b, c) in enumerate(planes):
        face = list(ring)
        for j, (a2, b2, c2) in enumerate(planes):
            if i != j and len(face) >= 3:
                face = _clip_halfplane(face, a2 - a, b2 - b, c2 - c)
        if len(face) < 3 or Polygon(face).area < 1e-4:
            continue
        height = lambda x, z, a=a, b=b, c=c: base_y + slope * (a * x + b * z + c - OVERHANG)
        builder.sheet(face, height, SHEET)
        peak = max(peak, *(height(x, z) + SHEET for x, z in face))
    return peak


def _gable(
    builder: _MeshBuilder, ends: _MeshBuilder, rect: Tuple[float, float, float, float],
    slope: float, base_y: float, wall_t: float,
) -> float:
    x0, z0, x1, z1 = rect
    along_x = (x1 - x0) >= (z1 - z0)
    if along_x:
        mid, half = (z0 + z1) / 2, (z1 - z0) / 2
        halves = [[(x0, z0), (x1, z0), (x1, mid), (x0, mid)], [(x0, mid), (x1, mid), (x1, z1), (x0, z1)]]
        height = lambda x, z: base_y + slope * (half - abs(z - mid) - OVERHANG)
    else:
        mid, half = (x0 + x1) / 2, (x1 - x0) / 2
        halves = [[(x0, z0), (mid, z0), (mid, z1), (x0, z1)], [(mid, z0), (x1, z0), (x1, z1), (mid, z1)]]
        height = lambda x, z: base_y + slope * (half - abs(x - mid) - OVERHANG)
    for h in halves:
        builder.sheet(h, height, SHEET)

    # Triangular gable walls at the wall line, closing both ends below the roof sheet
    ridge = base_y + slope * (half - OVERHANG)
    span = half - OVERHANG
    for a0 in ((x0, z0)[0 if along_x else 1] + OVERHANG, (x1, z1)[0 if along_x else 1] - OVERHANG - wall_t):
        a1 = a0 + wall_t
        def at(a: float, s: float, y: float) -> Tuple[float, float, float]:
            return (a, y, mid + s) if along_x else (mid + s, y, a)
        front = [at(a0, -span, base_y), at(a0, span, base_y), at(a0, 0, ridge)]
        back = [at(a1, -span, base_y), at(a1, span, base_y), at(a1, 0, ridge)]
        faces = [(front[0], front[1], front[2]), (back[0], back[2], back[1])]
        for i in range(3):
            j = (i + 1) % 3
            faces.append((front[i], back[i], back[j]))
            faces.append((front[i], back[j], front[j]))
        for f in faces:
            ends.tri(*(f if along_x else (f[0], f[2], f[1])))
    return ridge + SHEET


def build_pitched_roof(
    footprint: Any, base_y: float, kind: str, pitch_deg: float, wall_thickness: float = 0.2
) -> Optional[Dict[str, Any]]:
    """
    Returns {"type", "vertices", "indices", "gables", "peak_y", "surface_area_sqm"} or None when the
    footprint is not supported. `footprint` is the outline of the walls (scene coordinates).
    """
    slope = math.tan(math.radians(pitch_deg))
    polys = list(footprint.geoms) if isinstance(footprint, MultiPolygon) else [footprint]
    sheets, ends = _MeshBuilder(), _MeshBuilder()
    peak, plan_area, built = base_y, 0.0, set()
    for poly in polys:
        if poly.area < MIN_WING**2:
            continue
        # Drop wall-thickness jogs before looking for the overall shape
        clean = poly.buffer(-0.25, join_style=2).buffer(0.25, join_style=2).simplify(0.08)
        if isinstance(clean, MultiPolygon):
            clean = max(clean.geoms, key=lambda g: g.area)
        clean = Polygon(clean.exterior)
        if clean.is_empty:
            return None
        rects = covering_rectangles(clean) if _is_rectilinear(clean) else []
        if rects:
            grown = [(x0 - OVERHANG, z0 - OVERHANG, x1 + OVERHANG, z1 + OVERHANG) for x0, z0, x1, z1 in rects]
            plan_area += unary_union([box(*r) for r in grown]).area
            for r in grown:
                if kind == "gable":
                    peak = max(peak, _gable(sheets, ends, r, slope, base_y, wall_thickness))
                else:
                    ring = list(orient(box(*r)).exterior.coords[:-1])
                    peak = max(peak, _hip(sheets, ring, slope, base_y))
            built.add(kind)
            continue
        if clean.convex_hull.area - clean.area > 0.02 * clean.area:
            return None
        outline = orient(clean.convex_hull.buffer(OVERHANG, join_style=2))
        plan_area += outline.area
        peak = max(peak, _hip(sheets, list(outline.exterior.coords[:-1]), slope, base_y))
        built.add("hip")
    if not sheets.indices:
        return None
    return {
        "type": "gable" if "gable" in built else "hip",
        **sheets.mesh(),
        "gables": ends.mesh() if ends.indices else None,
        "peak_y": round(peak, 3),
        # Every plane has the same pitch, so sloped area = plan area / cos(pitch)
        "surface_area_sqm": round(plan_area / math.cos(math.radians(pitch_deg)), 2),
    }
