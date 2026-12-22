import math
from typing import List, Optional, Tuple
import numpy as np
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import polygonize, unary_union

from app.processors.base import VectorText
from app.recognition.ocr_extractor import (
    infer_room_type,
    is_likely_room_label,
    normalize_room_label,
    parse_dimension_pair_meters,
    parse_single_dimension_meters,
)
from app.schemas.iar import IARModel, RoomPolygon, WallSegment


def _extend_line(p1: Tuple[float, float], p2: Tuple[float, float], ext: float) -> LineString:
    dx = p2[0] - p1[0]
    dy = p2[1] - p1[1]
    L = math.hypot(dx, dy)
    if L < 1e-6:
        return LineString([p1, p2])
    ux, uy = dx / L, dy / L
    return LineString([
        (p1[0] - ux * ext, p1[1] - uy * ext),
        (p2[0] + ux * ext, p2[1] + uy * ext),
    ])


def _bridge_open_room_boundaries(walls: List[WallSegment]) -> List[LineString]:
    """
    For room segmentation only:
    1. Bridge collinear wall endpoints facing each other across doors, archways, and garage doors (up to 5.6m).
    2. Extend degree-1 (unconnected) wall endpoints forward along their wall ray (up to 2.2m)
       if they intersect another wall, closing archway stubs.
    """
    base_lines = [LineString([w.start, w.end]) for w in walls]
    bridges: List[LineString] = []

    # Identify endpoints that are NOT already touching another wall
    endpoints: List[Tuple[int, int, Tuple[float, float], Tuple[float, float]]] = []
    for idx, w in enumerate(walls):
        dx = w.end[0] - w.start[0]
        dy = w.end[1] - w.start[1]
        L = math.hypot(dx, dy)
        if L < 0.2:
            continue
        ux, uy = dx / L, dy / L
        for end_idx, pt, out_dir in [
            (0, w.start, (-ux, -uy)),
            (1, w.end, (ux, uy)),
        ]:
            p = Point(pt)
            touches = any(
                j != idx and p.distance(base_lines[j]) < 0.15
                for j in range(len(base_lines))
            )
            if not touches:
                endpoints.append((idx, end_idx, pt, out_dir))

    # 1. Pair facing collinear free endpoints (doors, archways, garage doors)
    used_ep = set()
    for a in range(len(endpoints)):
        if a in used_ep:
            continue
        idx_a, _, pt_a, dir_a = endpoints[a]
        best_b = -1
        best_dist = 1e9
        for b in range(a + 1, len(endpoints)):
            if b in used_ep:
                continue
            idx_b, _, pt_b, dir_b = endpoints[b]
            if idx_a == idx_b:
                continue
            # Facing each other: dir_a . dir_b < -0.94
            if dir_a[0] * dir_b[0] + dir_a[1] * dir_b[1] > -0.94:
                continue
            vx, vy = pt_b[0] - pt_a[0], pt_b[1] - pt_a[1]
            dist = math.hypot(vx, vy)
            if not (0.15 <= dist <= 5.6):
                continue
            # Aligned along dir_a
            proj = vx * dir_a[0] + vy * dir_a[1]
            perp = abs(vx * (-dir_a[1]) + vy * dir_a[0])
            if proj > 0.1 and perp <= 0.45 and dist < best_dist:
                best_dist = dist
                best_b = b
        if best_b >= 0:
            used_ep.add(a)
            used_ep.add(best_b)
            pt_b = endpoints[best_b][2]
            bridges.append(LineString([pt_a, pt_b]))

    # 2. Ray-cast remaining free endpoints up to 2.2m to hit another wall
    all_targets = base_lines + bridges
    for a, (idx_a, _, pt_a, dir_a) in enumerate(endpoints):
        if a in used_ep:
            continue
        ray = LineString([
            (pt_a[0] + dir_a[0] * 0.05, pt_a[1] + dir_a[1] * 0.05),
            (pt_a[0] + dir_a[0] * 2.2, pt_a[1] + dir_a[1] * 2.2),
        ])
        best_hit = None
        best_d = 1e9
        p_origin = Point(pt_a)
        for j, tgt in enumerate(all_targets):
            if j == idx_a:
                continue
            inter = ray.intersection(tgt)
            if inter.is_empty:
                continue
            pts_hit = (
                list(inter.geoms) if hasattr(inter, "geoms") else [inter]
            )
            for hp in pts_hit:
                if hp.geom_type == "Point":
                    d = p_origin.distance(hp)
                    if 0.08 <= d < best_d:
                        best_d = d
                        best_hit = (hp.x, hp.y)
        if best_hit is not None:
            used_ep.add(a)
            bridges.append(LineString([pt_a, best_hit]))

    # 3. Pair remaining close free endpoints (<= 1.65m, e.g. L-corner doorways)
    for a in range(len(endpoints)):
        if a in used_ep:
            continue
        idx_a, _, pt_a, _ = endpoints[a]
        best_b = -1
        best_d = 1.65
        for b in range(a + 1, len(endpoints)):
            if b in used_ep or endpoints[b][0] == idx_a:
                continue
            d = math.hypot(endpoints[b][2][0] - pt_a[0], endpoints[b][2][1] - pt_a[1])
            if 0.15 <= d < best_d:
                best_d = d
                best_b = b
        if best_b >= 0:
            used_ep.add(a)
            used_ep.add(best_b)
            bridges.append(LineString([pt_a, endpoints[best_b][2]]))

    return base_lines + bridges


def _extract_atomic_room_polys(walls: List[WallSegment], min_area_m2: float = 0.8) -> List[Polygon]:
    if len(walls) < 3:
        return []

    lines = [LineString([w.start, w.end]) for w in walls]
    polys = [p for p in polygonize(unary_union(lines)) if p.area >= min_area_m2]

    # Start with tiny micro-gap closure (0.14m) + smart endpoint ray/collinear bridging
    micro_lines = [_extend_line(w.start, w.end, 0.14) for w in walls]
    micro_polys = [p for p in polygonize(unary_union(micro_lines)) if p.area >= min_area_m2]
    if len(micro_polys) > len(polys):
        polys = micro_polys

    # Smart endpoint ray/collinear bridging for doors, archways, and garage doors
    bridged_lines = _bridge_open_room_boundaries(walls)
    bridged_lines_ext = [_extend_line((l.coords[0][0], l.coords[0][1]), (l.coords[-1][0], l.coords[-1][1]), 0.14) for l in bridged_lines]
    bridged_polys = [p for p in polygonize(unary_union(bridged_lines_ext)) if p.area >= min_area_m2]
    if len(bridged_polys) > len(polys):
        polys = bridged_polys

    # Last resort for drawings whose walls do not close: lengthen them. This also cuts closed rooms
    # into slices, so it has to enclose clearly more floor than the walls alone.
    covered = unary_union(polys).area if polys else 0.0
    for ext in (0.45, 0.9, 1.4):
        ext_lines = [_extend_line(w.start, w.end, ext) for w in walls]
        cand = [p for p in polygonize(unary_union(ext_lines)) if p.area >= min_area_m2]
        if len(cand) > len(polys) and unary_union(cand).area > 1.15 * covered:
            polys, covered = cand, unary_union(cand).area

    if len(polys) > 1:
        polys.sort(key=lambda p: p.area)
        atomic: List[Polygon] = []
        for i, p in enumerate(polys):
            contains_other = False
            for j, q in enumerate(polys):
                if i != j and p.area > q.area * 1.15:
                    if p.contains(q.representative_point()):
                        contains_other = True
                        break
            if not contains_other:
                atomic.append(p)
        polys = atomic

    return polys


def estimate_scale_from_room_dimensions(
    walls: List[WallSegment],
    texts: List[VectorText],
    initial_ppm: float,
) -> Optional[float]:
    polys = _extract_atomic_room_polys(walls, min_area_m2=0.3)
    if not polys:
        return None

    dim_pairs: List[Tuple[Tuple[float, float], Point]] = []
    for vt in texts:
        pair = parse_dimension_pair_meters(vt.text)
        if pair is not None:
            pt = Point(vt.position_px[0] / initial_ppm, vt.position_px[1] / initial_ppm)
            dim_pairs.append((pair, pt))

    if not dim_pairs:
        return None

    estimates: List[Tuple[float, float]] = []  # (pixels per metre, weight)
    for poly in polys:
        minx, miny, maxx, maxy = poly.bounds
        pw_px, ph_px = (maxx - minx) * initial_ppm, (maxy - miny) * initial_ppm
        inside = [pair for pair, pt in dim_pairs if poly.buffer(0.15).contains(pt)]
        # Several sizes in one space means it is open-plan and no single size describes it
        if pw_px < 20 or ph_px < 20 or len(inside) != 1:
            continue
        dw, dh = inside[0]
        options = []
        for a, b in ((dw, dh), (dh, dw)):
            rw, rh = pw_px / a, ph_px / b
            options.append((abs(rw - rh) / (0.5 * (rw + rh)), 0.5 * (rw + rh)))
        err, ppm = min(options)
        if err < 0.25:
            estimates.append((ppm, math.sqrt(pw_px * ph_px) * (1.0 - 3.5 * err)))
    if not estimates:
        return None

    # Follow the largest group of rooms that agree. A label measured against the wrong walls gives
    # an outlier, and with few rooms outliers would pull a mean or median away.
    def group(centre: float) -> List[Tuple[float, float]]:
        return [e for e in estimates if abs(e[0] - centre) <= 0.04 * centre]

    best = max((group(e[0]) for e in estimates), key=lambda g: sum(w for _, w in g))
    ppm = sum(v * w for v, w in best) / sum(w for _, w in best)
    lo, hi = (15.0, 400.0) if len(best) >= 2 else (20.0, 300.0)
    return round(ppm, 3) if lo <= ppm <= hi else None


def estimate_scale_from_overall_dimensions(
    walls: List[WallSegment],
    texts: List[VectorText],
    initial_ppm: float,
) -> Optional[float]:
    """
    Estimate pixels-per-meter from overall dimension labels placed outside the
    building footprint (e.g. "12.0m" above the plan, "8.0m" beside it).

    A label above/below the footprint is matched to its horizontal extent and a
    label left/right of it to its vertical extent. Because a single label could
    belong to a partial dimension chain, a result is returned only when at least
    two independent labels agree within 6%.
    """
    if len(walls) < 3:
        return None
    xs = [v * initial_ppm for w in walls for v in (w.start[0], w.end[0])]
    ys = [v * initial_ppm for w in walls for v in (w.start[1], w.end[1])]
    minx, maxx, miny, maxy = min(xs), max(xs), min(ys), max(ys)
    span_x, span_y = maxx - minx, maxy - miny
    if span_x < 50 or span_y < 50:
        return None

    estimates: List[float] = []
    for vt in texts:
        if parse_dimension_pair_meters(vt.text) is not None:
            continue
        val = parse_single_dimension_meters(vt.text)
        if val is None or val < 1.5:
            continue
        tx, ty = vt.position_px
        margin_x, margin_y = 0.3 * span_x, 0.3 * span_y
        within_x = minx + 0.1 * span_x <= tx <= maxx - 0.1 * span_x
        within_y = miny + 0.1 * span_y <= ty <= maxy - 0.1 * span_y
        if within_x and (miny - margin_y <= ty < miny or maxy < ty <= maxy + margin_y):
            estimates.append(span_x / val)
        elif within_y and (minx - margin_x <= tx < minx or maxx < tx <= maxx + margin_x):
            estimates.append(span_y / val)

    if len(estimates) < 2:
        return None
    med = float(np.median(estimates))
    agreeing = [e for e in estimates if abs(e - med) / med <= 0.06]
    if len(agreeing) >= 2 and 10.0 <= med <= 500.0:
        return round(float(np.mean(agreeing)), 3)
    return None


def segment_rooms(
    walls: List[WallSegment],
    texts: List[VectorText],
    pixels_per_meter: float,
) -> List[RoomPolygon]:
    polys = _extract_atomic_room_polys(walls, min_area_m2=1.0)
    if not polys:
        return []

    label_candidates = [
        (
            vt.text,
            Point(vt.position_px[0] / pixels_per_meter, vt.position_px[1] / pixels_per_meter),
        )
        for vt in texts
        if is_likely_room_label(vt.text)
    ]

    rooms: List[RoomPolygon] = []
    for idx, poly in enumerate(polys):
        coords = [(round(float(x), 3), round(float(y), 3)) for x, y in poly.exterior.coords[:-1]]
        if len(coords) < 3:
            continue

        inside_labels = [
            txt for txt, pt in label_candidates if poly.buffer(0.2).contains(pt)
        ]

        if inside_labels:
            # Rank primary room labels so open-concept spaces pick Living Room over Nook/Closet
            priority = {
                "living_room": 0,
                "bedroom": 1,
                "kitchen": 2,
                "dining": 3,
                "garage": 4,
                "office": 5,
                "bathroom": 6,
                "hallway": 7,
                "balcony": 8,
                "other": 9,
            }
            ranked = sorted(
                inside_labels,
                key=lambda lbl: priority.get(infer_room_type(normalize_room_label(lbl)), 9),
            )
            best_lbl = normalize_room_label(ranked[0])
            # Merge two-word stacked labels like "Breakfast" + "Nook" when both share same priority
            if len(ranked) >= 2 and ranked[0].lower() in ("breakfast", "master", "dining"):
                best_lbl = normalize_room_label(f"{ranked[0]} {ranked[1]}")
            name = best_lbl
            rtype = infer_room_type(name)
            source = "detected"
            conf = 0.9
            flagged = False
        else:
            name = f"Room {idx + 1}"
            rtype = "other"
            source = "estimated"
            conf = 0.65
            flagged = True

        rooms.append(
            RoomPolygon(
                id=f"room_{idx + 1}",
                name=name,
                room_type=rtype,
                polygon=coords,
                area_sqm=round(float(poly.area), 2),
                floor=0,
                confidence=conf,
                source=source,
                flagged=flagged,
            )
        )

    return rooms


def rebuild_rooms_from_walls(iar: IARModel) -> IARModel:
    """Recompute room polygons after wall edits, preserving room identities."""
    floors = sorted({w.floor for w in iar.walls} or {0})
    new_rooms: List[RoomPolygon] = []
    used_ids = set()
    counter = 1
    for floor in floors:
        walls = [w for w in iar.walls if w.floor == floor]
        old_rooms = [r for r in iar.rooms if r.floor == floor and len(r.polygon) >= 3]
        old_polys = []
        for r in old_rooms:
            poly = Polygon(r.polygon)
            old_polys.append(poly if poly.is_valid else poly.buffer(0))
        for poly in _extract_atomic_room_polys(walls, min_area_m2=1.0):
            best, best_overlap = None, 0.0
            for r, op in zip(old_rooms, old_polys):
                if r.id in used_ids or op.is_empty:
                    continue
                overlap = poly.intersection(op).area / max(1e-6, min(poly.area, op.area))
                if overlap > best_overlap:
                    best, best_overlap = r, overlap
            coords = [(round(float(x), 3), round(float(y), 3)) for x, y in poly.exterior.coords[:-1]]
            if best is not None and best_overlap >= 0.5:
                used_ids.add(best.id)
                new_rooms.append(best.model_copy(update={
                    "polygon": coords,
                    "area_sqm": round(float(poly.area), 2),
                }))
            else:
                while f"room_{counter}" in {r.id for r in iar.rooms} | {r.id for r in new_rooms}:
                    counter += 1
                new_rooms.append(RoomPolygon(
                    id=f"room_{counter}",
                    name=f"Room {counter}",
                    room_type="other",
                    polygon=coords,
                    area_sqm=round(float(poly.area), 2),
                    floor=floor,
                    confidence=0.6,
                    source="estimated",
                    flagged=True,
                ))
                counter += 1
    return iar.model_copy(update={"rooms": new_rooms})
