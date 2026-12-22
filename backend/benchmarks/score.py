"""Compare a recognised plan with the known house."""
import math
from typing import Dict, List, Tuple

from shapely.geometry import LineString, Polygon, box
from shapely.ops import unary_union

from benchmarks.plans import House


def _f1(hit: int, truth: int, found: int) -> float:
    return 0.0 if hit == 0 else 2 * hit / (truth + found)


def score(iar, house: House) -> Dict[str, float]:
    if not iar.walls:
        return {"walls": 0.0, "doors": 0.0, "windows": 0.0, "rooms": 0.0, "names": 0.0, "scale_error": 1.0, "door_width_error": 1.0, "window_width_error": 1.0}
    # Sizes are judged in the model's own metres. The position on the sheet carries no meaning,
    # so the outer corners of the two houses are put on top of each other first.
    xs = [p[0] for w in iar.walls for p in (w.start, w.end)]
    ys = [p[1] for w in iar.walls for p in (w.start, w.end)]
    scale = ((max(xs) - min(xs)) / house.size[0] + (max(ys) - min(ys)) / house.size[1]) / 2 or 1e-6
    x0, y0 = min(xs), min(ys)
    to = lambda p: ((p[0] - x0) / scale, (p[1] - y0) / scale)  # noqa: E731

    found = unary_union([LineString([to(w.start), to(w.end)]) for w in iar.walls])
    truth = unary_union([LineString([w.a, w.b]) for w in house.walls])
    recall = truth.intersection(found.buffer(0.15)).length / truth.length
    precision = found.intersection(truth.buffer(0.15)).length / found.length

    lines = {w.id: (to(w.start), to(w.end)) for w in iar.walls}

    def match(items, kind: str) -> Tuple[float, List[float]]:
        want = [o for o in house.openings if o.kind == kind]
        spots = []
        for it in items:
            (ax, ay), (bx, by) = lines[it.wall_id]
            spots.append((ax + (bx - ax) * it.position_ratio, ay + (by - ay) * it.position_ratio, it.width))
        used, errors = set(), []
        for o in want:
            near = [
                (math.hypot(x - o.centre[0], y - o.centre[1]), k)
                for k, (x, y, _) in enumerate(spots) if k not in used
            ]
            if near and min(near)[0] <= 0.35:
                k = min(near)[1]
                used.add(k)
                errors.append(abs(spots[k][2] / scale - o.width))
        return _f1(len(used), len(want), len(items)), errors

    doors, door_err = match(iar.doors, "door")
    windows, win_err = match(iar.windows, "window")

    polys = []
    for r in iar.rooms:
        p = Polygon([to(q) for q in r.polygon])
        polys.append((r.name, p if p.is_valid else p.buffer(0)))
    good = 0
    for rect in house.rooms.values():
        want = box(*rect)
        best = max((want.intersection(p).area / want.union(p).area for _, p in polys), default=0)
        good += best >= 0.85
    named = sum(
        1 for name, rect in house.rooms.items()
        if any(n.lower() == name.lower() and box(*rect).intersects(p.representative_point()) for n, p in polys)
    )
    return {
        "walls": round(2 * recall * precision / max(recall + precision, 1e-9), 3),
        "doors": round(doors, 3),
        "windows": round(windows, 3),
        "rooms": round(_f1(good, len(house.rooms), len(polys)), 3),
        "names": round(named / len(house.rooms), 3),
        "scale_error": round(abs(scale - 1), 3),
        "door_width_error": round(sum(door_err) / len(door_err), 3) if door_err else 1.0,
        "window_width_error": round(sum(win_err) / len(win_err), 3) if win_err else 1.0,
    }
