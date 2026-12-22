"""
Quantity take-off (bill of quantities) computed from the plan and the generated model.

Only quantities are computed. Costs appear only for items the user has entered a unit rate
for; the app never invents prices.
"""
import csv
import io
import math
from typing import Any, Dict, List, Optional

from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

from app.geometry.reconstructor import open_air_rooms
from app.schemas.iar import IARModel

# key, label, unit
ITEMS = [
    ("flooring", "Floor finish", "m²"),
    ("ceiling", "Ceiling finish", "m²"),
    ("interior_paint", "Interior wall finish", "m²"),
    ("exterior_finish", "Exterior wall finish", "m²"),
    ("masonry", "Wall construction volume", "m³"),
    ("slab_concrete", "Slab concrete volume", "m³"),
    ("roofing", "Roof covering", "m²"),
    ("skirting", "Skirting board", "m"),
    ("railings", "Railings", "m"),
    ("doors", "Doors", "pcs"),
    ("garage_doors", "Garage doors", "pcs"),
    ("windows", "Windows", "pcs"),
    ("staircases", "Staircases", "pcs"),
    ("columns", "Columns", "pcs"),
]
# Left out of the list when the building has none
OPTIONAL = {"railings", "garage_doors", "staircases", "columns"}
DOOR_TYPES = {"garage": "Garage door", "opening": "Opening without door"}
RATE_KEYS = {k for k, _, _ in ITEMS}


def _mesh_volume(vertices: List[float], indices: List[int]) -> float:
    """Volume of a closed mesh (divergence theorem)."""
    total = 0.0
    for k in range(0, len(indices), 3):
        a, b, c = (vertices[i * 3:i * 3 + 3] for i in indices[k:k + 3])
        total += (
            a[0] * (b[1] * c[2] - b[2] * c[1])
            - a[1] * (b[0] * c[2] - b[2] * c[0])
            + a[2] * (b[0] * c[1] - b[1] * c[0])
        ) / 6.0
    return abs(total)


def door_type(door: Any) -> str:
    return DOOR_TYPES.get(door.style) or {"double": "Double door", "sliding": "Sliding door"}.get(door.swing_direction, "Door")


def _schedule(elements: List[Any], fields: List[str], kind: Any) -> List[Dict[str, Any]]:
    groups: Dict[tuple, int] = {}
    for e in elements:
        key = (kind(e), *(round(getattr(e, f), 2) for f in fields))
        groups[key] = groups.get(key, 0) + 1
    return [{**dict(zip(["type", *fields], key)), "count": n} for key, n in sorted(groups.items())]


def compute_quantities(
    iar: IARModel, scene: Dict[str, Any], rates: Optional[Dict[str, float]] = None
) -> Dict[str, Any]:
    cfg = iar.config
    rooms_out: List[Dict[str, Any]] = []
    all_doors: List[Any] = []
    all_windows: List[Any] = []
    ext_area = 0.0
    skirting = 0.0

    for floor in range(cfg.num_floors):
        outdoor = {r.id for r in open_air_rooms(iar, floor)}
        walls = iar.storey("walls", floor)
        wall_by_id = {w.id: w for w in walls}
        doors = [d for d in iar.storey("doors", floor) if d.wall_id in wall_by_id]
        windows = [w for w in iar.storey("windows", floor) if w.wall_id in wall_by_id]
        all_doors += doors
        all_windows += windows

        for w in walls:
            if w.is_exterior and w.kind != "railing":
                length = math.hypot(w.end[0] - w.start[0], w.end[1] - w.start[1]) + w.thickness
                ext_area += length * (cfg.storey_wall_height(floor) if w.kind == "wall" else cfg.railing_height)
        ext_area -= sum(d.width * d.height for d in doors if wall_by_id[d.wall_id].is_exterior)
        ext_area -= sum(w.width * w.height for w in windows if wall_by_id[w.wall_id].is_exterior)

        ceiling = cfg.storey_ceiling(floor)
        solid = unary_union([
            LineString([w.start, w.end]).buffer(w.thickness / 2, cap_style=3) for w in walls if w.start != w.end
        ] or [Polygon()])
        for room in iar.storey("rooms", floor):
            if len(room.polygon) < 3:
                continue
            outline = Polygon(room.polygon).buffer(0)
            # Room outlines run along wall centre lines; finishes stop at the wall face
            clear = outline.difference(solid)
            if clear.geom_type != "Polygon":
                clear = max(getattr(clear, "geoms", [outline]), key=lambda g: g.area)
            # Openings belong to a room when their wall section borders it
            border = outline.exterior.buffer(0.05)
            openings_area = 0.0
            door_width = 0.0
            for op in [*doors, *windows]:
                wall = wall_by_id[op.wall_id]
                x = wall.start[0] + (wall.end[0] - wall.start[0]) * op.position_ratio
                y = wall.start[1] + (wall.end[1] - wall.start[1]) * op.position_ratio
                if border.contains(Point(x, y)):
                    openings_area += op.width * min(op.height, ceiling)
                    if op in doors:
                        door_width += op.width
            perimeter = clear.exterior.length
            # Balconies have no ceiling or painted walls of their own
            wall_area = 0.0 if room.id in outdoor else max(0.0, perimeter * ceiling - openings_area)
            skirt = 0.0 if room.id in outdoor else max(0.0, perimeter - door_width)
            skirting += skirt
            rooms_out.append({
                "room_id": room.id,
                "name": room.name,
                "room_type": room.room_type,
                "floor": floor,
                "area_sqm": round(clear.area, 2),
                "gross_area_sqm": round(outline.area, 2),
                "perimeter_m": round(perimeter, 2),
                "wall_area_sqm": round(wall_area, 2),
                "volume_m3": 0.0 if room.id in outdoor else round(clear.area * ceiling, 2),
                "outdoor": room.id in outdoor,
            })

    solids = [scene["slab"], *scene.get("storey_slabs", [])]
    slab_volume = sum(_mesh_volume(s["vertices"], s["indices"]) for s in solids if s.get("vertices"))
    wall_volume = sum(_mesh_volume(w["vertices"], w["indices"]) for w in scene["walls"] if w.get("vertices"))
    floor_area = sum(r["area_sqm"] for r in rooms_out)

    amounts = {
        "flooring": floor_area,
        "ceiling": sum(r["area_sqm"] for r in rooms_out if not r["outdoor"]),
        "interior_paint": sum(r["wall_area_sqm"] for r in rooms_out),
        "exterior_finish": max(0.0, ext_area),
        "masonry": wall_volume,
        "slab_concrete": slab_volume,
        "roofing": float(scene["roof"].get("surface_area_sqm") or 0.0)
        + sum(r["surface_area_sqm"] for r in scene.get("lower_roofs", []) if not r["terrace"]),
        "skirting": skirting,
        "railings": sum(r["length_m"] for r in scene.get("railings", [])),
        "doors": sum(d.style not in DOOR_TYPES for d in all_doors),
        "garage_doors": sum(d.style == "garage" for d in all_doors),
        "windows": len(all_windows),
        "staircases": len(scene.get("staircases", [])),
        "columns": len(scene.get("columns", [])),
    }
    rates = {k: float(v) for k, v in (rates or {}).items() if k in RATE_KEYS and v and v > 0}
    items = []
    for key, label, unit in ITEMS:
        qty = round(float(amounts[key]), 2)
        if not qty and key in OPTIONAL:
            continue
        rate = rates.get(key)
        items.append({
            "key": key, "label": label, "unit": unit, "quantity": qty,
            "rate": rate, "cost": round(qty * rate, 2) if rate else None,
        })
    return {
        "scale_source": iar.scale.source,
        "num_floors": cfg.num_floors,
        "footprint_area_sqm": scene.get("footprint_area_sqm", 0.0),
        "total_floor_area_sqm": round(floor_area, 2),
        "rooms": rooms_out,
        "items": items,
        "doors": _schedule(all_doors, ["width", "height"], door_type),
        "windows": _schedule(all_windows, ["width", "height", "sill_height"], lambda w: w.style.capitalize()),
        "total_cost": round(sum(i["cost"] for i in items if i["cost"]), 2) if rates else None,
        "priced_items": len(rates),
    }


def _csv_safe(text: str) -> str:
    """Stop spreadsheet programs from running user-entered names as formulas."""
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def quantities_csv(project_name: str, q: Dict[str, Any], currency: str) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["Project", _csv_safe(project_name)])
    if q["scale_source"] == "estimated":
        w.writerow(["Note", "Drawing scale is estimated, so all quantities are approximate"])
    w.writerow([])
    w.writerow(["Item", "Unit", "Quantity", f"Rate ({_csv_safe(currency)})", f"Cost ({_csv_safe(currency)})"])
    for i in q["items"]:
        w.writerow([i["label"], i["unit"], i["quantity"], i["rate"] or "", i["cost"] if i["cost"] is not None else ""])
    if q["total_cost"] is not None:
        w.writerow(["Total (priced items only)", "", "", "", q["total_cost"]])
    w.writerow([])
    w.writerow(["Room", "Floor", "Net floor area (m²)", "Perimeter (m)", "Net wall area (m²)", "Volume (m³)"])
    for r in q["rooms"]:
        w.writerow([_csv_safe(r["name"]), r["floor"] + 1, r["area_sqm"], r["perimeter_m"], r["wall_area_sqm"], r["volume_m3"]])
    w.writerow([])
    w.writerow(["Doors", "Width (m)", "Height (m)", "Count"])
    for d in q["doors"]:
        w.writerow([d["type"], d["width"], d["height"], d["count"]])
    w.writerow(["Windows", "Width (m)", "Height (m)", "Sill (m)", "Count"])
    for d in q["windows"]:
        w.writerow([d["type"], d["width"], d["height"], d["sill_height"], d["count"]])
    return "\ufeff" + buf.getvalue()  # BOM so Excel reads m² correctly
