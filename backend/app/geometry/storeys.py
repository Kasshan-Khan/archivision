"""
Storeys: moving, scaling and lining up the elements of one floor of a building.

All floors share one coordinate frame in metres, that of the ground-floor drawing. A floor
with its own drawing has a FloorPlan entry whose `offset` says where that drawing's top-left
corner lies in the shared frame: building = pixels / pixels_per_meter + offset.
"""
from typing import Any, List, Tuple

from shapely.geometry import LineString, Polygon
from shapely.ops import unary_union

from app.schemas.iar import IARModel

KINDS = ("walls", "doors", "windows", "rooms", "staircases", "columns", "dimensions")
MATCH_TOLERANCE = 0.12
STAIR_BONUS = 3.0  # lining up a staircase counts as much as this many metres of wall

Vec = Tuple[float, float]


def _r(v: float) -> float:
    return round(v, 3)


def transform_elements(elements: List[Any], factor: float, delta: Vec) -> List[Any]:
    """Copies with positions mapped to p * factor + delta. Measured sizes follow the scale."""
    def m(p: Vec) -> Vec:
        return (_r(p[0] * factor + delta[0]), _r(p[1] * factor + delta[1]))

    out = []
    for e in elements:
        patch: dict = {}
        if hasattr(e, "start"):
            patch = {"start": m(e.start), "end": m(e.end)}
            if factor != 1 and e.source == "detected":
                patch["thickness"] = _r(max(0.05, min(1.0, e.thickness * factor)))
        elif hasattr(e, "polygon"):
            patch = {"polygon": [m(p) for p in e.polygon]}
            if factor != 1 and hasattr(e, "area_sqm"):
                patch["area_sqm"] = round(e.area_sqm * factor**2, 2)
        elif hasattr(e, "position"):
            patch = {"position": m(e.position)}
        elif hasattr(e, "wall_id") and factor != 1 and e.source == "detected":
            lo, hi = (0.25, 5.5) if hasattr(e, "sill_height") else (0.35, 7.0)
            patch = {"width": round(max(lo, min(hi, e.width * factor)), 2)}
        out.append(e.model_copy(update=patch))
    return out


def transform_floor(iar: IARModel, floor: int, factor: float, delta: Vec) -> None:
    for kind in KINDS:
        items = getattr(iar, kind)
        moved = iter(transform_elements([e for e in items if e.floor == floor], factor, delta))
        setattr(iar, kind, [next(moved) if e.floor == floor else e for e in items])
    plan = iar.floor_plan(floor)
    if plan:
        plan.offset = (_r(plan.offset[0] * factor + delta[0]), _r(plan.offset[1] * factor + delta[1]))
        plan.scale.pixels_per_meter = round(plan.scale.pixels_per_meter / factor, 3)


def without_floor(iar: IARModel, floor: int) -> IARModel:
    """The same building with one floor's drawing and elements taken out."""
    prefix = floor_prefix(floor)
    return iar.model_copy(deep=True, update={
        **{k: [e for e in getattr(iar, k) if e.floor != floor] for k in KINDS},
        "floor_plans": [p for p in iar.floor_plans if p.floor != floor],
        "warnings": [w for w in iar.warnings if not w.startswith(prefix)],
    })


def rail_balconies(iar: IARModel, floor: int) -> List[str]:
    """
    Turn the outer walls of an upper floor's balconies into railings, in place. A wall counts when it
    runs along a balcony and no other room touches it. Returns the names of the balconies changed.
    """
    rooms = [(r, Polygon(r.polygon).buffer(0)) for r in iar.rooms if r.floor == floor and len(r.polygon) >= 3]
    changed = []
    for room, shape in rooms:
        if room.room_type != "balcony":
            continue
        edge = shape.exterior.buffer(0.2)
        others = unary_union([Polygon()] + [p for r, p in rooms if r is not room])
        found = False
        for w in iar.walls:
            if w.floor != floor or w.kind != "wall" or w.source == "user" or w.start == w.end:
                continue
            line = LineString([w.start, w.end])
            if edge.intersection(line).length > 0.8 * line.length and line.buffer(0.2).intersection(others).area < 0.05 * line.length:
                w.kind = "railing"
                found = True
        if found:
            changed.append(room.name)
    return changed


def floor_prefix(floor: int) -> str:
    return f"Floor {floor + 1}: "


def bbox(walls: List[Any]) -> Tuple[float, float, float, float]:
    xs = [p[0] for w in walls for p in (w.start, w.end)]
    ys = [p[1] for w in walls for p in (w.start, w.end)]
    return min(xs), min(ys), max(xs), max(ys)


def _lines(walls: List[Any], axis: int) -> List[Tuple[float, float, float]]:
    """Walls perpendicular to `axis` as (position on axis, from, to)."""
    out = []
    for w in walls:
        along = abs(w.end[1 - axis] - w.start[1 - axis])
        if along > 0.4 and abs(w.end[axis] - w.start[axis]) < 0.05 * along:
            a, b = sorted((w.start[1 - axis], w.end[1 - axis]))
            out.append(((w.start[axis] + w.end[axis]) / 2, a, b))
    return out


def _matches(base, upper, shift: float, cross: float):
    """(overlap length, residual) of every pair of walls that would sit on top of each other."""
    for pos, a, b in upper:
        best = (0.0, 0.0)
        for bpos, ba, bb in base:
            res = bpos - (pos + shift)
            if abs(res) <= MATCH_TOLERANCE:
                best = max(best, (min(b + cross, bb) - max(a + cross, ba), res))
        if best[0] > 0:
            yield best


def _centre(poly) -> Vec:
    xs, ys = [p[0] for p in poly], [p[1] for p in poly]
    return (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2


def best_offset(base_walls, walls, base_stairs=(), stairs=()) -> Tuple[Vec, float]:
    """
    Shift that puts as much wall as possible (and the staircase) on top of the floor below.
    Returns the shift and the share of wall length that lands on a wall below, 0..1.
    """
    if not base_walls or not walls:
        return (0.0, 0.0), 0.0
    b, u = bbox(base_walls), bbox(walls)
    base_l, up_l = [_lines(base_walls, k) for k in (0, 1)], [_lines(walls, k) for k in (0, 1)]
    stair_shifts = [
        (c[0] - d[0], c[1] - d[1])
        for c in (_centre(s.polygon) for s in base_stairs) for d in (_centre(s.polygon) for s in stairs)
    ]

    candidates = []
    for k in (0, 1):
        edges = [b[k] - u[k], b[k + 2] - u[k + 2], (b[k] + b[k + 2] - u[k] - u[k + 2]) / 2]
        pairs = {_r(p - q) for p, _, _ in base_l[k] for q, _, _ in up_l[k]}

        def rough(s: float, k=k) -> float:
            return sum(
                max((min(t - f, bt - bf) for p, bf, bt in base_l[k] if abs(p - q - s) <= MATCH_TOLERANCE), default=0.0)
                for q, f, t in up_l[k]
            )

        candidates.append(edges + [s[k] for s in stair_shifts] + sorted(pairs, key=rough, reverse=True)[:8])

    total = sum(t - f for lines in up_l for _, f, t in lines) or 1.0
    width, depth = max(u[2] - u[0], 0.1), max(u[3] - u[1], 0.1)

    def score(dx: float, dy: float) -> float:
        walls_on_walls = sum(o for o, _ in _matches(base_l[0], up_l[0], dx, dy)) + sum(
            o for o, _ in _matches(base_l[1], up_l[1], dy, dx)
        )
        supported = max(0.0, min(u[2] + dx, b[2]) - max(u[0] + dx, b[0])) * max(
            0.0, min(u[3] + dy, b[3]) - max(u[1] + dy, b[1])
        ) / (width * depth)
        on_stairs = any(abs(dx - sx) < 0.35 and abs(dy - sy) < 0.35 for sx, sy in stair_shifts)
        return walls_on_walls + 0.4 * total * supported + STAIR_BONUS * on_stairs

    dx, dy = max(((x, y) for x in candidates[0] for y in candidates[1]), key=lambda s: score(*s))
    mx, my = list(_matches(base_l[0], up_l[0], dx, dy)), list(_matches(base_l[1], up_l[1], dy, dx))
    matched = sum(o for o, _ in mx) + sum(o for o, _ in my)
    # Average out the small remaining differences between matched walls
    if mx:
        dx += sum(o * r for o, r in mx) / sum(o for o, _ in mx)
    if my:
        dy += sum(o * r for o, r in my) / sum(o for o, _ in my)
    return (_r(dx), _r(dy)), min(1.0, matched / total)


def align_floor(iar: IARModel, floor: int) -> float:
    """Line a floor up with the one below it, in place. Returns the matched share of its walls."""
    delta, quality = best_offset(
        iar.storey("walls", floor - 1), [w for w in iar.walls if w.floor == floor],
        iar.storey("staircases", floor - 1), [s for s in iar.staircases if s.floor == floor],
    )
    if delta != (0.0, 0.0):
        transform_floor(iar, floor, 1.0, delta)
    plan = iar.floor_plan(floor)
    if plan:
        plan.offset_source = "estimated"
    return quality


def calibrate_floor(iar: IARModel, floor: int, new_ppm: float) -> None:
    """Apply a measured scale to one drawing, and to the floors that depend on it, in place."""
    plan = iar.floor_plan(floor)
    if plan:
        factor = plan.scale.pixels_per_meter / new_ppm
        walls = [w for w in iar.walls if w.floor == floor]
        x0, y0, x1, y1 = bbox(walls) if walls else (0.0, 0.0, 0.0, 0.0)
        # Grow around the middle of the floor so that it stays where it was put
        transform_floor(iar, floor, factor, ((x0 + x1) / 2 * (1 - factor), (y0 + y1) / 2 * (1 - factor)))
        plan.scale.pixels_per_meter = round(new_ppm, 3)
        moved = [floor]
    else:
        factor = iar.scale.pixels_per_meter / new_ppm
        for f in {e.floor for k in KINDS for e in getattr(iar, k)} | {0}:
            upper = iar.floor_plan(f)
            if upper is None or upper.scale.source == "estimated":
                # Editable copies share this drawing; estimated scales were derived from it
                transform_floor(iar, f, factor, (0.0, 0.0))
            else:
                walls = [w for w in iar.walls if w.floor == f]
                x0, y0, x1, y1 = bbox(walls) if walls else (0.0, 0.0, 0.0, 0.0)
                transform_floor(iar, f, 1.0, ((x0 + x1) / 2 * (factor - 1), (y0 + y1) / 2 * (factor - 1)))
        iar.bounds_meters = tuple(_r(v * factor) for v in iar.bounds_meters)  # type: ignore[assignment]
        iar.scale.pixels_per_meter = round(new_ppm, 3)
        moved = [0]
    for p in sorted(iar.floor_plans, key=lambda p: p.floor):
        if p.offset_source == "estimated" and p.floor >= min(moved) and p.floor > 0:
            align_floor(iar, p.floor)
