import math
from typing import List, Tuple
from shapely.geometry import LineString, Point
from shapely.ops import polygonize, unary_union

from app.processors.base import ProcessedPlan
from app.recognition.wall_tracer import trace_walls
from app.schemas.iar import ArchitecturalConfig, WallSegment


def _seg_len(s: Tuple[float, float, float, float]) -> float:
    return math.hypot(s[2] - s[0], s[3] - s[1])


def _seg_angle(s: Tuple[float, float, float, float]) -> float:
    return math.degrees(math.atan2(s[3] - s[1], s[2] - s[0])) % 180.0


def _snap_axis(s: Tuple[float, float, float, float], tol_deg: float = 4.0) -> Tuple[float, float, float, float]:
    x1, y1, x2, y2 = s
    dx, dy = x2 - x1, y2 - y1
    if math.hypot(dx, dy) < 1e-6:
        return s
    ang = math.degrees(math.atan2(abs(dy), abs(dx)))
    if ang <= tol_deg:
        ym = 0.5 * (y1 + y2)
        return (min(x1, x2), ym, max(x1, x2), ym)
    if ang >= 90.0 - tol_deg:
        xm = 0.5 * (x1 + x2)
        return (xm, min(y1, y2), xm, max(y1, y2))
    if x2 < x1 or (abs(x2 - x1) < 1e-4 and y2 < y1):
        return (x2, y2, x1, y1)
    return (x1, y1, x2, y2)


def _merge_collinear_segments(
    segs: List[Tuple[float, float, float, float, float]],
    perp_tol: float = 7.0,
    gap_tol: float = 14.0,
    angle_tol: float = 4.0,
) -> List[Tuple[float, float, float, float, float]]:
    if not segs:
        return []
    used = [False] * len(segs)
    merged: List[Tuple[float, float, float, float, float]] = []

    for i, s1 in enumerate(segs):
        if used[i]:
            continue
        used[i] = True
        cur = s1
        changed = True
        while changed:
            changed = False
            for j, s2 in enumerate(segs):
                if used[j]:
                    continue
                # Recompute the running segment's frame on every candidate: `cur`
                # grows as pieces are absorbed, and a stale length here silently
                # truncates the merged wall (dropping real wall spans).
                ang1 = _seg_angle(cur[:4])
                dx = cur[2] - cur[0]
                dy = cur[3] - cur[1]
                L = max(1e-6, math.hypot(dx, dy))
                ux, uy = dx / L, dy / L
                nx, ny = -uy, ux
                ang2 = _seg_angle(s2[:4])
                diff = min(abs(ang1 - ang2), 180.0 - abs(ang1 - ang2))
                if diff > angle_tol:
                    continue
                d1 = abs((s2[0] - cur[0]) * nx + (s2[1] - cur[1]) * ny)
                d2 = abs((s2[2] - cur[0]) * nx + (s2[3] - cur[1]) * ny)
                if max(d1, d2) > perp_tol:
                    continue
                p2a = (s2[0] - cur[0]) * ux + (s2[1] - cur[1]) * uy
                p2b = (s2[2] - cur[0]) * ux + (s2[3] - cur[1]) * uy
                lo2, hi2 = min(p2a, p2b), max(p2a, p2b)
                if hi2 < -gap_tol or lo2 > L + gap_tol:
                    continue
                lo = min(0.0, lo2)
                hi = max(L, hi2)
                thick = max(cur[4], s2[4]) if (cur[4] > 0 and s2[4] > 0) else (cur[4] or s2[4])
                cur = (
                    cur[0] + lo * ux,
                    cur[1] + lo * uy,
                    cur[0] + hi * ux,
                    cur[1] + hi * uy,
                    thick,
                )
                used[j] = True
                changed = True
        merged.append(cur)
    return merged


def _pair_parallel_hollow_walls(
    segs: List[Tuple[float, float, float, float]],
    min_thick_px: float = 5.0,
    max_thick_px: float = 36.0,
) -> List[Tuple[float, float, float, float, float]]:
    n = len(segs)
    paired = [False] * n
    result: List[Tuple[float, float, float, float, float]] = []

    for i in range(n):
        if paired[i]:
            continue
        s1 = segs[i]
        L1 = _seg_len(s1)
        if L1 < 22.0:
            continue
        ang1 = _seg_angle(s1)
        dx, dy = s1[2] - s1[0], s1[3] - s1[1]
        ux, uy = dx / L1, dy / L1
        nx, ny = -uy, ux

        best_j = -1
        best_dist = 1e9

        for j in range(i + 1, n):
            if paired[j]:
                continue
            s2 = segs[j]
            L2 = _seg_len(s2)
            if L2 < 22.0:
                continue
            ang2 = _seg_angle(s2)
            diff = min(abs(ang1 - ang2), 180.0 - abs(ang1 - ang2))
            if diff > 3.5:
                continue
            d1 = (s2[0] - s1[0]) * nx + (s2[1] - s1[1]) * ny
            d2 = (s2[2] - s1[0]) * nx + (s2[3] - s1[1]) * ny
            dist = abs(0.5 * (d1 + d2))
            if not (min_thick_px <= dist <= max_thick_px):
                continue
            p2a = (s2[0] - s1[0]) * ux + (s2[1] - s1[1]) * uy
            p2b = (s2[2] - s1[0]) * ux + (s2[3] - s1[1]) * uy
            lo2, hi2 = min(p2a, p2b), max(p2a, p2b)
            overlap = min(L1, hi2) - max(0.0, lo2)
            if overlap < 0.5 * min(L1, L2):
                continue
            if dist < best_dist:
                best_dist = dist
                best_j = j

        if best_j >= 0:
            paired[i] = True
            paired[best_j] = True
            s2 = segs[best_j]
            p2a = (s2[0] - s1[0]) * ux + (s2[1] - s1[1]) * uy
            p2b = (s2[2] - s1[0]) * ux + (s2[3] - s1[1]) * uy
            lo = min(0.0, p2a, p2b)
            hi = max(L1, p2a, p2b)
            d_mid = 0.5 * ((s2[0] - s1[0]) * nx + (s2[1] - s1[1]) * ny)
            cx = s1[0] + 0.5 * d_mid * nx
            cy = s1[1] + 0.5 * d_mid * ny
            result.append((cx + lo * ux, cy + lo * uy, cx + hi * ux, cy + hi * uy, best_dist))

    return result


def _snap_wall_graph(
    walls_px: List[Tuple[float, float, float, float, float]],
    snap_tol: float = 18.0,
) -> List[Tuple[float, float, float, float, float]]:
    if not walls_px:
        return []

    pts: List[List[float]] = []
    for w in walls_px:
        pts.append([w[0], w[1]])
        pts.append([w[2], w[3]])

    # 1. Snap nearby endpoints together.
    # A corner shared by a horizontal and a vertical wall must take its Y from the
    # horizontal wall and its X from the vertical wall; plain averaging would tilt
    # both walls (and that tilt is later extrapolated across merged openings).
    def _orient(w: Tuple[float, float, float, float, float]) -> str:
        if abs(w[3] - w[1]) < 1.0:
            return "h"
        if abs(w[2] - w[0]) < 1.0:
            return "v"
        return "d"

    orient = [_orient(w) for w in walls_px for _ in (0, 1)]
    n = len(pts)
    visited = [False] * n
    snapped_pts = [list(p) for p in pts]
    for i in range(n):
        if visited[i]:
            continue
        cluster = [i]
        visited[i] = True
        for j in range(i + 1, n):
            if not visited[j] and math.hypot(pts[j][0] - pts[i][0], pts[j][1] - pts[i][1]) <= snap_tol:
                visited[j] = True
                cluster.append(j)
        if len(cluster) > 1:
            vx = [pts[k][0] for k in cluster if orient[k] == "v"]
            hy = [pts[k][1] for k in cluster if orient[k] == "h"]
            mx = sum(vx) / len(vx) if vx else sum(pts[k][0] for k in cluster) / len(cluster)
            my = sum(hy) / len(hy) if hy else sum(pts[k][1] for k in cluster) / len(cluster)
            for k in cluster:
                snapped_pts[k] = [mx, my]

    step1: List[Tuple[float, float, float, float, float]] = []
    for idx, w in enumerate(walls_px):
        x1, y1 = snapped_pts[2 * idx]
        x2, y2 = snapped_pts[2 * idx + 1]
        if math.hypot(x2 - x1, y2 - y1) >= 16.0:
            step1.append((x1, y1, x2, y2, w[4]))

    # 2. Snap T-junctions & extend endpoints onto perpendicular walls (2 passes for exactness)
    out: List[Tuple[float, float, float, float, float]] = list(step1)
    for _pass in range(2):
        lines = [LineString([(w[0], w[1]), (w[2], w[3])]) for w in out]
        next_out: List[Tuple[float, float, float, float, float]] = []
        for i, w in enumerate(out):
            x1, y1, x2, y2, th = w
            was_horiz = abs(y2 - y1) < 2.0
            was_vert = abs(x2 - x1) < 2.0
            p1, p2 = Point(x1, y1), Point(x2, y2)
            best_d1, best_d2 = snap_tol, snap_tol
            for j, line in enumerate(lines):
                if i == j:
                    continue
                d1 = p1.distance(line)
                if d1 < best_d1:
                    best_d1 = d1
                    proj = line.interpolate(line.project(p1))
                    x1 = proj.x if not was_vert else x1
                    y1 = proj.y if not was_horiz else y1
                d2 = p2.distance(line)
                if d2 < best_d2:
                    best_d2 = d2
                    proj = line.interpolate(line.project(p2))
                    x2 = proj.x if not was_vert else x2
                    y2 = proj.y if not was_horiz else y2
            if math.hypot(x2 - x1, y2 - y1) >= 16.0:
                next_out.append((x1, y1, x2, y2, th))
        out = next_out

    # 3. Filter disconnected tiny artifacts not attached to main graph
    if len(out) >= 4:
        adj = {i: set() for i in range(len(out))}
        for i in range(len(out)):
            li = LineString([(out[i][0], out[i][1]), (out[i][2], out[i][3])])
            for j in range(i + 1, len(out)):
                lj = LineString([(out[j][0], out[j][1]), (out[j][2], out[j][3])])
                if li.distance(lj) < 25.0:
                    adj[i].add(j)
                    adj[j].add(i)
        # Keep components with >= 3 walls or total length > 200px
        seen = set()
        kept: List[Tuple[float, float, float, float, float]] = []
        for i in range(len(out)):
            if i in seen:
                continue
            comp = []
            stack = [i]
            seen.add(i)
            while stack:
                cur = stack.pop()
                comp.append(cur)
                for nb in adj[cur]:
                    if nb not in seen:
                        seen.add(nb)
                        stack.append(nb)
            total_len = sum(_seg_len(out[k][:4]) for k in comp)
            if len(comp) >= 2 or total_len >= 120.0:
                for k in comp:
                    kept.append(out[k])
        if kept:
            out = kept

    return out


def _line_intersection(
    a: Tuple[float, float, float, float], b: Tuple[float, float, float, float]
) -> Tuple[float, float] | None:
    x1, y1, x2, y2 = a
    x3, y3, x4, y4 = b
    den = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(den) < 1e-9:
        return None
    t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / den
    return (x1 + t * (x2 - x1), y1 + t * (y2 - y1))


def _resolve_corner_chamfers(
    walls_px: List[Tuple[float, float, float, float, float]],
    max_len_px: float = 40.0,
) -> List[Tuple[float, float, float, float, float]]:
    """
    Skeletonizing a thick L-corner often leaves a short diagonal stub between the two
    walls. Replace such a stub by extending both neighbouring walls to their true
    intersection. Long diagonals (real angled walls) are left untouched.
    """
    out = [list(w) for w in walls_px]
    removed = set()
    for d_idx, d in enumerate(out):
        L = math.hypot(d[2] - d[0], d[3] - d[1])
        if L >= max_len_px or L < 1e-6:
            continue
        ang = math.degrees(math.atan2(abs(d[3] - d[1]), abs(d[2] - d[0])))
        if ang < 6.0 or ang > 84.0:
            continue
        attached = []  # (wall_idx, endpoint_idx)
        for end in ((d[0], d[1]), (d[2], d[3])):
            for k, w in enumerate(out):
                if k == d_idx or k in removed:
                    continue
                for e_idx, (ex, ey) in enumerate(((w[0], w[1]), (w[2], w[3]))):
                    if math.hypot(ex - end[0], ey - end[1]) <= 4.0:
                        attached.append((k, e_idx))
        if len(attached) != 2 or attached[0][0] == attached[1][0]:
            continue
        (ka, ea), (kb, eb) = attached
        wa, wb = out[ka], out[kb]
        p = _line_intersection(tuple(wa[:4]), tuple(wb[:4]))
        if p is None:
            continue
        mx, my = 0.5 * (d[0] + d[2]), 0.5 * (d[1] + d[3])
        if math.hypot(p[0] - mx, p[1] - my) > max_len_px:
            continue
        wa[2 * ea], wa[2 * ea + 1] = p
        wb[2 * eb], wb[2 * eb + 1] = p
        removed.add(d_idx)
    return [tuple(w) for i, w in enumerate(out) if i not in removed]  # type: ignore[misc]


def detect_walls(
    plan: ProcessedPlan,
    pixels_per_meter: float,
    config: ArchitecturalConfig,
) -> List[WallSegment]:
    segs_with_thick: List[Tuple[float, float, float, float, float]] = []
    traced = False

    if plan.vector_lines:
        skip_keywords = ("DOOR", "WIN", "GLAZ", "FURN", "DIM", "TEXT", "ANNO", "GRID", "AXIS")
        filtered = [
            (vl.start_px[0], vl.start_px[1], vl.end_px[0], vl.end_px[1])
            for vl in plan.vector_lines
            if not any(kw in vl.layer.upper() for kw in skip_keywords)
        ]
        raw = filtered if len(filtered) >= 4 else [
            (vl.start_px[0], vl.start_px[1], vl.end_px[0], vl.end_px[1])
            for vl in plan.vector_lines
        ]
        snapped_axis = [_snap_axis(s) for s in raw if _seg_len(s) >= 14.0]
        if plan.source_format == "dxf":
            # DXF lines are often single centerlines or double-line walls
            paired = _pair_parallel_hollow_walls(snapped_axis)
            if len(paired) >= len(snapped_axis) * 0.4:
                segs_with_thick = paired
            else:
                segs_with_thick = [(s[0], s[1], s[2], s[3], 0.0) for s in snapped_axis]
        else:
            segs_with_thick = [(s[0], s[1], s[2], s[3], 0.0) for s in snapped_axis]
    else:
        pieces, plan.glazing = trace_walls(plan.wall_mask, plan.binary)
        if len(pieces) >= 3:
            traced = True
            segs_with_thick = pieces
        else:
            # Hardly any wall-like strokes: pair up parallel lines instead
            snapped_axis = [_snap_axis(s) for s in plan.line_segments if _seg_len(s) >= 22.0]
            segs_with_thick = _pair_parallel_hollow_walls(snapped_axis) or pieces

    if traced:
        snapped = segs_with_thick
    else:
        snapped = _resolve_corner_chamfers(_snap_wall_graph(_merge_collinear_segments(segs_with_thick)))

    # Deduplicate overlapping segments
    unique_walls: List[Tuple[float, float, float, float, float]] = []
    for w in snapped:
        ls_w = LineString([(w[0], w[1]), (w[2], w[3])])
        is_dup = False
        for u in unique_walls:
            ls_u = LineString([(u[0], u[1]), (u[2], u[3])])
            turn = abs(_seg_angle(w[:4]) - _seg_angle(u[:4]))
            if min(turn, 180.0 - turn) > 10.0:
                continue
            if ls_w.distance(ls_u) < 8.0 and abs(ls_w.length - ls_u.length) < 18.0:
                mid_w = ls_w.interpolate(0.5, normalized=True)
                if mid_w.distance(ls_u) < 10.0:
                    is_dup = True
                    break
        if not is_dup:
            unique_walls.append(w)

    # Determine outer envelope for exterior wall classification
    wall_lines_m = [
        LineString([
            (w[0] / pixels_per_meter, w[1] / pixels_per_meter),
            (w[2] / pixels_per_meter, w[3] / pixels_per_meter),
        ])
        for w in unique_walls
    ]
    outer_boundary = None
    if wall_lines_m:
        try:
            # Bridge door gaps slightly just to compute outer building hull
            ext_lines = []
            for ls in wall_lines_m:
                c = list(ls.coords)
                dx, dy = c[1][0] - c[0][0], c[1][1] - c[0][1]
                L = max(1e-6, math.hypot(dx, dy))
                ux, uy = dx / L, dy / L
                ext_lines.append(LineString([
                    (c[0][0] - ux * 0.8, c[0][1] - uy * 0.8),
                    (c[1][0] + ux * 0.8, c[1][1] + uy * 0.8),
                ]))
            polys = list(polygonize(unary_union(ext_lines)))
            if polys:
                outer_boundary = unary_union(polys).boundary
        except Exception:
            outer_boundary = None

    wall_segments: List[WallSegment] = []
    for idx, (x1, y1, x2, y2, thick_px) in enumerate(unique_walls):
        sx, sy = round(x1 / pixels_per_meter, 3), round(y1 / pixels_per_meter, 3)
        ex, ey = round(x2 / pixels_per_meter, 3), round(y2 / pixels_per_meter, 3)
        length_m = math.hypot(ex - sx, ey - sy)
        if length_m < (0.12 if traced else 0.25):
            continue

        thick_m = config.wall_thickness
        if traced:
            # The scale may still be provisional, so only rule out what no scale could make sense of
            thick_m = round(min(1.9, max(0.03, thick_px / pixels_per_meter)), 3)
        elif thick_px >= 4.0:
            measured_m = round(thick_px / pixels_per_meter, 3)
            if 0.07 <= measured_m <= 0.55:
                thick_m = measured_m

        is_ext = False
        if outer_boundary is not None:
            mid = Point(0.5 * (sx + ex), 0.5 * (sy + ey))
            if mid.distance(outer_boundary) < 0.28:
                is_ext = True

        flagged = length_m < 0.45
        flag_reason = "Short wall segment; verify if corner/stub" if flagged else None
        conf = 0.94 if plan.source_format in ("dxf", "pdf_vector") else (0.68 if flagged else 0.88)

        wall_segments.append(
            WallSegment(
                id=f"wall_{idx + 1}",
                start=(sx, sy),
                end=(ex, ey),
                thickness=thick_m,
                height=config.wall_height,
                floor=0,
                is_exterior=is_ext,
                confidence=conf,
                source="detected",
                flagged=flagged,
                flag_reason=flag_reason,
            )
        )

    classify_exterior_walls(wall_segments)
    return wall_segments


def classify_exterior_walls(walls: List[WallSegment]) -> None:
    """Classify exterior vs interior walls using the outer perimeter of the reconstructed room envelope."""
    if len(walls) < 3:
        return
    from app.recognition.room_segmenter import _extract_atomic_room_polys

    try:
        polys = _extract_atomic_room_polys(walls, min_area_m2=0.8)
        if not polys:
            return
        outer_boundary = unary_union(polys).boundary
        for w in walls:
            mid = Point(0.5 * (w.start[0] + w.end[0]), 0.5 * (w.start[1] + w.end[1]))
            w.is_exterior = mid.distance(outer_boundary) < 0.35
    except Exception:
        pass
