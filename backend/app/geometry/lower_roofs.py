"""
Roofs over the parts of a storey that the storey above does not cover, such as a garage beside a
two-storey house. They lean against the wall above, unless a door opens onto them (a terrace).
"""
import math
from typing import Any, Dict, List, Optional, Tuple

from shapely.geometry import LineString, Point, Polygon

from app.geometry.mesh import polygons, prism, solid_mesh
from app.geometry.roof import build_pitched_roof

OVERHANG = 0.3
SHEET = 0.14
FLAT_COVER = 0.08
MIN_WIDTH = 0.7
MIN_SLOPE = math.radians(4)


def _shared_edge(piece: Polygon, above: Any) -> Optional[Tuple[Tuple[float, float], Tuple[float, float]]]:
    """The longest straight stretch where the piece meets the storey above, and its outward normal."""
    ring = list(piece.exterior.simplify(0.02).coords)
    best = None
    for a, b in zip(ring, ring[1:]):
        length = math.dist(a, b)
        middle = LineString([a, b]).interpolate(0.5, normalized=True)
        if length > 0.6 and middle.distance(above) < 0.12 and (best is None or length > best[0]):
            best = (length, a, b)
    if best is None:
        return None
    length, a, b = best
    n = (-(b[1] - a[1]) / length, (b[0] - a[0]) / length)
    inside = Point((a[0] + b[0]) / 2 + n[0] * 0.05, (a[1] + b[1]) / 2 + n[1] * 0.05)
    return a, n if piece.contains(inside) else (-n[0], -n[1])


def lower_roofs(
    exposed: Any, above: Any, floor: int, y: float, wall_height: float, roof_type: str, pitch_deg: float,
    doors: List[Any], windows: List[Tuple[Any, float]],
) -> Tuple[List[Dict[str, Any]], List[List[Tuple[float, float]]]]:
    """
    Roofs at level `y` over `exposed`, next to the storey `above`. `doors` and `windows` are the
    outlines of that storey's openings, windows with their sill height. Also returns the free edges
    of terraces, which need a railing.
    """
    out: List[Dict[str, Any]] = []
    edges: List[List[Tuple[float, float]]] = []
    # Strips narrower than a person come from walls that do not line up exactly
    opened = exposed.buffer(-MIN_WIDTH / 2, join_style=2).buffer(MIN_WIDTH / 2, join_style=2).intersection(exposed)
    for k, piece in enumerate(p for p in polygons(opened) if p.area > 1.0):
        entry: Dict[str, Any] = {"id": f"lower_roof_f{floor}_{k}", "floor": floor, "terrace": False, "gables": None}
        near = piece.buffer(0.25)
        if any(near.intersects(d) for d in doors):
            mesh = solid_mesh(piece, y, y + 0.02)
            entry.update(mesh or {}, terrace=True, surface_area_sqm=round(piece.area, 2))
            free = piece.exterior.difference(above.buffer(0.2))
            lines = [free] if isinstance(free, LineString) else list(getattr(free, "geoms", []))
            edges += [list(line.simplify(0.02).coords) for line in lines if line.length > 0.3]
            out.append(entry)
            continue

        shared = _shared_edge(piece, above) if roof_type != "flat" else None
        slope = None
        if shared:
            origin, n = shared
            reach = max((p[0] - origin[0]) * n[0] + (p[1] - origin[1]) * n[1] for p in piece.exterior.coords)
            # Stay below the windows of the wall it leans on
            limit = min([0.8 * wall_height] + [sill - 0.05 for w, sill in windows if near.intersects(w)])
            rise = min(math.tan(math.radians(pitch_deg)) * reach, limit)
            if reach > 0.3 and math.atan2(rise, reach) >= MIN_SLOPE:
                slope = (origin, n, reach, rise)
        if slope:
            origin, n, reach, rise = slope

            def height(x: float, z: float) -> float:
                return y + rise * (1 - ((x - origin[0]) * n[0] + (z - origin[1]) * n[1]) / reach)

            sheet = piece.buffer(OVERHANG, join_style=2).difference(above.buffer(0.01, join_style=2))
            entry.update(prism(sheet, lambda x, z: height(x, z), lambda x, z: height(x, z) + SHEET))
            entry["gables"] = prism(piece, lambda x, z: y, lambda x, z: max(y + 0.001, height(x, z)))
            entry["surface_area_sqm"] = round(sheet.area * math.hypot(1, rise / reach), 2)
        elif roof_type != "flat" and not shared and (pitched := build_pitched_roof(piece, y, roof_type, pitch_deg)):
            entry.update({key: pitched[key] for key in ("vertices", "indices", "surface_area_sqm")}, gables=pitched.get("gables"))
        else:
            sheet = piece.buffer(OVERHANG, join_style=2).difference(above.buffer(0.01, join_style=2))
            entry.update(solid_mesh(sheet, y, y + FLAT_COVER) or {}, surface_area_sqm=round(sheet.area, 2))
        if entry.get("vertices"):
            out.append(entry)
    return out, edges


