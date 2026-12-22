"""
Basic design checks: room sizes, doors, stairs, railings and window area against limits.

The limits are common starting values for houses, not the rules of any country, and every one can
be changed. The result is guidance; it does not replace a check against the local building code.
"""
import math
from typing import Any, Dict, List, Optional, Tuple

from shapely.geometry import LineString, Point, Polygon
from shapely.ops import polylabel, unary_union

from app.geometry.mesh import polygons
from app.geometry.plan_symbols import opening_frame, storey_symbols
from app.geometry.reconstructor import open_air_rooms, storey_stairs
from app.geometry.stairs import STEPS_PER_TURN, bounds, flight_width, treads
from app.schemas.iar import IARModel

# key: (group, label, unit, starting value, "min" or "max")
LIMITS: Dict[str, Tuple[str, str, str, float, str]] = {
    "living_area": ("Rooms", "Living room area", "m²", 12.0, "min"),
    "bedroom_area": ("Rooms", "Bedroom area", "m²", 7.5, "min"),
    "kitchen_area": ("Rooms", "Kitchen area", "m²", 5.0, "min"),
    "bathroom_area": ("Rooms", "Bathroom area", "m²", 1.8, "min"),
    "room_width": ("Rooms", "Width of living rooms and bedrooms", "m", 2.4, "min"),
    "hallway_width": ("Rooms", "Hallway width", "m", 0.9, "min"),
    "ceiling_height": ("Rooms", "Ceiling height", "m", 2.4, "min"),
    "window_share": ("Windows", "Window area as a share of the floor", "%", 10.0, "min"),
    "entrance_width": ("Doors", "Entrance door width", "m", 0.9, "min"),
    "door_width": ("Doors", "Room door width", "m", 0.75, "min"),
    "bathroom_door_width": ("Doors", "Bathroom door width", "m", 0.7, "min"),
    "door_height": ("Doors", "Door height", "m", 2.0, "min"),
    "stair_riser": ("Stairs", "Height of a step", "m", 0.19, "max"),
    "stair_going": ("Stairs", "Depth of a step", "m", 0.25, "min"),
    "stair_width": ("Stairs", "Stair width", "m", 0.9, "min"),
    "railing_height": ("Railings", "Railing height", "m", 1.0, "min"),
}
AREA_LIMITS = {"living_room": "living_area", "bedroom": "bedroom_area", "kitchen": "kitchen_area", "bathroom": "bathroom_area"}
WIDTH_LIMITS = {"living_room": "room_width", "bedroom": "room_width", "hallway": "hallway_width"}
DAYLIT = ("living_room", "bedroom", "kitchen", "dining", "office")


def clear_width(shape: Any) -> float:
    """The widest circle that fits in a room; in a rectangular room that is its shorter side."""
    parts = polygons(shape)
    if not parts:
        return 0.0
    part = max(parts, key=lambda p: p.area)
    spot = polylabel(part, 0.01)
    return 2 * part.boundary.distance(spot)


def step_depth(stair: Any) -> float:
    """Depth of a step along the line people walk on."""
    if stair.shape == "spiral":
        x0, y0, x1, y1 = bounds(stair)
        # Two thirds of the way out from the pole
        return min(x1 - x0, y1 - y0) / 2 * 2 / 3 * 2 * math.pi / STEPS_PER_TURN
    return min(
        math.dist(((q[0][0] + q[1][0]) / 2, (q[0][1] + q[1][1]) / 2), ((q[2][0] + q[3][0]) / 2, (q[2][1] + q[3][1]) / 2))
        for q, _ in treads(stair)
    )


def run_checks(iar: IARModel, limits: Optional[Dict[str, float]] = None) -> Dict[str, Any]:
    limits = {k: v for k, v in (limits or {}).items() if math.isfinite(v) and v >= 0}
    chosen = {key: float(limits.get(key, row[3])) for key, row in LIMITS.items()}
    results: List[Dict[str, Any]] = []
    cfg = iar.config

    def check(key: str, subject: str, floor: int, value: float, room_id: Optional[str] = None, note: str = "") -> None:
        group, label, unit, _, kind = LIMITS[key]
        limit = chosen[key]
        # Half a centimetre (or a hundredth of a unit) of tolerance for rounding
        ok = value >= limit - 0.005 if kind == "min" else value <= limit + 0.0005
        results.append({
            "key": key, "group": group, "label": label, "unit": unit, "limit": limit, "kind": kind, "subject": subject,
            "floor": floor, "room_id": room_id, "value": round(value, 3), "ok": bool(ok), "note": note,
        })

    def problem(group: str, label: str, subject: str, floor: int, note: str, room_id: Optional[str] = None) -> None:
        results.append({
            "key": None, "group": group, "label": label, "unit": "", "limit": None, "kind": None, "subject": subject,
            "floor": floor, "room_id": room_id, "value": None, "ok": False, "note": note,
        })

    unknown = ways_out = 0
    street_doors: List[Tuple[str, float, Optional[str]]] = []
    for floor in range(cfg.num_floors):
        if not iar.has_own_layout(floor):
            continue  # repeats the ground floor
        plan = storey_symbols(iar, floor)
        walls = plan["walls"]
        solid = unary_union([Polygon()] + [
            LineString([w.start, w.end]).buffer(w.thickness / 2, cap_style=3, join_style=2) for w in walls.values() if w.kind == "wall"
        ])
        outdoor = {r.id for r in open_air_rooms(iar, floor)}
        shapes = {r.id: Polygon(r.polygon).buffer(0) for r, _ in plan["rooms"]}
        rooms = {r.id: r for r, _ in plan["rooms"]}

        def sides(op: Any) -> List[Optional[str]]:
            """The rooms on both sides of an opening; None for outside."""
            wall = walls[op.wall_id]
            c, _, n = opening_frame(wall, op)
            out: List[Optional[str]] = []
            for s in (-1, 1):
                p = Point(c[0] + s * n[0] * (wall.thickness / 2 + 0.2), c[1] + s * n[1] * (wall.thickness / 2 + 0.2))
                out.append(next((rid for rid, shape in shapes.items() if shape.contains(p)), None))
            return out

        reached, glass = set(), {rid: 0.0 for rid in rooms}
        for d in plan["doors"]:
            pair = sides(d)
            reached.update(r for r in pair if r)
            inside = [r for r in pair if r and r not in outdoor]
            if len(inside) == 1 and d.style == "glass":
                glass[inside[0]] += d.width * d.height
            to_street = floor == 0 and None in pair and bool(inside)
            if d.style in ("garage", "opening"):
                ways_out += to_street
                continue
            name = "Door " + " – ".join(rooms[r].name if r else "outside" for r in pair)
            room_id = inside[0] if inside else None
            check("door_height", name, floor, d.height, room_id)
            if to_street:
                street_doors.append((name, d.width, room_id))
            elif any(rooms[r].room_type == "bathroom" for r in inside):
                check("bathroom_door_width", name, floor, d.width, room_id)
            else:
                check("door_width", name, floor, d.width, room_id)
        for w in plan["windows"]:
            for rid in sides(w):
                if rid:
                    glass[rid] += w.width * w.height

        for rid, r in rooms.items():
            clear = shapes[rid].difference(solid)
            if r.room_type == "other":
                unknown += 1
            if r.room_type in AREA_LIMITS:
                check(AREA_LIMITS[r.room_type], r.name, floor, clear.area, rid)
            if r.room_type in WIDTH_LIMITS:
                check(WIDTH_LIMITS[r.room_type], r.name, floor, clear_width(clear), rid)
            if r.room_type in DAYLIT and clear.area > 0:
                check("window_share", r.name, floor, 100 * glass[rid] / clear.area, rid, "No window found." if not glass[rid] else "")
            if rid not in reached and plan["doors"]:
                problem("Doors", "Way in", r.name, floor, "No door or opening leads to this room.", rid)
        if any(rid not in outdoor for rid in rooms):
            check("ceiling_height", f"Floor {floor + 1}", floor, cfg.storey_ceiling(floor))
        if any(w.kind == "railing" or w.kind == "low_wall" for w in walls.values()):
            check("railing_height", f"Floor {floor + 1}", floor, cfg.railing_height)

    for floor in range(cfg.num_floors):
        rise = cfg.storey_wall_height(floor) + cfg.floor_thickness
        flights = storey_stairs(iar, floor)
        for s in flights:
            name = "Stairs" if len(flights) == 1 else f"Stairs {s.id}"
            check("stair_riser", name, floor, rise / s.steps, note=f"{s.steps} steps")
            check("stair_going", name, floor, step_depth(s), note="Measured where one walks" if s.shape == "spiral" else "")
            check("stair_width", name, floor, flight_width(s))
        if floor < cfg.num_floors - 1 and not flights:
            problem("Stairs", "Way up", f"Floor {floor + 2}", floor, f"No stairs lead from floor {floor + 1} to floor {floor + 2}.")

    # The widest outside door is the entrance; the others count as room doors
    for n, (name, width, room_id) in enumerate(sorted(street_doors, key=lambda d: -d[1])):
        check("entrance_width" if n == 0 else "door_width", name, 0, width, room_id)
    if not street_doors and not ways_out and any(r.floor == 0 for r in iar.rooms):
        problem("Doors", "Entrance", "House", 0, "No door leads outside on the ground floor.")

    order = list(dict.fromkeys(row[0] for row in LIMITS.values()))
    results.sort(key=lambda r: (r["ok"], order.index(r["group"]), r["floor"]))
    notes = []
    if iar.scale.source == "estimated":
        notes.append("The drawing scale is estimated, so the results are approximate until it is calibrated.")
    if unknown:
        notes.append(f"{unknown} room{'s have' if unknown > 1 else ' has'} no type, so sizes and windows were not checked there.")
    return {
        "results": results,
        "failed": sum(not r["ok"] for r in results),
        "passed": sum(r["ok"] for r in results),
        "limits": [
            {"key": k, "group": g, "label": label, "unit": unit, "kind": kind, "default": default, "value": chosen[k]}
            for k, (g, label, unit, default, kind) in LIMITS.items()
        ],
        "notes": notes,
    }
