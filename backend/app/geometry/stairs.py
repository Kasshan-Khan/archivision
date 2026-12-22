"""
Staircases: straight, L-shaped, U-shaped and spiral flights inside a rectangle on the plan.

Everything starts from the treads, a list of (outline, share of the climb reached on it). The 3D
model, the plan symbol, the opening in the floor above and walking on the stairs all use them.
"""
import math
from typing import Any, Dict, List, Tuple

from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

from app.geometry.mesh import Mesh, beam, merge, prism

Pt = Tuple[float, float]
Tread = Tuple[List[Pt], float]

UP = {"north": (0.0, -1.0), "south": (0.0, 1.0), "east": (1.0, 0.0), "west": (-1.0, 0.0)}
STEPS_PER_TURN = 14  # keeps about 2.4 m of headroom under the turn above
POLE = 0.07
WAIST = 0.2  # thickness of the flight under the steps
SPIRAL_TREAD = 0.06


def bounds(stair: Any) -> Tuple[float, float, float, float]:
    xs, ys = [p[0] for p in stair.polygon], [p[1] for p in stair.polygon]
    return min(xs), min(ys), max(xs), max(ys)


def flight_width(stair: Any) -> float:
    """Clear width of the flights, in metres."""
    x0, y0, x1, y1 = bounds(stair)
    across, along = (x1 - x0, y1 - y0) if stair.direction in ("north", "south") else (y1 - y0, x1 - x0)
    if stair.shape == "u_shaped":
        return (across - min(0.1, across * 0.05)) / 2
    if stair.shape == "l_shaped":
        return min(1.2, 0.45 * min(across, along))
    if stair.shape == "spiral":
        return min(across, along) / 2 - POLE
    return across


def _flights(stair: Any) -> List[List[Tuple[Pt, Pt, Pt, Pt]]]:
    """
    Steps of every flight as quads in a local frame: u to the right, v ahead, for someone about to
    climb. Each quad runs (left front, right front, right back, left back) seen while climbing it.
    Landings are flights of one step.
    """
    x0, y0, x1, y1 = bounds(stair)
    w, d = (x1 - x0, y1 - y0) if stair.direction in ("north", "south") else (y1 - y0, x1 - x0)
    n, fw = stair.steps, flight_width(stair)

    def ahead(u0: float, u1: float, v0: float, v1: float, count: int):
        s = (v1 - v0) / count
        return [((u0, v0 + k * s), (u1, v0 + k * s), (u1, v0 + (k + 1) * s), (u0, v0 + (k + 1) * s)) for k in range(count)]

    if stair.shape == "u_shaped" and n >= 4:
        landing = min(max(fw, 0.6), d * 0.5)
        first = math.ceil((n - 1) / 2)
        back = [((w, b), (w - fw, b), (w - fw, a), (w, a)) for (_, a), (_, b) in
                ((q[0], q[3]) for q in ahead(0, 1, 0, d - landing, n - 1 - first))][::-1]
        flights = [ahead(0, fw, 0, d - landing, first), ahead(0, w, d - landing, d, 1), back]
    elif stair.shape == "l_shaped" and n >= 4:
        run1, run2 = d - fw, w - fw
        first = min(n - 2, max(1, round((n - 1) * run1 / max(run1 + run2, 1e-6))))
        s = run2 / (n - 1 - first)
        turned = [((fw + k * s, d), (fw + k * s, d - fw), (fw + (k + 1) * s, d - fw), (fw + (k + 1) * s, d)) for k in range(n - 1 - first)]
        flights = [ahead(0, fw, 0, run1, first), ahead(0, fw, run1, d, 1), turned]
    else:
        flights = [ahead(0, w, 0, d, n)]
    if stair.turn == "left" and stair.shape != "straight":
        flights = [[tuple((w - u, v) for u, v in (q[1], q[0], q[3], q[2])) for q in f] for f in flights]  # type: ignore[misc]

    dx, dy = UP[stair.direction]
    ox = (x0 + x1) / 2 - dx * d / 2 + dy * w / 2
    oy = (y0 + y1) / 2 - dy * d / 2 - dx * w / 2
    return [[tuple((ox + dx * v - dy * u, oy + dy * v + dx * u) for u, v in q) for q in f] for f in flights]  # type: ignore[misc]


def _spiral(stair: Any) -> Tuple[Pt, float, List[Tuple[float, float]]]:
    """Centre, radius and the (from, to) angles of every tread; the last one faces `direction`."""
    x0, y0, x1, y1 = bounds(stair)
    step = 2 * math.pi / STEPS_PER_TURN * (1 if stair.turn == "right" else -1)
    dx, dy = UP[stair.direction]
    last = math.atan2(dy, dx) + step / 2
    angles = [(last - step * (stair.steps - k), last - step * (stair.steps - k - 1)) for k in range(stair.steps)]
    return ((x0 + x1) / 2, (y0 + y1) / 2), min(x1 - x0, y1 - y0) / 2, angles


def treads(stair: Any) -> List[Tread]:
    """Outline of every step from the bottom up, and the share of the climb reached on it."""
    n = stair.steps
    if stair.shape == "spiral":
        (cx, cy), r, angles = _spiral(stair)
        out = []
        for k, (a, b) in enumerate(angles):
            arc = [a + (b - a) * i / 3 for i in range(4)]
            ring = [(cx + r * math.cos(t), cy + r * math.sin(t)) for t in arc]
            ring += [(cx + POLE * 0.7 * math.cos(t), cy + POLE * 0.7 * math.sin(t)) for t in reversed(arc)]
            out.append((ring, (k + 1) / n))
        return out
    quads = [list(q) for f in _flights(stair) for q in f]
    return [(q, (k + 1) / n) for k, q in enumerate(quads)]


def outline(stair: Any) -> Polygon:
    """The opening a staircase needs in the floor above it."""
    if stair.shape == "spiral":
        (cx, cy), r, _ = _spiral(stair)
        return Point(cx, cy).buffer(r + 0.03, quad_segs=8)
    if stair.shape == "u_shaped":
        x0, y0, x1, y1 = bounds(stair)
        return Polygon([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])
    shape = unary_union([Polygon(q).buffer(0.002, join_style=2) for q, _ in treads(stair)])
    return shape if isinstance(shape, Polygon) else shape.convex_hull


def arrival_edge(stair: Any) -> LineString:
    """The edge where someone steps from the last tread onto the floor above."""
    if stair.shape == "spiral":
        (cx, cy), r, angles = _spiral(stair)
        a, b = angles[-1]
        # Wide enough to walk through
        mid, half = (a + b) / 2, max(abs(b - a) / 2, min(0.45 / r, 1.2))
        return LineString([(cx + r * math.cos(mid + half * k / 4), cy + r * math.sin(mid + half * k / 4)) for k in range(-4, 5)])
    last = _flights(stair)[-1][-1]
    return LineString([last[2], last[3]])


def plan_symbol(stair: Any) -> Tuple[List[Tuple[Pt, Pt]], List[Pt]]:
    """Lines of the plan symbol and the walking line, which ends where the stairs arrive."""
    lines: Dict[tuple, Tuple[Pt, Pt]] = {}
    for ring, _ in treads(stair):
        for a, b in zip(ring, ring[1:] + ring[:1]):
            key = tuple(sorted(((round(a[0], 3), round(a[1], 3)), (round(b[0], 3), round(b[1], 3)))))
            if math.dist(a, b) > 0.02:
                lines[key] = (a, b)
    if stair.shape == "spiral":
        (cx, cy), r, angles = _spiral(stair)
        walk = [(cx + 0.65 * r * math.cos(t), cy + 0.65 * r * math.sin(t)) for t in [a for a, _ in angles] + [angles[-1][1]]]
    else:
        flights = _flights(stair)
        walk = []
        for flight in flights[::2]:  # the middle one is the landing
            front, back = flight[0], flight[-1]
            start = ((front[0][0] + front[1][0]) / 2, (front[0][1] + front[1][1]) / 2)
            end = ((back[2][0] + back[3][0]) / 2, (back[2][1] + back[3][1]) / 2)
            if len(flights) == 3:
                # Turn in the middle of the landing
                half = math.dist(flights[1][0][0], flights[1][0][3]) / 2 / max(math.dist(start, end), 1e-6)
                step = ((end[0] - start[0]) * half, (end[1] - start[1]) * half)
                if walk:
                    walk += [(start[0] - step[0], start[1] - step[1]), start, end]
                else:
                    walk = [start, end, (end[0] + step[0], end[1] + step[1])]
            else:
                walk = [start, end]
    return list(lines.values()), walk


def stair_mesh(stair: Any, y0: float, height: float) -> Mesh:
    """The steps as a solid flight, or as separate treads around a pole for spiral stairs."""
    riser = height / stair.steps
    parts: List[Mesh] = []
    for ring, share in treads(stair):
        top = y0 + height * share
        thick = SPIRAL_TREAD if stair.shape == "spiral" else riser + WAIST
        low = max(y0, top - thick)
        poly = Polygon(ring).buffer(0)
        parts.append(prism(poly, lambda x, z, v=low: v, lambda x, z, v=top: v))
    if stair.shape == "spiral":
        (cx, cy), _, _ = _spiral(stair)
        parts.append(prism(Point(cx, cy).buffer(POLE, quad_segs=4), lambda x, z: y0, lambda x, z: y0 + height + 1.0))
    return merge(parts)


def handrails(stair: Any, y0: float, height: float, walls: Any, rail: float) -> List[List[Tuple[float, float, float]]]:
    """Sloping lines (at foot height) along the sides of the flights that have no wall beside them."""
    lines: List[List[Tuple[float, float, float]]] = []
    riser = height / stair.steps
    if stair.shape == "spiral":
        (cx, cy), r, angles = _spiral(stair)
        points = [(cx + (r - 0.04) * math.cos((a + b) / 2), y0 + riser * (k + 1), cy + (r - 0.04) * math.sin((a + b) / 2))
                  for k, (a, b) in enumerate(angles)]
        return [points]
    done = 0
    flights = _flights(stair)
    for flight in flights:
        n = len(flight)
        landing = len(flights) == 3 and flight is flights[1]
        if not landing:
            for i, j in ((0, 3), (1, 2)):  # left and right side
                a, b = flight[0][i], flight[-1][j]
                centre = flight[0][1 - i]
                # Keep the rail just inside the flight
                inset = 0.04 / max(math.dist(a, centre), 1e-6)
                off = ((centre[0] - a[0]) * inset, (centre[1] - a[1]) * inset)
                p, q = (a[0] + off[0], a[1] + off[1]), (b[0] + off[0], b[1] + off[1])
                if walls is not None and not walls.is_empty and LineString([p, q]).interpolate(0.5, normalized=True).distance(walls) < 0.3:
                    continue
                lines.append([(p[0], y0 + riser * (done + 0.5), p[1]), (q[0], y0 + riser * (done + n + 0.5), q[1])])
        done += n
    return lines


def railing_mesh(points: List[Tuple[float, float, float]], height: float, spacing: float = 0.12) -> Mesh:
    """Posts, a handrail and thin bars along a line given at foot height."""
    parts: List[Mesh] = []
    for a, b in zip(points, points[1:]):
        length = math.hypot(b[0] - a[0], b[2] - a[2])
        if length < 0.05:
            continue

        def at(t: float, up: float) -> Tuple[float, float, float]:
            return a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t + up, a[2] + (b[2] - a[2]) * t

        parts.append(beam(at(0, height - 0.025), at(1, height - 0.025), 0.05))
        parts.append(beam(at(0, 0.1), at(1, 0.1), 0.03))
        posts = max(1, math.ceil(length / 1.5))
        for k in range(posts + 1):
            parts.append(beam(at(k / posts, 0), at(k / posts, height - 0.03), 0.045))
        bars = max(1, round(length / spacing))
        for k in range(1, bars):
            parts.append(beam(at(k / bars, 0.1), at(k / bars, height - 0.03), 0.014))
    return merge(parts)
