"""Turning plan outlines into triangle meshes. Scene axes: x right, y up, z down the drawing."""
import math
from typing import Any, Callable, Dict, List, Sequence, Tuple

import mapbox_earcut as earcut
import numpy as np
from shapely.geometry import LineString, MultiPolygon, Polygon
from shapely.ops import unary_union

Mesh = Dict[str, List]


def triangulate(poly: Polygon) -> Tuple[List[Tuple[float, float]], List[int]]:
    """Triangulate a 2D Shapely polygon (supporting holes) using mapbox_earcut."""
    if poly.is_empty:
        return [], []
    ext = list(poly.exterior.coords[:-1])
    if len(ext) < 3:
        return [], []

    pts: List[Tuple[float, float]] = [(float(x), float(y)) for x, y in ext]
    ring_ends: List[int] = [len(pts)]

    for interior in poly.interiors:
        iring = list(interior.coords[:-1])
        if len(iring) >= 3:
            pts.extend((float(x), float(y)) for x, y in iring)
            ring_ends.append(len(pts))

    verts_2d = np.array(pts, dtype=np.float64)
    rings = np.array(ring_ends, dtype=np.uint32)
    indices = earcut.triangulate_float64(verts_2d, rings)
    return pts, [int(i) for i in indices]


def extrude(
    poly: Polygon, y_bottom: float, y_top: float
) -> Tuple[List[float], List[int]]:
    """
    Extrude a 2D polygon (in XZ coordinates) from y_bottom to y_top with crisp
    face-separated vertices so 90-degree architectural corners shade cleanly.
    """
    if poly.is_empty or y_top <= y_bottom + 1e-4:
        return [], []
    if not poly.is_valid:
        poly = poly.buffer(0)
    if poly.is_empty or not isinstance(poly, Polygon):
        return [], []

    pts_2d, cap_idx = triangulate(poly)
    if not pts_2d or len(cap_idx) < 3:
        return [], []

    verts: List[float] = []
    indices: List[int] = []

    def add_tri(p0: Tuple[float, float, float], p1: Tuple[float, float, float], p2: Tuple[float, float, float]):
        base = len(verts) // 3
        verts.extend([p0[0], p0[1], p0[2], p1[0], p1[1], p1[2], p2[0], p2[1], p2[2]])
        indices.extend([base, base + 1, base + 2])

    # Top & Bottom caps (ensure upward normal for top, downward for bottom)
    for k in range(0, len(cap_idx), 3):
        a = pts_2d[cap_idx[k]]
        b = pts_2d[cap_idx[k + 1]]
        c = pts_2d[cap_idx[k + 2]]
        # 2D signed area in XZ: (b.x-a.x)*(c.z-a.z) - (b.z-a.z)*(c.x-a.x)
        # In Three.js Y-up, cross((b-a), (c-a)).y = -(b.x-a.x)*(c.z-a.z) + (b.z-a.z)*(c.x-a.x)
        cross_y = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        if cross_y < 0:
            # Upward normal (+Y)
            add_tri((a[0], y_top, a[1]), (b[0], y_top, b[1]), (c[0], y_top, c[1]))
            add_tri((a[0], y_bottom, a[1]), (c[0], y_bottom, c[1]), (b[0], y_bottom, b[1]))
        else:
            add_tri((a[0], y_top, a[1]), (c[0], y_top, c[1]), (b[0], y_top, b[1]))
            add_tri((a[0], y_bottom, a[1]), (b[0], y_bottom, b[1]), (c[0], y_bottom, c[1]))

    # Side walls for exterior ring (CCW in 2D -> outward normal) & interior holes
    rings_with_orient = [(list(poly.exterior.coords), True)] + [
        (list(r.coords), False) for r in poly.interiors
    ]
    for ring_coords, is_ext in rings_with_orient:
        # Compute signed area in 2D to orient side normals outward
        signed_area = 0.0
        for i in range(len(ring_coords) - 1):
            x0, z0 = ring_coords[i]
            x1, z1 = ring_coords[i + 1]
            signed_area += x0 * z1 - x1 * z0

        for i in range(len(ring_coords) - 1):
            x0, z0 = ring_coords[i]
            x1, z1 = ring_coords[i + 1]
            if math.hypot(x1 - x0, z1 - z0) < 1e-5:
                continue
            b0 = (float(x0), y_bottom, float(z0))
            b1 = (float(x1), y_bottom, float(z1))
            t0 = (float(x0), y_top, float(z0))
            t1 = (float(x1), y_top, float(z1))
            # A hole's faces look into the hole, i.e. the opposite way to an outer ring
            if (signed_area >= 0) == is_ext:
                # CCW in (x,z) => outward normal in Three.js is (dz, 0, -dx)
                add_tri(b0, t1, b1)
                add_tri(b0, t0, t1)
            else:
                add_tri(b0, b1, t1)
                add_tri(b0, t1, t0)

    return verts, indices


def span_polygon(
    x1: float,
    z1: float,
    x2: float,
    z2: float,
    thickness: float,
    ext_start: float,
    ext_end: float,
) -> Polygon | None:
    dx = x2 - x1
    dz = z2 - z1
    L = math.hypot(dx, dz)
    if L < 0.02:
        return None
    ux, uz = dx / L, dz / L
    p1 = (x1 - ux * ext_start, z1 - uz * ext_start)
    p2 = (x2 + ux * ext_end, z2 + uz * ext_end)
    poly = LineString([p1, p2]).buffer(thickness * 0.5, cap_style=2, join_style=2)
    if isinstance(poly, Polygon) and not poly.is_empty:
        return poly
    return None


def emit_meshes(
    geom: Any,
    y_bottom: float,
    y_top: float,
    prefix: str,
    floor_idx: int,
    is_exterior: bool,
    kind: str,
    out_list: List[Dict[str, Any]],
):
    if geom is None or geom.is_empty:
        return
    polys = (
        list(geom.geoms)
        if isinstance(geom, MultiPolygon)
        else [geom]
        if isinstance(geom, Polygon)
        else []
    )
    for idx, p in enumerate(polys):
        if p.area < 1e-4:
            continue
        verts, indices = extrude(p, y_bottom, y_top)
        if verts and indices:
            out_list.append({
                "id": f"{prefix}_{idx}",
                "floor": floor_idx,
                "is_exterior": is_exterior,
                "kind": kind,
                "vertices": [round(v, 4) for v in verts],
                "indices": indices,
            })


def filled_outline(parts: List[Polygon]) -> Any:
    if not parts:
        return Polygon()
    merged = unary_union([p.buffer(0) for p in parts])
    polys = list(merged.geoms) if isinstance(merged, MultiPolygon) else [merged] if isinstance(merged, Polygon) else []
    return unary_union([Polygon(p.exterior) for p in polys if p.area > 0.05])


def solid_mesh(geom: Any, y0: float, y1: float) -> Dict[str, Any] | None:
    """Extrude a (multi)polygon into a single vertices/indices mesh."""
    parts: List[Dict[str, Any]] = []
    emit_meshes(geom, y0, y1, "solid", 0, True, "solid", parts)
    if not parts:
        return None
    vertices: List[float] = []
    indices: List[int] = []
    for part in parts:
        base = len(vertices) // 3
        vertices.extend(part["vertices"])
        indices.extend(i + base for i in part["indices"])
    return {"vertices": vertices, "indices": indices}


def triangulate_region(geom: Any) -> Tuple[List[Tuple[float, float]], List[int]]:
    """Triangulate a polygon that may have been cut into several parts."""
    points: List[Tuple[float, float]] = []
    indices: List[int] = []
    for part in getattr(geom, "geoms", [geom]):
        if isinstance(part, Polygon) and part.area > 1e-4:
            pts, idx = triangulate(part)
            indices.extend(i + len(points) for i in idx)
            points.extend(pts)
    return points, indices


def polygons(geom: Any) -> List[Polygon]:
    """The polygons in any shapely geometry."""
    if geom is None or geom.is_empty:
        return []
    if isinstance(geom, Polygon):
        return [geom]
    return [p for g in getattr(geom, "geoms", []) for p in polygons(g)]


def merge(parts: Sequence[Mesh]) -> Mesh:
    """Several meshes as one."""
    vertices: List[float] = []
    indices: List[int] = []
    for part in parts:
        base = len(vertices) // 3
        vertices.extend(part["vertices"])
        indices.extend(i + base for i in part["indices"])
    return {"vertices": vertices, "indices": indices}


def prism(geom: Any, bottom: Callable[[float, float], float], top: Callable[[float, float], float]) -> Mesh:
    """A solid over an outline whose underside and top follow given (planar) heights."""
    parts = []
    for poly in polygons(geom):
        v, i = extrude(poly, 0.0, 1.0)
        for k in range(0, len(v), 3):
            v[k + 1] = (bottom if v[k + 1] < 0.5 else top)(v[k], v[k + 2])
        parts.append({"vertices": [round(c, 4) for c in v], "indices": i})
    return merge(parts)


_BOX_FACES = [0, 2, 1, 0, 3, 2, 4, 5, 6, 4, 6, 7, 0, 1, 5, 0, 5, 4, 1, 2, 6, 1, 6, 5, 2, 3, 7, 2, 7, 6, 3, 0, 4, 3, 4, 7]


def beam(p: Sequence[float], q: Sequence[float], width: float, depth: float | None = None) -> Mesh:
    """A straight bar with a rectangular section between two points."""
    a, b = np.asarray(p, dtype=float), np.asarray(q, dtype=float)
    axis = b - a
    axis /= np.linalg.norm(axis) or 1.0
    side = np.cross([0.0, 1.0, 0.0], axis)
    side = np.array([1.0, 0.0, 0.0]) if np.linalg.norm(side) < 1e-6 else side / np.linalg.norm(side)
    up = np.cross(axis, side)
    side, up = side * width / 2, up * (depth or width) / 2
    ring = [-side - up, side - up, side + up, -side + up]
    corners = [end + r for end in (a, b) for r in ring]
    return {"vertices": [round(float(c), 4) for v in corners for c in v], "indices": list(_BOX_FACES)}


def linear_color(rgba: Sequence[int]) -> List[float]:
    """Screen colour (0-255) as the linear light values that glTF materials are defined in."""
    rgb = [c / 255.0 for c in rgba[:3]]
    return [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb] + [rgba[3] / 255.0]
