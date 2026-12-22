import math
from typing import List, Tuple
from shapely.affinity import rotate as shp_rotate
from shapely.geometry import LineString, Point, Polygon, box

from app.geometry.furniture_assets import EXTRA_HEIGHT, FURNITURE_DIMENSIONS
from app.schemas.iar import IARModel
from app.schemas.project import FurnitureItem, ModelCustomization


def _oriented_footprint(cx: float, cz: float, w: float, d: float, rot_y_rad: float) -> Polygon:
    rect = box(cx - w * 0.5, cz - d * 0.5, cx + w * 0.5, cz + d * 0.5)
    if abs(rot_y_rad) > 1e-4:
        # Three.js rotation_y rotates +X toward -Z; in 2D (x, z) clockwise is -deg
        rect = shp_rotate(rect, -math.degrees(rot_y_rad), origin=(cx, cz))
    return rect


def _door_exclusion_zones(iar: IARModel, floor: int) -> List[Polygon]:
    wall_map = {w.id: w for w in iar.walls}
    zones: List[Polygon] = []
    for d in iar.doors:
        w = wall_map.get(d.wall_id)
        if not w or d.floor != floor:
            continue
        dx = w.start[0] + (w.end[0] - w.start[0]) * d.position_ratio
        dy = w.start[1] + (w.end[1] - w.start[1]) * d.position_ratio
        zones.append(Point(dx, dy).buffer(max(0.75, d.width * 0.95)))
    return zones


def _window_zones(iar: IARModel, floor: int) -> List[Tuple[Polygon, float]]:
    """The strip in front of each window, with the height of its sill."""
    walls = {w.id: w for w in iar.walls}
    zones = []
    for win in iar.storey("windows", floor):
        w = walls.get(win.wall_id)
        if w is None:
            continue
        length = math.dist(w.start, w.end) or 1.0
        ux, uy = (w.end[0] - w.start[0]) / length, (w.end[1] - w.start[1]) / length
        mid, half = length * win.position_ratio, win.width / 2
        pane = [(w.start[0] + ux * (mid + s * half), w.start[1] + uy * (mid + s * half)) for s in (-1, 1)]
        zones.append((LineString(pane).buffer(0.55, cap_style="flat"), win.sill_height))
    return zones


def _room_wall_candidates(poly: Polygon) -> List[Tuple[Tuple[float, float], Tuple[float, float], float, float]]:
    """
    Return room edges sorted by length descending:
    (p1, p2, length, inward_facing_rot_y).
    """
    coords = list(poly.exterior.coords)
    edges = []
    for i in range(len(coords) - 1):
        p1, p2 = coords[i], coords[i + 1]
        dx, dz = p2[0] - p1[0], p2[1] - p1[1]
        L = math.hypot(dx, dz)
        if L < 0.8:
            continue
        mx, mz = 0.5 * (p1[0] + p2[0]), 0.5 * (p1[1] + p2[1])
        # Unit normals
        nx, nz = -dz / L, dx / L
        # Pick normal pointing into the room
        if not poly.contains(Point(mx + nx * 0.15, mz + nz * 0.15)):
            nx, nz = -nx, -nz
        # Furniture +Z faces forward -> orient +Z along (nx, nz)
        rot_y = math.atan2(nx, nz)
        edges.append((p1, p2, L, rot_y, (nx, nz)))
    edges.sort(key=lambda e: e[2], reverse=True)
    return edges


def recentre_furniture(custom: ModelCustomization, center_x: float, center_z: float) -> ModelCustomization:
    """Keep furniture where it stands in the house when the middle of the model moves."""
    ox, oz = custom.furniture_origin or [center_x, center_z]
    dx, dz = ox - center_x, oz - center_z
    if abs(dx) > 1e-4 or abs(dz) > 1e-4:
        for item in custom.furniture:
            item.position = [round(item.position[0] + dx, 4), item.position[1], round(item.position[2] + dz, 4)]
    custom.furniture_origin = [center_x, center_z]
    return custom


def generate_room_furniture(
    iar: IARModel, center_x: float, center_z: float
) -> List[FurnitureItem]:
    items: List[FurnitureItem] = []
    # Keep doorways, stairs and the openings above stairs clear
    zones_by_floor = {
        f: _door_exclusion_zones(iar, f) + [
            Polygon(s.polygon).buffer(0)
            for level in (f, f - 1) if level >= 0
            for s in iar.storey("staircases", level) if len(s.polygon) >= 3
        ] + [
            Point(c.position).buffer(c.size * 0.75) for c in iar.storey("columns", f)
        ]
        for f in {r.floor for r in iar.rooms}
    }

    windows_by_floor = {f: _window_zones(iar, f) for f in zones_by_floor}

    for room in iar.rooms:
        if len(room.polygon) < 3 or room.floor >= iar.config.num_floors:
            continue
        poly = Polygon(room.polygon)
        if not poly.is_valid:
            poly = poly.buffer(0)
        if not isinstance(poly, Polygon) or poly.is_empty or poly.area < 1.8:
            continue

        door_zones = zones_by_floor[room.floor]

        # Skip garages/patios for indoor furniture except lights
        if room.room_type in ("garage", "balcony"):
            continue

        safe_zone = poly.buffer(-0.12)
        if safe_zone.is_empty:
            continue

        placed_footprints: List[Polygon] = []
        # Heights are relative to the storey; the viewer and the exporter add its level
        y_ceil = iar.config.storey_ceiling(room.floor)
        rep = poly.representative_point()
        cx, cz = rep.x, rep.y
        edges = _room_wall_candidates(poly)

        def try_place(
            kind: str,
            px: float,
            pz: float,
            rot_y: float = 0.0,
            y_pos: float | None = None,
            check_collisions: bool = True,
        ) -> bool:
            dims = list(FURNITURE_DIMENSIONS.get(kind, [0.8, 0.8, 0.8]))
            w, h, d = dims
            fp = _oriented_footprint(px, pz, w, d, rot_y)
            if not safe_zone.contains(fp):
                return False
            if check_collisions:
                if any(fp.intersects(dz) for dz in door_zones):
                    return False
                if any(fp.intersects(pf.buffer(0.06)) for pf in placed_footprints):
                    return False
                # Nothing taller than the sill in front of a window; a bed's headboard just clears most
                top = 0.0 if kind.endswith("bed") else EXTRA_HEIGHT.get(kind, h)
                if any(top > sill + 0.1 and fp.intersects(zone) for zone, sill in windows_by_floor[room.floor]):
                    return False
                placed_footprints.append(fp)
            items.append(
                FurnitureItem(
                    id=f"furn_{len(items) + 1}",
                    room_id=room.id,
                    kind=kind,  # type: ignore[arg-type]
                    position=[
                        round(px - center_x, 3),
                        round(y_pos or 0.0, 3),
                        round(pz - center_z, 3),
                    ],
                    rotation_y=round(rot_y, 4),
                    dimensions=dims,
                )
            )
            return True

        def try_along_edge(
            kind: str,
            edge_idx: int,
            t_along: float = 0.5,
            wall_gap: float = 0.16,
            extra_rot: float = 0.0,
        ) -> Tuple[bool, float, float, float]:
            if edge_idx >= len(edges):
                return False, cx, cz, 0.0
            p1, p2, L, rot_y, (nx, nz) = edges[edge_idx]
            dims = FURNITURE_DIMENSIONS.get(kind, [0.8, 0.8, 0.8])
            ok, px, pz = False, cx, cz
            # The preferred spot first, then others along the same wall
            for t in (t_along, 0.5, 0.35, 0.65, 0.2, 0.8):
                px = p1[0] + (p2[0] - p1[0]) * t + nx * (dims[2] * 0.5 + wall_gap)
                pz = p1[1] + (p2[1] - p1[1]) * t + nz * (dims[2] * 0.5 + wall_gap)
                ok = try_place(kind, px, pz, rot_y + extra_rot)
                if ok:
                    break
            return ok, px, pz, rot_y

        rtype = room.room_type
        minx, miny, maxx, maxy = poly.bounds
        rw, rd = maxx - minx, maxy - miny

        if rtype == "bedroom":
            bed_kind = "double_bed" if poly.area >= 9.0 else "single_bed"
            ok, bx, bz, brot = try_along_edge(bed_kind, 0, 0.5, wall_gap=0.16)
            if not ok:
                ok, bx, bz, brot = try_along_edge(bed_kind, 1, 0.5, wall_gap=0.16)
            if not ok:
                ok = try_place(bed_kind, cx, cz, 0.0)
                bx, bz, brot = cx, cz, 0.0

            if ok:
                # Nightstand beside bed
                side_x = bx + math.cos(brot) * 1.15
                side_z = bz - math.sin(brot) * 1.15
                if not try_place("nightstand", side_x, side_z, brot):
                    try_place("nightstand", bx - math.cos(brot) * 1.15, bz + math.sin(brot) * 1.15, brot)

            # Wardrobe along secondary wall
            if not try_along_edge("wardrobe", 1, 0.5, wall_gap=0.14)[0]:
                try_along_edge("wardrobe", 2, 0.5, wall_gap=0.14)

            # Study desk + chair if large bedroom
            if poly.area >= 12.5:
                if try_along_edge("desk", 2, 0.5, wall_gap=0.15)[0]:
                    pass
                elif try_along_edge("desk", 3, 0.5, wall_gap=0.15)[0]:
                    pass

            try_place("ceiling_fan", cx, cz, 0.0, y_pos=y_ceil - 0.35, check_collisions=False)

        elif rtype == "living_room":
            # Rug + sofa + coffee table + TV unit
            try_place("rug", cx, cz, 0.0, check_collisions=False)
            ok_sofa, sx, sz, srot = try_along_edge("sofa", 0, 0.5, wall_gap=0.22)
            if not ok_sofa:
                ok_sofa = try_place("sofa", cx, cz + min(0.8, rd * 0.2), 0.0)
                sx, sz, srot = cx, cz + min(0.8, rd * 0.2), 0.0

            if ok_sofa:
                fx, fz = math.sin(srot), math.cos(srot)
                try_place("coffee_table", sx + fx * 1.1, sz + fz * 1.1, srot)
                # TV unit facing sofa across room
                if not try_place("tv_unit", sx + fx * 2.4, sz + fz * 2.4, srot + math.pi):
                    try_along_edge("tv_unit", 1, 0.5, wall_gap=0.18)

            try_along_edge("bookshelf", 2, 0.35, wall_gap=0.14)
            try_along_edge("armchair", 1, 0.75, wall_gap=0.25)
            try_place("plant", minx + 0.45, miny + 0.45, 0.0)
            try_place("ceiling_fan", cx, cz, 0.0, y_pos=y_ceil - 0.35, check_collisions=False)

        elif rtype == "kitchen":
            if not try_along_edge("kitchen_counter", 0, 0.45, wall_gap=0.14)[0]:
                try_along_edge("kitchen_counter", 1, 0.5, wall_gap=0.14)
            if not try_along_edge("stove", 1, 0.4, wall_gap=0.14)[0]:
                try_along_edge("stove", 0, 0.85, wall_gap=0.14)
            if not try_along_edge("refrigerator", 2, 0.35, wall_gap=0.14)[0]:
                try_along_edge("refrigerator", 1, 0.8, wall_gap=0.14)
            try_place("ceiling_light", cx, cz, 0.0, y_pos=y_ceil - 0.14, check_collisions=False)

        elif rtype == "dining":
            if try_place("dining_table", cx, cz, 0.0):
                try_place("dining_chair", cx - 0.95, cz, math.pi / 2)
                try_place("dining_chair", cx + 0.95, cz, -math.pi / 2)
                try_place("dining_chair", cx, cz - 0.72, 0.0)
                try_place("dining_chair", cx, cz + 0.72, math.pi)
            try_place("ceiling_light", cx, cz, 0.0, y_pos=y_ceil - 0.14, check_collisions=False)

        elif rtype == "bathroom":
            try_along_edge("toilet", 0, 0.28, wall_gap=0.14)
            if not try_along_edge("washbasin", 0, 0.72, wall_gap=0.14)[0]:
                try_along_edge("washbasin", 1, 0.5, wall_gap=0.14)
            if poly.area >= 5.0:
                if not try_along_edge("bathtub", 2, 0.5, wall_gap=0.14)[0]:
                    try_along_edge("shower", 1, 0.75, wall_gap=0.14)
            else:
                try_along_edge("shower", 1, 0.75, wall_gap=0.14)
            try_place("ceiling_light", cx, cz, 0.0, y_pos=y_ceil - 0.14, check_collisions=False)

        elif rtype == "office":
            if try_along_edge("desk", 0, 0.5, wall_gap=0.16)[0]:
                _, dx, dz, drot = edges[0][0][0], cx, cz, edges[0][3]
                try_place("chair", cx, cz + 0.35, drot + math.pi)
            else:
                try_place("desk", cx, cz - 0.25, 0.0)
                try_place("chair", cx, cz + 0.45, math.pi)
            try_along_edge("bookshelf", 1, 0.5, wall_gap=0.14)
            try_place("plant", maxx - 0.45, maxy - 0.45, 0.0)
            try_place("ceiling_light", cx, cz, 0.0, y_pos=y_ceil - 0.14, check_collisions=False)

        elif rtype == "hallway":
            try_place("ceiling_light", cx, cz, 0.0, y_pos=y_ceil - 0.14, check_collisions=False)
            if poly.area >= 4.0:
                try_place("plant", minx + 0.45, miny + 0.45, 0.0)

    return items
