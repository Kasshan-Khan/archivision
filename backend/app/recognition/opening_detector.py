import math
from dataclasses import dataclass, field
from typing import List, Optional, Tuple
import cv2
import numpy as np
from shapely.geometry import LineString, Point

from app.processors.base import ProcessedPlan
from app.schemas.iar import ArchitecturalConfig, DoorElement, WallSegment, WindowElement


def _project_point_on_wall(
    pt: Tuple[float, float], wall: WallSegment
) -> Tuple[float, float]:
    line = LineString([wall.start, wall.end])
    p = Point(pt)
    dist = line.distance(p)
    length = line.length
    if length < 1e-6:
        return dist, 0.5
    ratio = line.project(p) / length
    return dist, max(0.05, min(0.95, ratio))


def _wall_angle_deg(w: WallSegment) -> float:
    return math.degrees(math.atan2(w.end[1] - w.start[1], w.end[0] - w.start[0])) % 180.0


@dataclass
class Swing:
    """A door leaf drawn open: hinge, and where the leaf ends when shut and when open (pixels)."""
    hinge: Tuple[float, float]
    shut: Tuple[float, float]
    opened: Tuple[float, float]
    score: float


def _ink_at(ink: np.ndarray, xs: np.ndarray, ys: np.ndarray, tol: int) -> np.ndarray:
    h, w = ink.shape[:2]
    hit = np.zeros(len(xs), bool)
    for dx in range(-tol, tol + 1):
        for dy in range(-tol, tol + 1):
            xi, yi = np.round(xs + dx).astype(int), np.round(ys + dy).astype(int)
            ok = (xi >= 0) & (yi >= 0) & (xi < w) & (yi < h)
            hit[ok] |= ink[yi[ok], xi[ok]] > 0
    return hit


def _score_swing(
    ink: np.ndarray, hinge: Tuple[float, float], shut: Tuple[float, float], side: int
) -> Swing | None:
    """
    How well the drawing shows a quarter circle from `shut` to the open leaf. The arc must be a
    line, so ink just inside and outside of it (hatching, furniture) counts against it.
    """
    vx, vy = shut[0] - hinge[0], shut[1] - hinge[1]
    r0 = math.hypot(vx, vy)
    if r0 < 14:
        return None
    base = math.atan2(vy, vx)
    turn = np.radians(np.linspace(14, 82, 28)) * side
    tol = 1 if r0 < 45 else 2
    best = None
    for f in (0.9, 0.95, 1.0, 1.05, 1.1):
        r = r0 * f
        on = _ink_at(ink, hinge[0] + r * np.cos(base + turn), hinge[1] + r * np.sin(base + turn), tol).mean()
        if on < 0.6:
            continue
        off = np.mean([
            _ink_at(ink, hinge[0] + q * r * np.cos(base + turn), hinge[1] + q * r * np.sin(base + turn), 1).mean()
            for q in (0.72, 0.84, 1.14)
        ])
        end = base + side * math.pi / 2
        t = np.linspace(0.3, 0.92, 16) * r
        leaf = _ink_at(ink, hinge[0] + t * math.cos(end), hinge[1] + t * math.sin(end), tol + 1).mean()
        score = float(on - 0.6 * off + 0.15 * (leaf - 0.5))
        if best is None or score > best.score:
            best = Swing(hinge, shut, (hinge[0] + r * math.cos(end), hinge[1] + r * math.sin(end)), score)
    return best


def _swings_across(
    ink: np.ndarray, a: Tuple[float, float], b: Tuple[float, float], thickness: float = 0.0
) -> List[Swing]:
    """
    The door leaf (or pair of leaves) that closes the opening from a to b, if one is drawn. Leaves
    are hinged on the wall's axis in some drawings and on its face in others.
    """
    L = max(1e-6, math.hypot(b[0] - a[0], b[1] - a[1]))
    nx, ny = -(b[1] - a[1]) / L * thickness / 2, (b[0] - a[0]) / L * thickness / 2
    single = [
        s
        for k in ((0, 1, -1) if thickness else (0,))
        for h, e in ((a, b), (b, a))
        for side in (1, -1)
        if (s := _score_swing(ink, (h[0] + k * nx, h[1] + k * ny), (e[0] + k * nx, e[1] + k * ny), side))
    ]
    best = max(single, key=lambda s: s.score, default=None)
    if best and best.score >= 0.55:
        return [best]
    mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    for side in (1, -1):
        pair = [_score_swing(ink, a, mid, side), _score_swing(ink, b, mid, -side)]
        if all(p and p.score >= 0.5 for p in pair):
            return pair  # type: ignore[return-value]
    return []


def _find_free_swings(plan: ProcessedPlan, pixels_per_meter: float) -> List[Swing]:
    """Door swings found on their own, for doors whose wall is drawn without a gap."""
    contours, _ = cv2.findContours(plan.thin_mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    lo, hi = max(16, 0.5 * pixels_per_meter), 1.5 * pixels_per_meter
    found: List[Swing] = []
    for c in contours:
        x, y, w, h = cv2.boundingRect(c)
        if not (lo <= w <= hi and lo <= h <= hi and 0.7 <= w / h <= 1.4):
            continue
        r = max(w, h)
        corners = [(x, y, 1, 1), (x + w, y, -1, 1), (x + w, y + h, -1, -1), (x, y + h, 1, -1)]
        options = []
        for cx, cy, sx, sy in corners:
            # The leaf may close towards either neighbouring corner; the wall decides later
            for shut, side in (((cx + sx * r, cy), sx * sy), ((cx, cy + sy * r), -sx * sy)):
                s = _score_swing(plan.binary, (cx, cy), shut, side)
                if s:
                    options.append(s)
        best = max(options, key=lambda s: s.score, default=None)
        if best and best.score >= 0.7:
            found.append(best)
    return found


def _sample_mask_along_segment(
    mask: np.ndarray,
    p1_px: Tuple[float, float],
    p2_px: Tuple[float, float],
    half_strip_px: int,
    step_px: float = 3.0,
) -> List[int]:
    h, w = mask.shape[:2]
    L = math.hypot(p2_px[0] - p1_px[0], p2_px[1] - p1_px[1])
    if L < 6:
        return []
    n = max(4, int(L / step_px))
    dx, dy = (p2_px[0] - p1_px[0]) / L, (p2_px[1] - p1_px[1]) / L
    nx, ny = -dy, dx
    occ: List[int] = []
    for k in range(n):
        t = k / max(1, n - 1)
        px = p1_px[0] + t * (p2_px[0] - p1_px[0])
        py = p1_px[1] + t * (p2_px[1] - p1_px[1])
        hit = 0
        for off in range(-half_strip_px, half_strip_px + 1):
            sx = int(round(px + off * nx))
            sy = int(round(py + off * ny))
            if 0 <= sx < w and 0 <= sy < h and mask[sy, sx] > 0:
                hit = 1
                break
        occ.append(hit)
    return occ


def _runs(flags: List[int]) -> List[Tuple[int, int, int]]:
    """Contiguous runs of equal values: (value, start_idx, end_idx_exclusive)."""
    out: List[Tuple[int, int, int]] = []
    if not flags:
        return out
    start = 0
    for k in range(1, len(flags) + 1):
        if k == len(flags) or flags[k] != flags[start]:
            out.append((flags[start], start, k))
            start = k
    return out


def _fit_merged_line(
    pts: List[Tuple[float, float]]
) -> Tuple[Tuple[float, float], Tuple[float, float]]:
    """Least-squares line through wall endpoints, clipped to their extreme projections.

    Merging two pieces by extrapolating one piece's direction amplifies any small
    tilt across the opening; fitting through all endpoints keeps the merged wall
    on the drawn wall's axis.
    """
    arr = np.asarray(pts, dtype=np.float64)
    c = arr.mean(axis=0)
    _, _, vt = np.linalg.svd(arr - c)
    d = vt[0]
    # Snap near-axis-aligned walls exactly onto the axis
    ang = math.degrees(math.atan2(abs(d[1]), abs(d[0])))
    if ang <= 2.5:
        d = np.array([1.0, 0.0])
    elif ang >= 87.5:
        d = np.array([0.0, 1.0])
    t = (arr - c) @ d
    p0 = c + d * t.min()
    p1 = c + d * t.max()
    return (round(float(p0[0]), 3), round(float(p0[1]), 3)), (round(float(p1[0]), 3), round(float(p1[1]), 3))


@dataclass
class Found:
    kind: str  # door, window, garage or opening (a doorway without a door)
    start: float
    end: float
    confidence: float
    swings: List[Swing] = field(default_factory=list)


def _classify_gap(
    plan: ProcessedPlan,
    gap_start_m: Tuple[float, float],
    gap_end_m: Tuple[float, float],
    wall_thickness_m: float,
    is_exterior: bool,
    pixels_per_meter: float,
) -> List["Found"]:
    """
    Explain a gap between two collinear wall pieces using drawing evidence.

    The intervals are measured along the gap from gap_start_m. An empty list
    means the gap could not be explained (e.g. an open-plan boundary) and the two
    wall pieces must NOT be joined into a solid wall.
    """
    gx0, gy0 = gap_start_m
    gx1, gy1 = gap_end_m
    gap_len = math.hypot(gx1 - gx0, gy1 - gy0)
    if gap_len < 0.3:
        return []
    ux, uy = (gx1 - gx0) / gap_len, (gy1 - gy0) / gap_len

    # Skeleton endpoints recede by ~half the wall thickness at free ends, so widen the
    # sampling window and measure the real opening from the wall mask itself.
    pad = 0.75 * wall_thickness_m
    s0 = (gx0 - ux * pad, gy0 - uy * pad)
    s1 = (gx1 + ux * pad, gy1 + uy * pad)
    p0_px = (s0[0] * pixels_per_meter, s0[1] * pixels_per_meter)
    p1_px = (s1[0] * pixels_per_meter, s1[1] * pixels_per_meter)
    strip = max(2, int(0.35 * wall_thickness_m * pixels_per_meter))
    step = max(1.0, pixels_per_meter * 0.02)
    w_occ = _sample_mask_along_segment(plan.wall_mask, p0_px, p1_px, strip, step_px=step)
    t_occ = _sample_mask_along_segment(plan.thin_mask, p0_px, p1_px, strip, step_px=step)
    n = len(w_occ)
    if n < 6:
        return []
    span_m = gap_len + 2 * pad
    to_m = span_m / max(1, n - 1)

    # Real opening = longest run free of thick wall ink
    free_runs = [(a, b) for v, a, b in _runs(w_occ) if v == 0]
    if not free_runs:
        return []
    a, b = max(free_runs, key=lambda r: r[1] - r[0])
    open_start = a * to_m - pad
    open_end = b * to_m - pad
    if open_end - open_start < 0.3:
        return []

    middle = (
        (gx0 + ux * (open_start + open_end) / 2) * pixels_per_meter,
        (gy0 + uy * (open_start + open_end) / 2) * pixels_per_meter,
    )
    reach = max(0.8, 0.35 * (open_end - open_start)) * pixels_per_meter
    if any(math.hypot(x - middle[0], y - middle[1]) <= reach for x, y in plan.opening_labels):
        return [Found("opening", open_start, open_end, 0.9)]

    def at(m: float) -> Tuple[float, float]:
        return (gx0 + ux * m) * pixels_per_meter, (gy0 + uy * m) * pixels_per_meter

    # A drawn swing is the strongest evidence, stronger than a threshold line across the opening
    if 0.5 <= open_end - open_start <= 2.6:
        swings = _swings_across(plan.binary, at(open_start), at(open_end), wall_thickness_m * pixels_per_meter)
        if swings:
            return [Found("door", open_start, open_end, 0.94, swings)]

    # Within the opening, glazing shows up as thin strokes running along the wall axis
    # (short thin strokes such as a swing arc touching the jamb are not glazing and
    # must not split a door opening, so only runs >= 0.45 m count as windows and
    # everything between them forms the non-glazed remainder).
    glaze = t_occ[a:b]
    intervals: List[Found] = []
    window_runs: List[Tuple[float, float]] = []
    if is_exterior:
        for v, ra, rb in _runs(glaze):
            r0 = open_start + ra * to_m
            r1 = open_start + rb * to_m
            if v == 1 and r1 - r0 >= 0.38:
                window_runs.append((r0, r1))
                intervals.append(Found("window", r0, r1, 0.85))
    # A single line closing a very wide opening is a garage door
    if open_end - open_start >= 2.1 and not is_exterior or open_end - open_start > 4.0:
        covered = sum(glaze) / max(1, len(glaze))
        if covered >= 0.85:
            return [Found("garage", open_start, open_end, 0.65)]

    unexplained: List[Tuple[float, float]] = []
    cursor = open_start
    for r0, r1 in window_runs + [(open_end, open_end)]:
        if r0 - cursor >= 0.12:
            unexplained.append((cursor, r0))
        cursor = max(cursor, r1)

    for r0, r1 in unexplained:
        w = r1 - r0
        swings = _swings_across(plan.binary, at(r0), at(r1), wall_thickness_m * pixels_per_meter) if 0.5 <= w <= 2.6 and window_runs else []
        if swings:
            intervals.append(Found("door", r0, r1, 0.92, swings))
        elif 0.6 <= w <= 1.3:
            # Door-sized gap without a drawn swing: plausible doorway, needs review
            intervals.append(Found("door", r0, r1, 0.7))
        elif w < 0.3:
            continue  # sliver between adjacent openings (mullion / jamb)
        else:
            return []  # unexplained open span: keep the wall open
    intervals.sort(key=lambda it: it.start)
    return intervals


def _extend_dangling_endpoints(
    plan: ProcessedPlan, walls: List[WallSegment], pixels_per_meter: float
) -> None:
    """
    Skeleton centerlines stop about half a wall thickness short of the wall they
    meet. Extend a free endpoint along its own axis onto the nearest wall when the
    wall mask is solid over the extension (so real openings are never closed).
    """
    lines = [LineString([w.start, w.end]) for w in walls]
    for idx, w in enumerate(walls):
        L = lines[idx].length
        if L < 0.3:
            continue
        ux, uy = (w.end[0] - w.start[0]) / L, (w.end[1] - w.start[1]) / L
        new_pts = [w.start, w.end]
        for e_idx, (pt, d) in enumerate(((w.start, (-ux, -uy)), (w.end, (ux, uy)))):
            p = Point(pt)
            if any(j != idx and p.distance(lines[j]) < 0.03 for j in range(len(lines))):
                continue
            reach = max(0.35, 2.0 * w.thickness)
            ray = LineString([pt, (pt[0] + d[0] * reach, pt[1] + d[1] * reach)])
            best = None
            for j, lj in enumerate(lines):
                if j == idx:
                    continue
                hit = ray.intersection(lj)
                if hit.is_empty or hit.geom_type != "Point":
                    continue
                dist = p.distance(hit)
                if best is None or dist < best[0]:
                    best = (dist, (round(hit.x, 3), round(hit.y, 3)))
            if best is None or best[0] < 0.01:
                continue
            occ = _sample_mask_along_segment(
                plan.wall_mask,
                (pt[0] * pixels_per_meter, pt[1] * pixels_per_meter),
                (best[1][0] * pixels_per_meter, best[1][1] * pixels_per_meter),
                max(2, int(0.35 * w.thickness * pixels_per_meter)),
                step_px=2.0,
            )
            if not occ or sum(occ) / len(occ) >= 0.85:
                new_pts[e_idx] = best[1]
        if new_pts[0] != w.start or new_pts[1] != w.end:
            w.start, w.end = new_pts[0], new_pts[1]
            lines[idx] = LineString([w.start, w.end])


def _between_rooms(walls: List[WallSegment]):
    """A test for whether a spot on a wall has rooms on both sides."""
    from app.recognition.room_segmenter import _extract_atomic_room_polys

    polys = _extract_atomic_room_polys(walls, min_area_m2=0.8)
    by_id = {w.id: w for w in walls}

    def test(wall_id: str, ratio: float) -> bool:
        w = by_id[wall_id]
        dx, dy = w.end[0] - w.start[0], w.end[1] - w.start[1]
        L = max(1e-6, math.hypot(dx, dy))
        x, y = w.start[0] + dx * ratio, w.start[1] + dy * ratio
        d = w.thickness / 2 + 0.15
        return all(any(p.contains(Point(x - k * dy / L * d, y + k * dx / L * d)) for p in polys) for k in (1, -1))

    return test


def _bridge_to_crossing_walls(
    plan: ProcessedPlan, walls: List[WallSegment], pixels_per_meter: float
) -> List[Tuple[Found, Tuple[float, float], str]]:
    """
    Openings in a corner: the wall stops, and past the door or window comes the side of another
    wall instead of a continuation. Extend the wall up to that side when an opening is drawn there.
    """
    out: List[Tuple[Found, Tuple[float, float], str]] = []
    for idx, w in enumerate(walls):
        for e in (0, 1):
            pts = [w.start, w.end]
            L = math.hypot(w.end[0] - w.start[0], w.end[1] - w.start[1])
            if L < 0.1:
                continue
            tip, back = pts[e], pts[1 - e]
            d = ((tip[0] - back[0]) / L, (tip[1] - back[1]) / L)
            p = Point(tip)
            others = [LineString([o.start, o.end]) for k, o in enumerate(walls) if k != idx]
            # In a corner, only a drawn door shows that the wall goes on past the wall it meets
            corner = any(p.distance(o) < 0.05 for o in others)
            ray = LineString([(tip[0] + d[0] * 0.05, tip[1] + d[1] * 0.05), (tip[0] + d[0] * 3.2, tip[1] + d[1] * 3.2)])
            hits = [(p.distance(h), (h.x, h.y)) for o in others if (h := ray.intersection(o)).geom_type == "Point" and not h.is_empty]
            if not hits or min(hits)[0] < 0.4:
                continue
            gap, end = min(hits)
            found = _classify_gap(plan, tip, end, w.thickness, w.is_exterior, pixels_per_meter)
            if not found:
                continue
            if corner:
                f = found[0]
                if len(f.swings) != 1 or not 0.55 <= f.end - f.start <= 1.2:
                    continue
                if f.swings[0].score < 0.8 or min(abs(d[0]), abs(d[1])) > 0.1:
                    continue
            elif any(f.kind == "garage" or f.kind == "door" and not f.swings and gap > 1.4 for f in found):
                continue
            hit = (round(end[0], 3), round(end[1], 3))
            if e == 0:
                w.start = hit
            else:
                w.end = hit
            for f in found:
                m = 0.5 * (f.start + f.end)
                out.append((f, (tip[0] + d[0] * m, tip[1] + d[1] * m), w.id))
    return out


def _swing_setting(swings: List[Swing], wall: WallSegment, pixels_per_meter: float) -> str:
    """
    The door's swing in terms of its wall: the hinge is "left" at the wall's start, and the leaf
    opens "out" towards the wall's normal (-dy, dx).
    """
    if not swings:
        return "left_in"
    if len(swings) == 2:
        return "double"
    s = swings[0]
    dx, dy = wall.end[0] - wall.start[0], wall.end[1] - wall.start[1]
    left = (s.shut[0] - s.hinge[0]) * dx + (s.shut[1] - s.hinge[1]) * dy > 0
    out = (s.opened[0] - s.hinge[0]) * -dy + (s.opened[1] - s.hinge[1]) * dx > 0
    return f"{'left' if left else 'right'}_{'out' if out else 'in'}"


def _bridge_collinear_opening_gaps(
    plan: ProcessedPlan,
    walls: List[WallSegment],
    pixels_per_meter: float,
    config: ArchitecturalConfig,
) -> Tuple[List[WallSegment], List[DoorElement], List[WindowElement]]:
    """
    Join collinear wall pieces separated by a gap only when the gap is explained by
    drawing evidence (glazing lines -> window, swing arc or door-sized gap -> door).
    Unexplained gaps (open-plan boundaries, archways wider than a door) stay open so
    the 3D model does not invent solid walls that are not on the drawing.
    """
    from app.recognition.wall_detector import classify_exterior_walls
    walls_copy = [w.model_copy() for w in walls]
    classify_exterior_walls(walls_copy)
    # Openings are tracked by absolute position until the end, then bound to walls
    pending: List[Tuple[Found, Tuple[float, float], str]] = []
    rejected: set = set()

    changed = True
    while changed:
        changed = False
        n = len(walls_copy)
        for i in range(n):
            wi = walls_copy[i]
            li = LineString([wi.start, wi.end])
            L = li.length
            if L < 0.1:
                continue
            ang_i = _wall_angle_deg(wi)
            ux, uy = (wi.end[0] - wi.start[0]) / L, (wi.end[1] - wi.start[1]) / L
            nx, ny = -uy, ux

            candidates = []
            for j in range(n):
                if j == i:
                    continue
                wj = walls_copy[j]
                if (wi.id, wj.id) in rejected:
                    continue
                ang_j = _wall_angle_deg(wj)
                diff = min(abs(ang_i - ang_j), 180.0 - abs(ang_i - ang_j))
                if diff > 6.0:
                    continue
                lj = LineString([wj.start, wj.end])
                if lj.length < 0.1:
                    continue
                perp1 = abs((wj.start[0] - wi.start[0]) * nx + (wj.start[1] - wi.start[1]) * ny)
                perp2 = abs((wj.end[0] - wi.start[0]) * nx + (wj.end[1] - wi.start[1]) * ny)
                if max(perp1, perp2) > max(0.06, min(0.22, 0.6 * max(wi.thickness, wj.thickness))):
                    continue
                p_ja = (wj.start[0] - wi.start[0]) * ux + (wj.start[1] - wi.start[1]) * uy
                p_jb = (wj.end[0] - wi.start[0]) * ux + (wj.end[1] - wi.start[1]) * uy
                lo_j, hi_j = min(p_ja, p_jb), max(p_ja, p_jb)
                if lo_j > L - 0.05 and hi_j > L + 0.1:
                    g0, g1 = L, max(L, lo_j)
                else:
                    continue  # only look forward from wi's end; the pair is seen from the other side too
                gap = g1 - g0
                if gap > 6.4:
                    continue
                if gap > 0.15:
                    gap_line = LineString([
                        (wi.start[0] + (g0 + 0.05) * ux, wi.start[1] + (g0 + 0.05) * uy),
                        (wi.start[0] + (g1 - 0.05) * ux, wi.start[1] + (g1 - 0.05) * uy),
                    ])
                    if any(
                        k not in (i, j) and gap_line.intersects(LineString([wk.start, wk.end]))
                        for k, wk in enumerate(walls_copy)
                    ):
                        continue
                candidates.append((gap, j, g0, g1))

            for gap, j, g0, g1 in sorted(candidates):
                wj = walls_copy[j]
                gs = (wi.start[0] + g0 * ux, wi.start[1] + g0 * uy)
                ge = (wi.start[0] + g1 * ux, wi.start[1] + g1 * uy)
                thick = max(wi.thickness, wj.thickness)
                is_ext = wi.is_exterior or wj.is_exterior
                # A gap the wall mask shows as solid is a skeletonization break, not an opening
                solid = _sample_mask_along_segment(
                    plan.wall_mask,
                    (gs[0] * pixels_per_meter, gs[1] * pixels_per_meter),
                    (ge[0] * pixels_per_meter, ge[1] * pixels_per_meter),
                    max(2, int(0.35 * thick * pixels_per_meter)),
                    step_px=2.0,
                )
                if not solid or sum(solid) / len(solid) >= 0.9:
                    found = []
                elif gap < 0.4:
                    continue
                else:
                    found = _classify_gap(plan, gs, ge, thick, is_ext, pixels_per_meter)
                    if not found:
                        rejected.add((wi.id, wj.id))
                        rejected.add((wj.id, wi.id))
                        continue

                m_start, m_end = _fit_merged_line([wi.start, wi.end, wj.start, wj.end])
                walls_copy[i] = WallSegment(
                    id=wi.id,
                    start=m_start,
                    end=m_end,
                    thickness=round(thick, 3),
                    height=wi.height,
                    floor=wi.floor,
                    is_exterior=is_ext,
                    confidence=min(wi.confidence, wj.confidence),
                    source="detected",
                    flagged=False,
                )
                pending = [(f, mid, wi.id if wid == wj.id else wid) for f, mid, wid in pending]
                for f in found:
                    mid = (gs[0] + ux * 0.5 * (f.start + f.end), gs[1] + uy * 0.5 * (f.start + f.end))
                    pending.append((f, mid, wi.id))
                walls_copy.pop(j)
                changed = True
                break
            if changed:
                break

    _extend_dangling_endpoints(plan, walls_copy, pixels_per_meter)
    pending += _bridge_to_crossing_walls(plan, walls_copy, pixels_per_meter)

    doors: List[DoorElement] = []
    windows: List[WindowElement] = []
    by_id = {w.id: w for w in walls_copy}
    for f, mid, wid in pending:
        kind, width, conf = f.kind, f.end - f.start, f.confidence
        host = by_id.get(wid)
        if host is None:
            continue
        _, ratio = _project_point_on_wall(mid, host)
        if kind == "window":
            windows.append(
                WindowElement(
                    id=f"win_{len(windows) + 1}",
                    wall_id=wid,
                    position_ratio=round(ratio, 3),
                    width=round(min(3.2, max(0.45, width)), 2),
                    height=config.window_height,
                    sill_height=config.window_sill_height,
                    style="casement",
                    floor=0,
                    confidence=conf,
                    source="detected",
                    flagged=conf < 0.8,
                )
            )
        else:
            doors.append(
                DoorElement(
                    id=f"door_{len(doors) + 1}",
                    wall_id=wid,
                    position_ratio=round(ratio, 3),
                    width=round(min(2.6 if kind == "door" else 6.4, max(0.55, width)), 2),
                    height=config.door_height,
                    swing_direction="sliding" if kind == "garage" else _swing_setting(f.swings, host, pixels_per_meter),
                    style=kind if kind in ("garage", "opening") else "standard",
                    floor=0,
                    confidence=conf,
                    source="detected",
                    flagged=conf < 0.8,
                )
            )
    return walls_copy, doors, windows


def detect_openings(
    plan: ProcessedPlan,
    walls: List[WallSegment],
    pixels_per_meter: float,
    config: ArchitecturalConfig,
) -> Tuple[List[WallSegment], List[DoorElement], List[WindowElement]]:
    doors: List[DoorElement] = []
    windows: List[WindowElement] = []

    if not walls:
        return walls, doors, windows

    # 1. DXF / Vector Arc & Window layer detection
    if plan.vector_arcs:
        for arc in plan.vector_arcs:
            # DXF arcs run counter-clockwise from start to end angle
            span = (arc.end_angle_deg - arc.start_angle_deg) % 360.0
            radius_m = arc.radius_px / pixels_per_meter
            if not (0.5 <= radius_m <= 1.6):
                continue
            if not (65.0 <= span <= 115.0):
                continue
            # The arc centre is the hinge. The door leaf closes onto the wall at one
            # of the arc's endpoints, so the opening spans hinge -> that endpoint.
            # (DXF angles are Y-up; plan pixels are Y-down.)
            hx = arc.center_px[0] / pixels_per_meter
            hy = arc.center_px[1] / pixels_per_meter
            ends = [
                (
                    hx + radius_m * math.cos(math.radians(a)),
                    hy - radius_m * math.sin(math.radians(a)),
                )
                for a in (arc.start_angle_deg, arc.end_angle_deg)
            ]

            best_wall = None
            best_dist = 1e9
            best_ratio = 0.5
            for w in walls:
                d_hinge, _ = _project_point_on_wall((hx, hy), w)
                if d_hinge > 0.3:
                    continue
                for ex, ey in ends:
                    d_end, _ = _project_point_on_wall((ex, ey), w)
                    score = d_hinge + d_end
                    if score < best_dist:
                        best_dist = score
                        best_wall = w
                        _, best_ratio = _project_point_on_wall(
                            (0.5 * (hx + ex), 0.5 * (hy + ey)), w
                        )

            if best_wall is not None and best_dist < 0.5:
                doors.append(
                    DoorElement(
                        id=f"door_{len(doors) + 1}",
                        wall_id=best_wall.id,
                        position_ratio=round(best_ratio, 3),
                        width=round(min(1.4, max(0.7, radius_m)), 2),
                        height=config.door_height,
                        swing_direction="left_in",
                        style="standard",
                        floor=0,
                        confidence=0.92,
                        source="detected",
                        flagged=False,
                    )
                )

    if plan.source_format == "dxf" and plan.vector_lines:
        win_lines = [
            vl for vl in plan.vector_lines
            if any(k in vl.layer.upper() for k in ("WIN", "GLAZ"))
        ]
        used_centers: List[Tuple[float, float]] = []
        for vl in win_lines:
            mx = 0.5 * (vl.start_px[0] + vl.end_px[0]) / pixels_per_meter
            my = 0.5 * (vl.start_px[1] + vl.end_px[1]) / pixels_per_meter
            seg_len_m = math.hypot(
                vl.end_px[0] - vl.start_px[0], vl.end_px[1] - vl.start_px[1]
            ) / pixels_per_meter
            if not (0.4 <= seg_len_m <= 3.5):
                continue
            if any(math.hypot(mx - ux, my - uy) < 0.6 for ux, uy in used_centers):
                continue
            best_wall = None
            best_dist = 1e9
            best_ratio = 0.5
            for w in walls:
                d, r = _project_point_on_wall((mx, my), w)
                if d < best_dist:
                    best_dist = d
                    best_wall = w
                    best_ratio = r
            if best_wall is not None and best_dist < 0.35:
                used_centers.append((mx, my))
                windows.append(
                    WindowElement(
                        id=f"win_{len(windows) + 1}",
                        wall_id=best_wall.id,
                        position_ratio=round(best_ratio, 3),
                        width=round(seg_len_m, 2),
                        height=config.window_height,
                        sill_height=config.window_sill_height,
                        style="casement",
                        floor=0,
                        confidence=0.92,
                        source="detected",
                        flagged=False,
                    )
                )
        return walls, doors, windows

    # 2. Raster & PDF: Detect swing arcs + bridge collinear gaps + scan internal gaps
    walls, gap_doors, gap_windows = _bridge_collinear_opening_gaps(
        plan, walls, pixels_per_meter, config
    )
    doors.extend(gap_doors)
    windows.extend(gap_windows)

    # Re-classify exterior walls after gap bridging so all perimeter walls are marked exterior
    from app.recognition.wall_detector import classify_exterior_walls
    classify_exterior_walls(walls)

    # Doors drawn over a wall that has no gap: the swing itself shows where the opening is
    for swing in _find_free_swings(plan, pixels_per_meter):
        hinge, shut = (tuple(v / pixels_per_meter for v in p) for p in (swing.hinge, swing.shut))
        best: Optional[Tuple[float, WallSegment]] = None
        for w in walls:
            reach = w.thickness / 2 + 0.12
            d = max(_project_point_on_wall(p, w)[0] for p in (hinge, shut))
            if d <= reach and (best is None or d < best[0]):
                best = (d, w)
        if best is None:
            continue
        w = best[1]
        mid = (0.5 * (hinge[0] + shut[0]), 0.5 * (hinge[1] + shut[1]))
        _, ratio = _project_point_on_wall(mid, w)
        length = math.hypot(w.end[0] - w.start[0], w.end[1] - w.start[1])
        width = math.hypot(shut[0] - hinge[0], shut[1] - hinge[1])
        taken = any(
            o.wall_id == w.id and abs(o.position_ratio - ratio) * length < 0.5 * (o.width + width)
            for o in (*doors, *windows)
        )
        if not taken:
            doors.append(
                DoorElement(
                    id=f"door_{len(doors) + 1}",
                    wall_id=w.id,
                    position_ratio=round(ratio, 3),
                    width=round(min(1.5, max(0.6, width)), 2),
                    height=config.door_height,
                    swing_direction=_swing_setting([swing], w, pixels_per_meter),  # type: ignore[arg-type]
                    floor=0,
                    confidence=0.86,
                    source="detected",
                )
            )

    # Glazing between two rooms is a sliding or folding door, usually of a wardrobe
    indoors = _between_rooms(walls)
    moved = [w for w in windows if indoors(w.wall_id, w.position_ratio)]
    windows = [w for w in windows if w not in moved]
    for w in moved:
        doors.append(
            DoorElement(
                id=f"door_{len(doors) + 1}",
                wall_id=w.wall_id,
                position_ratio=w.position_ratio,
                width=w.width,
                height=config.door_height,
                swing_direction="sliding",
                confidence=0.7,
                source="detected",
                flagged=True,
            )
        )

    # Windows whose frame is drawn as bold as a wall
    for x1, y1, x2, y2 in plan.glazing:
        width = math.hypot(x2 - x1, y2 - y1) / pixels_per_meter
        mid = ((x1 + x2) / 2 / pixels_per_meter, (y1 + y2) / 2 / pixels_per_meter)
        near = [(d, w, ratio) for w in walls for d, ratio in [_project_point_on_wall(mid, w)] if d <= 0.12]
        if not near or width < 0.4:
            continue
        _, w, ratio = min(near, key=lambda q: q[0])
        if indoors(w.id, ratio):
            continue
        length = math.hypot(w.end[0] - w.start[0], w.end[1] - w.start[1])
        if any(o.wall_id == w.id and abs(o.position_ratio - ratio) * length < 0.4 * (o.width + width) for o in (*doors, *windows)):
            continue
        windows.append(
            WindowElement(
                id=f"win_{len(windows) + 1}",
                wall_id=w.id,
                position_ratio=round(ratio, 3),
                width=round(min(6.0, width), 2),
                height=config.window_height,
                sill_height=config.window_sill_height,
                floor=0,
                confidence=0.85,
                source="detected",
            )
        )

    # Clamp all opening widths to host wall lengths so no invalid openings occur
    wall_len_map = {
        w.id: math.hypot(w.end[0] - w.start[0], w.end[1] - w.start[1])
        for w in walls
    }
    doors = [
        d.model_copy(update={"width": round(min(d.width, max(0.35, wall_len_map[d.wall_id] * 0.88)), 2)})
        for d in doors
        if d.wall_id in wall_len_map and wall_len_map[d.wall_id] >= 0.45
    ]
    windows = [
        win.model_copy(update={"width": round(min(win.width, max(0.35, wall_len_map[win.wall_id] * 0.88)), 2)})
        for win in windows
        if win.wall_id in wall_len_map and wall_len_map[win.wall_id] >= 0.45
    ]

    # Scan along walls for remaining wall_mask gaps (doors)
    strip_px = max(4, int(0.14 * pixels_per_meter))
    for w in walls:
        p1_px = (w.start[0] * pixels_per_meter, w.start[1] * pixels_per_meter)
        p2_px = (w.end[0] * pixels_per_meter, w.end[1] * pixels_per_meter)
        L_px = math.hypot(p2_px[0] - p1_px[0], p2_px[1] - p1_px[1])
        if L_px < 40:
            continue
        w_occ = _sample_mask_along_segment(plan.wall_mask, p1_px, p2_px, strip_px)
        t_occ = _sample_mask_along_segment(plan.thin_mask, p1_px, p2_px, strip_px)
        n_s = len(w_occ)
        if n_s < 8:
            continue
        in_gap = False
        gs = 0
        for k in range(n_s):
            if w_occ[k] == 0 and not in_gap:
                in_gap = True
                gs = k
            elif (w_occ[k] == 1 or k == n_s - 1) and in_gap:
                in_gap = False
                ge = k if w_occ[k] == 1 else k + 1
                if gs <= 1 or ge >= n_s - 1:
                    continue
                gap_m = ((ge - gs) / n_s) * (L_px / pixels_per_meter)
                ratio = ((gs + ge) * 0.5) / n_s
                if 0.5 <= gap_m <= 2.6:
                    thin_ratio = sum(t_occ[gs:ge]) / max(1, ge - gs)
                    dup_door = any(
                        d.wall_id == w.id and abs(d.position_ratio - ratio) < 0.1
                        for d in doors
                    )
                    dup_win = any(
                        win.wall_id == w.id and abs(win.position_ratio - ratio) < 0.1
                        for win in windows
                    )
                    if not dup_door and not dup_win:
                        if w.is_exterior and thin_ratio >= 0.35:
                            windows.append(
                                WindowElement(
                                    id=f"win_{len(windows) + 1}",
                                    wall_id=w.id,
                                    position_ratio=round(ratio, 3),
                                    width=round(gap_m, 2),
                                    height=config.window_height,
                                    sill_height=config.window_sill_height,
                                    style="casement",
                                    floor=0,
                                    confidence=0.84,
                                    source="detected",
                                    flagged=False,
                                )
                            )
                        elif 0.65 <= gap_m <= 1.35:
                            doors.append(
                                DoorElement(
                                    id=f"door_{len(doors) + 1}",
                                    wall_id=w.id,
                                    position_ratio=round(ratio, 3),
                                    width=round(gap_m, 2),
                                    height=config.door_height,
                                    floor=0,
                                    confidence=0.68,
                                    source="detected",
                                    flagged=True,
                                )
                            )

    return walls, doors, windows
