"""
The plan symbols of one storey (walls, door swings, windows, stairs, railings, columns) as plain
polygons and polylines in plan metres. The DXF export, the PDF report and the drawing sheets all
draw from this, so they cannot disagree.
"""
import math
from typing import Any, Dict, List, Tuple

from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import polylabel, unary_union

from app.geometry.mesh import polygons
from app.geometry.stairs import outline, plan_symbol
from app.schemas.iar import IARModel

Pt = Tuple[float, float]
Line = Tuple[str, List[Pt]]  # layer, points


def opening_frame(wall: Any, op: Any) -> Tuple[Pt, Pt, Pt]:
    """Centre, unit direction along the wall, and unit normal of an opening."""
    dx, dy = wall.end[0] - wall.start[0], wall.end[1] - wall.start[1]
    length = math.hypot(dx, dy) or 1.0
    u = (dx / length, dy / length)
    c = (wall.start[0] + dx * op.position_ratio, wall.start[1] + dy * op.position_ratio)
    return c, u, (-u[1], u[0])


def _arc(centre: Pt, start: Pt, end: Pt, radius: float) -> List[Pt]:
    a0 = math.atan2(start[1] - centre[1], start[0] - centre[0])
    a1 = math.atan2(end[1] - centre[1], end[0] - centre[0])
    turn = (a1 - a0 + math.pi) % (2 * math.pi) - math.pi
    return [(centre[0] + radius * math.cos(a0 + turn * k / 12), centre[1] + radius * math.sin(a0 + turn * k / 12)) for k in range(13)]


def door_leaves(wall: Any, door: Any) -> List[Tuple[Pt, Pt, Pt]]:
    """(hinge, free edge when open, free edge when closed) of every swinging leaf."""
    if door.style in ("garage", "opening") or door.swing_direction == "sliding":
        return []
    c, u, n = opening_frame(wall, door)
    h = door.width / 2

    def at(along: float, across: float) -> Pt:
        return c[0] + u[0] * along + n[0] * across, c[1] + u[1] * along + n[1] * across

    if door.swing_direction == "double":
        return [(at(s * h, 0), at(s * h, -h), at(0, 0)) for s in (-1, 1)]
    side = -1 if door.swing_direction.startswith("left") else 1
    out = 1 if door.swing_direction.endswith("out") else -1
    return [(at(side * h, 0), at(side * h, out * door.width), at(-side * h, 0))]


def _door_lines(wall: Any, door: Any) -> List[Line]:
    c, u, n = opening_frame(wall, door)
    h, t = door.width / 2, wall.thickness / 2

    def across(a: float, b: float, off: float) -> List[Pt]:
        return [(c[0] + u[0] * s + n[0] * off, c[1] + u[1] * s + n[1] * off) for s in (a, b)]

    if door.style == "opening":
        return [("hidden", across(-h, h, -t)), ("hidden", across(-h, h, t))]
    if door.style == "garage":
        return [("door", across(-h, h, 0.0)), ("hidden", across(-h, h, -t)), ("hidden", across(-h, h, t))]
    if door.swing_direction == "sliding":
        return [("door", across(-h, 0.05, -t * 0.4)), ("door", across(-0.05, h, t * 0.4))]
    out: List[Line] = []
    for hinge, opened, closed in door_leaves(wall, door):
        out += [("door", [hinge, opened]), ("swing", _arc(hinge, closed, opened, math.dist(hinge, opened)))]
    return out


def label_point(room: Any, obstacles: Any) -> Pt:
    """The spot in a room with the most space around it, clear of stairs, columns and open doors."""
    shape = Polygon(room.polygon).buffer(0)
    free = max(polygons(shape.difference(obstacles)) or [shape], key=lambda p: p.area)
    spot = polylabel(free, 0.1) if free.area > 0.3 * shape.area else shape.representative_point()
    return spot.x, spot.y


def storey_symbols(iar: IARModel, floor: int) -> Dict[str, Any]:
    """
    {"walls": by id, "wall_polys", "column_polys", "lines", "leaves", "doors", "windows", "rooms"}
    of a storey. "rooms" are (room, label position); "leaves" are the swinging door leaves, for formats that can draw true arcs.
    Line layers: door, swing, window, stair, railing, hidden.
    """
    walls = [w for w in iar.storey("walls", floor) if w.start != w.end]
    ids = {w.id: w for w in walls}
    doors = [d for d in iar.storey("doors", floor) if d.wall_id in ids]
    windows = [w for w in iar.storey("windows", floor) if w.wall_id in ids and ids[w.wall_id].kind == "wall"]

    def strip(w: Any) -> Polygon:
        return LineString([w.start, w.end]).buffer(w.thickness / 2, cap_style=3, join_style=2)

    cuts = []
    for op in [*doors, *windows]:
        c, u, _ = opening_frame(ids[op.wall_id], op)
        h = op.width / 2
        line = LineString([(c[0] - u[0] * h, c[1] - u[1] * h), (c[0] + u[0] * h, c[1] + u[1] * h)])
        cuts.append(line.buffer(ids[op.wall_id].thickness / 2 + 0.01, cap_style=2))
    gaps = unary_union([Polygon()] + cuts)
    solid = unary_union([Polygon()] + [strip(w) for w in walls if w.kind == "wall"]).difference(gaps)
    low = unary_union([Polygon()] + [strip(w) for w in walls if w.kind != "wall"]).difference(gaps).difference(solid)

    lines: List[Line] = [("railing", list(ring.coords)) for p in polygons(low) for ring in (p.exterior, *p.interiors)]
    for s in iar.storey("staircases", floor):
        if len(s.polygon) < 3:
            continue
        treads, walk = plan_symbol(s)
        lines += [("stair", list(edge)) for edge in treads]
        (ax, ay), (bx, by) = walk[-2], walk[-1]
        angle = math.atan2(by - ay, bx - ax)
        head = [(bx + 0.22 * math.cos(angle + t), by + 0.22 * math.sin(angle + t)) for t in (2.6, -2.6)]
        lines += [("stair", walk), ("stair", [head[0], (bx, by), head[1]])]
    for d in doors:
        lines += _door_lines(ids[d.wall_id], d)
    for win in windows:
        wall = ids[win.wall_id]
        c, u, n = opening_frame(wall, win)
        h, t = win.width / 2, wall.thickness / 2
        for off in (-t, 0.0, t):
            lines.append(("window", [(c[0] + s * u[0] * h + n[0] * off, c[1] + s * u[1] * h + n[1] * off) for s in (-1, 1)]))

    columns = []
    for col in iar.storey("columns", floor):
        (x, y), r = col.position, col.size / 2
        columns.append(Point(x, y).buffer(r, quad_segs=8) if col.shape == "round" else box(x - r, y - r, x + r, y + r))
    leaves = [leaf for d in doors for leaf in door_leaves(ids[d.wall_id], d)]
    swings = [Polygon([hinge, *_arc(hinge, closed, opened, math.dist(hinge, opened))]).buffer(0) for hinge, opened, closed in leaves]
    obstacles = unary_union(
        [Polygon()] + columns + swings + [outline(s) for s in iar.storey("staircases", floor) if len(s.polygon) >= 3]
    )
    rooms = [r for r in iar.storey("rooms", floor) if len(r.polygon) >= 3]
    return {
        "walls": ids, "wall_polys": polygons(solid), "column_polys": columns, "lines": lines,
        "leaves": leaves,
        "doors": doors, "windows": windows,
        "rooms": [(r, label_point(r, obstacles)) for r in rooms],
    }
