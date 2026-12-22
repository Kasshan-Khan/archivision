"""Builds the 3D scene (centred, metres, y up) from the architectural model."""
import math
from typing import Any, Dict, List, Tuple

from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

from app.geometry.lower_roofs import lower_roofs
from app.geometry.mesh import (
    Mesh, emit_meshes, filled_outline, polygons, solid_mesh, span_polygon, triangulate_region,
)
from app.geometry.roof import build_pitched_roof
from app.geometry.stairs import arrival_edge, bounds, handrails, outline, railing_mesh, stair_mesh, treads
from app.schemas.iar import DoorElement, IARModel, WindowElement

FACE_GAP = 0.004  # painted wall surfaces sit this far in front of the wall


def storey_stairs(iar: IARModel, floor: int) -> List[Any]:
    """
    Stairs that go up from a floor. The top floor's drawing usually shows the flight arriving
    from below, which must not be built again through the roof.
    """
    if 0 < floor == iar.config.num_floors - 1:
        return []
    return [s for s in iar.storey("staircases", floor) if len(s.polygon) >= 3]


def _centred(stair: Any, cx: float, cz: float) -> Any:
    return stair.model_copy(update={"polygon": [(p[0] - cx, p[1] - cz) for p in stair.polygon]})


def open_air_rooms(iar: IARModel, floor: int) -> List[Any]:
    """Balconies and terraces with a railing or low wall on at least one side. They get no roof of their own."""
    low = [LineString([w.start, w.end]) for w in iar.storey("walls", floor) if w.kind != "wall" and w.start != w.end]
    out = []
    for room in iar.storey("rooms", floor):
        if room.room_type == "balcony" and len(room.polygon) >= 3:
            edge = Polygon(room.polygon).exterior.buffer(0.15)
            if any(edge.intersection(line).length > 0.5 * line.length for line in low):
                out.append(room)
    return out


def _storey_cover(iar: IARModel, floor: int, cx: float, cz: float) -> Any:
    """What the rooms of a storey cover, in scene coordinates."""
    shapes = [Polygon([(x - cx, z - cz) for x, z in r.polygon]).buffer(0.1) for r in iar.storey("rooms", floor) if len(r.polygon) >= 3]
    return unary_union([Polygon()] + shapes)


def _wall_faces(clear: Any, openings: List[Tuple[Polygon, float, float]], y0: float, y1: float) -> Mesh:
    """
    The visible wall surface around a room, with holes at doors and windows. `openings` are
    outlines on the plan with the heights they span.
    """
    vertices: List[float] = []
    indices: List[int] = []

    def panel(a: Tuple[float, float], b: Tuple[float, float], low: float, high: float) -> None:
        if high - low < 0.005 or math.dist(a, b) < 0.005:
            return
        base = len(vertices) // 3
        for (x, z), y in ((a, low), (b, low), (b, high), (a, high)):
            vertices.extend((round(x, 4), round(y, 4), round(z, 4)))
        indices.extend(base + i for i in (0, 1, 2, 0, 2, 3))

    for poly in polygons(clear.buffer(-FACE_GAP, join_style=2)):
        for ring in (poly.exterior, *poly.interiors):
            pts = list(ring.simplify(0.003).coords)
            for a, b in zip(pts, pts[1:]):
                length = math.dist(a, b)
                if length < 0.01:
                    continue
                edge = LineString([a, b])
                holes = []
                for shape, low, high in openings:
                    cut = edge.intersection(shape)
                    if cut.length > 0.02:
                        ts = [edge.project(Point(c)) for g in getattr(cut, "geoms", [cut]) for c in g.coords]
                        holes.append((min(ts), max(ts), low, high))
                stops = sorted({0.0, length, *(t for h in holes for t in h[:2])})
                for s0, s1 in zip(stops, stops[1:]):
                    p, q = (tuple(a[k] + (b[k] - a[k]) * s / length for k in (0, 1)) for s in (s0, s1))
                    level = y0
                    for h0, h1, low, high in sorted(holes, key=lambda h: h[2]):
                        if h0 <= s0 + 1e-6 and h1 >= s1 - 1e-6:
                            panel(p, q, level, min(low, y1))
                            level = max(level, high)
                    panel(p, q, level, y1)
    return {"vertices": vertices, "indices": indices}


def reconstruct_3d_scene(iar: IARModel) -> Dict[str, Any]:
    """
    Convert an Intermediate Architectural Representation (IAR) into a centered,
    Three.js-ready 3D scene with continuous, unioned/mitered wall polygons,
    door/window openings, triangulated room floors & ceilings, stairs, and roof.
    """
    xs: List[float] = []
    ys: List[float] = []
    num_floors = max(1, iar.config.num_floors)
    for w in iar.walls:
        if w.floor < num_floors:
            xs.extend([w.start[0], w.end[0]])
            ys.extend([w.start[1], w.end[1]])
    for r in iar.rooms:
        if r.floor >= num_floors:
            continue
        for px, py in r.polygon:
            xs.append(px)
            ys.append(py)

    if xs and ys:
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
    else:
        min_x, min_y, max_x, max_y = iar.bounds_meters

    cx = 0.5 * (min_x + max_x)
    cz = 0.5 * (min_y + max_y)

    cfg = iar.config
    wall_h = cfg.wall_height
    floor_t = cfg.floor_thickness
    bases = [cfg.storey_base(f) for f in range(num_floors + 1)]

    wall_meshes: List[Dict[str, Any]] = []
    door_meshes: List[Dict[str, Any]] = []
    window_meshes: List[Dict[str, Any]] = []
    floor_meshes: List[Dict[str, Any]] = []
    ceiling_meshes: List[Dict[str, Any]] = []
    stair_meshes: List[Dict[str, Any]] = []
    railings: List[Dict[str, Any]] = []
    column_meshes: List[Dict[str, Any]] = []
    wall_faces: List[Dict[str, Any]] = []

    def add_railing(kind: str, floor: int, points: List[Tuple[float, float, float]], solid: bool = True) -> None:
        mesh = railing_mesh(points, cfg.railing_height)
        if mesh["indices"]:
            railings.append({
                "id": f"railing_{kind}_f{floor}_{len(railings)}", "floor": floor, "kind": kind,
                "length_m": round(sum(math.dist(a, b) for a, b in zip(points, points[1:])), 2),
                # What a person bumps into; the sides of a flight are blocked by its steps already
                "segments": [[round(v, 3) for v in (a[0], a[2], b[0], b[2])] for a, b in zip(points, points[1:])] if solid else [],
                **mesh,
            })

    footprints: List[List[Polygon]] = [[] for _ in range(num_floors)]
    stairs = [[_centred(s, cx, cz) for s in storey_stairs(iar, f)] for f in range(num_floors)]
    # Openings in the floor above (and ceiling below) wherever stairs go up
    wells = [
        unary_union([Polygon()] + [outline(st) for st in stairs[f]]) if f < num_floors - 1 else Polygon()
        for f in range(num_floors)
    ]
    open_air = [
        unary_union([Polygon()] + [
            Polygon([(px - cx, pz - cz) for px, pz in room.polygon]).buffer(0) for room in open_air_rooms(iar, f)
        ])
        for f in range(num_floors)
    ]
    open_ids = [{room.id for room in open_air_rooms(iar, f)} for f in range(num_floors)]
    # Openings of every storey: outline on the plan, kind, and the heights they span above its floor
    storey_openings: List[List[Tuple[Polygon, str, float, float]]] = [[] for _ in range(num_floors)]
    solid_walls: List[Any] = []
    well_guards: List[Tuple[int, Any, Any]] = []

    for f_idx in range(num_floors):
        y_base = bases[f_idx]
        storey_h = cfg.storey_wall_height(f_idx)

        floor_walls = iar.storey("walls", f_idx)
        floor_doors = iar.storey("doors", f_idx)
        floor_windows = iar.storey("windows", f_idx)

        ext_full_polys: List[Polygon] = []
        int_full_polys: List[Polygon] = []
        low_polys: List[Polygon] = []
        railing_polys: List[Polygon] = []
        sill_items: List[Tuple[Polygon, float, float, bool, str]] = []
        lintel_items: List[Tuple[Polygon, float, float, bool, str]] = []

        for wall in floor_walls:
            wx1 = wall.start[0] - cx
            wz1 = wall.start[1] - cz
            wx2 = wall.end[0] - cx
            wz2 = wall.end[1] - cz
            L = math.hypot(wx2 - wx1, wz2 - wz1)
            if L < 0.05:
                continue
            ux, uz = (wx2 - wx1) / L, (wz2 - wz1) / L
            angle = -math.atan2(wz2 - wz1, wx2 - wx1)
            wh = storey_h if wall.kind == "wall" else cfg.railing_height

            openings: List[Tuple[float, float, str, Any]] = []
            for d in floor_doors:
                if d.wall_id == wall.id:
                    cs = d.position_ratio * L
                    hw = min(d.width * 0.5, L * 0.45)
                    s0, s1 = max(0.03, cs - hw), min(L - 0.03, cs + hw)
                    if s1 > s0 + 0.1:
                        openings.append((s0, s1, "door", d))

            for win in floor_windows:
                if win.wall_id == wall.id:
                    cs = win.position_ratio * L
                    hw = min(win.width * 0.5, L * 0.45)
                    s0, s1 = max(0.03, cs - hw), min(L - 0.03, cs + hw)
                    if s1 > s0 + 0.1:
                        openings.append((s0, s1, "window", win))

            openings.sort(key=lambda o: o[0])

            if wall.kind != "wall":
                # Doors leave a gap in a railing or low wall; windows have no meaning there
                stops, cursor = [], 0.0
                for s0, s1, kind, _ in openings:
                    if kind == "door":
                        stops.append((cursor, s0))
                        cursor = s1
                stops.append((cursor, L))
                for s0, s1 in stops:
                    if s1 - s0 < 0.1:
                        continue
                    p0, p1 = (wx1 + s0 * ux, wz1 + s0 * uz), (wx1 + s1 * ux, wz1 + s1 * uz)
                    ext = wall.thickness * 0.5
                    strip = span_polygon(*p0, *p1, wall.thickness, ext if s0 == 0 else 0.0, ext if s1 == L else 0.0)
                    if wall.kind == "railing":
                        add_railing("balcony", f_idx, [(p0[0], y_base, p0[1]), (p1[0], y_base, p1[1])])
                        if strip:
                            railing_polys.append(strip)
                    elif strip:
                        low_polys.append(strip)
                continue

            cursor = 0.0
            for s0, s1, kind, elem in openings:
                if s0 < cursor:
                    s0 = cursor
                if s1 <= s0 + 0.05:
                    continue

                # Solid wall before opening (extend start only if at wall's actual start)
                if s0 - cursor > 0.03:
                    p = span_polygon(
                        wx1 + cursor * ux,
                        wz1 + cursor * uz,
                        wx1 + s0 * ux,
                        wz1 + s0 * uz,
                        wall.thickness,
                        wall.thickness * 0.5 if cursor < 0.01 else 0.0,
                        0.0,
                    )
                    if p:
                        (ext_full_polys if wall.is_exterior else int_full_polys).append(p)

                ox1, oz1 = wx1 + s0 * ux, wz1 + s0 * uz
                ox2, oz2 = wx1 + s1 * ux, wz1 + s1 * uz
                open_w = s1 - s0
                omx, omz = 0.5 * (ox1 + ox2), 0.5 * (oz1 + oz2)

                if kind == "door":
                    d: DoorElement = elem
                    dh = min(d.height, wh - 0.15)
                    storey_openings[f_idx].append((
                        LineString([(ox1, oz1), (ox2, oz2)]).buffer(wall.thickness / 2 + 0.05, cap_style=2), "door", 0.0, dh,
                    ))
                    lp = span_polygon(ox1, oz1, ox2, oz2, wall.thickness, 0.0, 0.0)
                    if lp and y_base + dh < y_base + wh - 0.03:
                        lintel_items.append((lp, y_base + dh, y_base + wh, wall.is_exterior, f"lintel_{d.id}"))
                    door_meshes.append({
                        "id": f"{d.id}_f{f_idx}",
                        "floor": f_idx,
                        "position": [round(omx, 4), round(y_base + 0.5 * dh, 4), round(omz, 4)],
                        "size": [round(open_w, 4), round(dh, 4), round(wall.thickness + 0.04, 4)],
                        "rotation_y": round(angle, 6),
                        "swing_direction": d.swing_direction,
                        "style": d.style,
                    })
                else:
                    win: WindowElement = elem
                    sill_h = min(win.sill_height, wh - 0.4)
                    win_h = min(win.height, wh - sill_h - 0.1)
                    storey_openings[f_idx].append((
                        LineString([(ox1, oz1), (ox2, oz2)]).buffer(wall.thickness / 2 + 0.05, cap_style=2),
                        "window", sill_h, sill_h + win_h,
                    ))
                    sp = span_polygon(ox1, oz1, ox2, oz2, wall.thickness, 0.0, 0.0)
                    if sp:
                        if sill_h > 0.03:
                            sill_items.append((sp, y_base, y_base + sill_h, wall.is_exterior, f"sill_{win.id}"))
                        if y_base + sill_h + win_h < y_base + wh - 0.03:
                            lintel_items.append((sp, y_base + sill_h + win_h, y_base + wh, wall.is_exterior, f"wlintel_{win.id}"))
                    window_meshes.append({
                        "id": f"{win.id}_f{f_idx}",
                        "floor": f_idx,
                        "position": [
                            round(omx, 4),
                            round(y_base + sill_h + 0.5 * win_h, 4),
                            round(omz, 4),
                        ],
                        "size": [round(open_w, 4), round(win_h, 4), round(wall.thickness + 0.03, 4)],
                        "rotation_y": round(angle, 6),
                        "style": win.style,
                    })

                cursor = s1

            # Trailing solid wall span
            if L - cursor > 0.03:
                p = span_polygon(
                    wx1 + cursor * ux,
                    wz1 + cursor * uz,
                    wx2,
                    wz2,
                    wall.thickness,
                    wall.thickness * 0.5 if cursor < 0.01 else 0.0,
                    wall.thickness * 0.5,
                )
                if p:
                    (ext_full_polys if wall.is_exterior else int_full_polys).append(p)

        footprints[f_idx].extend(ext_full_polys + int_full_polys)
        footprints[f_idx].extend(item[0] for item in sill_items + lintel_items)
        footprints[f_idx].extend(low_polys + railing_polys)
        solid_walls.append(unary_union([Polygon()] + ext_full_polys + int_full_polys + [i[0] for i in sill_items + lintel_items]))

        # Union exterior walls & interior walls cleanly so corners are mitered & zero-overlap
        ext_union = unary_union(ext_full_polys) if ext_full_polys else None
        int_union = unary_union(int_full_polys) if int_full_polys else None
        if int_union is not None and ext_union is not None:
            int_union = int_union.difference(ext_union)

        emit_meshes(
            ext_union, y_base, y_base + storey_h, f"ext_walls_f{f_idx}", f_idx, True, "full", wall_meshes
        )
        emit_meshes(
            int_union, y_base, y_base + storey_h, f"int_walls_f{f_idx}", f_idx, False, "full", wall_meshes
        )

        low_union = unary_union([Polygon()] + low_polys).difference(solid_walls[f_idx])
        emit_meshes(
            low_union, y_base, y_base + cfg.railing_height, f"low_walls_f{f_idx}", f_idx, True, "low", wall_meshes
        )

        for sp, yb, yt, is_ext, tag in sill_items:
            emit_meshes(sp, yb, yt, f"{tag}_f{f_idx}", f_idx, is_ext, "sill", wall_meshes)
        for lp, yb, yt, is_ext, tag in lintel_items:
            emit_meshes(lp, yb, yt, f"{tag}_f{f_idx}", f_idx, is_ext, "lintel", wall_meshes)

        # Rooms (Floors & Ceilings)
        for room in iar.storey("rooms", f_idx):
            if len(room.polygon) < 3:
                continue
            centered_poly = [(px - cx, py - cz) for px, py in room.polygon]
            rpoly = Polygon(centered_poly)
            if not rpoly.is_valid:
                rpoly = rpoly.buffer(0)
            if isinstance(rpoly, Polygon) and not rpoly.is_empty:
                footprints[f_idx].append(rpoly)
            if isinstance(rpoly, Polygon) and not rpoly.is_empty:
                pts_2d, idx = triangulate_region(rpoly.difference(wells[f_idx - 1]) if f_idx else rpoly)
                if pts_2d and idx:
                    floor_meshes.append({
                        "id": f"{room.id}_f{f_idx}",
                        "room_id": room.id,
                        "name": room.name,
                        "room_type": room.room_type,
                        "area_sqm": room.area_sqm,
                        "floor": f_idx,
                        "y": round(y_base + 0.015, 4),
                        "vertices_2d": [[round(x, 4), round(z, 4)] for x, z in pts_2d],
                        "indices": idx,
                    })
                faces = _wall_faces(
                    rpoly.difference(solid_walls[f_idx]),
                    [(shape, y_base + low, y_base + high) for shape, _, low, high in storey_openings[f_idx]],
                    y_base, y_base + cfg.storey_ceiling(f_idx),
                ) if room.id not in open_ids[f_idx] else {"indices": []}
                if faces["indices"]:
                    wall_faces.append({"id": f"face_{room.id}_f{f_idx}", "room_id": room.id, "floor": f_idx, **faces})
                covered = rpoly.difference(wells[f_idx])
                if room.id in open_ids[f_idx]:
                    # Only as much ceiling as the storey above provides
                    covered = covered.intersection(_storey_cover(iar, f_idx + 1, cx, cz) if f_idx + 1 < num_floors else Polygon())
                pts_2d, idx = triangulate_region(covered)
                if pts_2d and idx:
                    ceiling_meshes.append({
                        "id": f"ceil_{room.id}_f{f_idx}",
                        "room_id": room.id,
                        "floor": f_idx,
                        "y": round(y_base + cfg.storey_ceiling(f_idx), 4),
                        "vertices_2d": [[round(x, 4), round(z, 4)] for x, z in pts_2d],
                        "indices": idx,
                    })

        # Staircases
        rise = storey_h + floor_t
        for st in stairs[f_idx]:
            shape = outline(st)
            around = shape.buffer(0.02, join_style=2)
            stair_meshes.append({
                "id": f"{st.id}_f{f_idx}",
                "floor": f_idx,
                "shape": st.shape,
                "bounds": [round(v, 4) for v in bounds(st)],
                "y_base": y_base,
                "height": rise,
                "steps": st.steps,
                "direction": st.direction,
                "treads": [
                    {"outline": [[round(x, 3), round(z, 3)] for x, z in ring], "y": round(y_base + rise * share, 4)}
                    for ring, share in treads(st)
                ],
                **stair_mesh(st, y_base, rise),
            })
            for line in handrails(st, y_base, rise, solid_walls[f_idx], cfg.railing_height):
                add_railing("stairs", f_idx, line, solid=False)
            if f_idx < num_floors - 1:
                well_guards.append((f_idx + 1, around, arrival_edge(st)))

        # Columns
        for col in iar.storey("columns", f_idx):
            x, z = col.position[0] - cx, col.position[1] - cz
            half = col.size / 2
            section = Point(x, z).buffer(half, quad_segs=8) if col.shape == "round" else box(x - half, z - half, x + half, z + half)
            mesh = solid_mesh(section, y_base, y_base + storey_h)
            if mesh:
                column_meshes.append({
                    "id": f"{col.id}_f{f_idx}", "floor": f_idx, "shape": col.shape, "size": col.size,
                    "position": [round(x, 4), round(z, 4)], "y_base": y_base, "height": storey_h, **mesh,
                })

    # A stairwell needs a guard wherever no wall stands beside it, except where the stairs arrive
    for floor, around, arrival in well_guards:
        free = around.exterior.difference(solid_walls[floor].buffer(0.25)).difference(arrival.buffer(0.12, cap_style=2))
        for line in getattr(free, "geoms", [free]):
            pts = list(line.simplify(0.02).coords) if not line.is_empty else []
            if len(pts) >= 2 and line.length > 0.3:
                add_railing("stairwell", floor, [(x, bases[floor], z) for x, z in pts])

    slab_w = max(2.0, (max_x - min_x) + 0.6)
    slab_d = max(2.0, (max_y - min_y) + 0.6)
    roof_y = bases[num_floors] - floor_t

    # Building footprint = outer outline of a storey's walls and rooms (holes filled). Slabs
    # and roof follow this outline instead of a bounding box, so L-shaped or angled plans do
    # not get slabs/roofs over empty ground.
    outlines = [filled_outline(parts) for parts in footprints]
    # Balconies are part of a storey's floor but not of what has to be roofed over
    roofed = [
        filled_outline(polygons(
            # Take the balcony away but not the wall beside it, close the gap that leaves, drop thin rests
            shape.difference(air.buffer(0.12, join_style=2).difference(walls))
            .buffer(0.03, join_style=2).buffer(-0.12, join_style=2).buffer(0.09, join_style=2)
        ))
        if not air.is_empty else shape
        for shape, air, walls in zip(outlines, open_air, solid_walls)
    ]
    ground, top = outlines[0], roofed[-1]
    footprint_area = round(float(ground.area), 2)
    slab_mesh = solid_mesh(ground.buffer(0.15, join_style=2), -floor_t, 0.0)

    # Slabs between storeys, open where stairs come up from the storey below
    storey_slabs: List[Dict[str, Any]] = []
    for f_idx in range(1, num_floors):
        y_top = bases[f_idx]
        deck = unary_union([roofed[f_idx - 1], outlines[f_idx]]).difference(wells[f_idx - 1])
        mesh = solid_mesh(deck, y_top - floor_t, y_top)
        if mesh:
            storey_slabs.append({"id": f"storey_slab_f{f_idx}", "floor": f_idx, **mesh})

    # Roofs over what the next storey leaves uncovered
    low_roofs: List[Dict[str, Any]] = []
    for f_idx in range(num_floors - 1):
        above = outlines[f_idx + 1]
        openings_above = storey_openings[f_idx + 1]
        found, edges = lower_roofs(
            roofed[f_idx].difference(above), above, f_idx, bases[f_idx + 1], cfg.storey_wall_height(f_idx + 1),
            cfg.roof_type, cfg.roof_pitch_deg,
            [shape for shape, kind, _, _ in openings_above if kind == "door"],
            [(shape, low) for shape, kind, low, _ in openings_above if kind == "window"],
        )
        low_roofs += found
        for edge in edges:
            add_railing("terrace", f_idx + 1, [(x, bases[f_idx + 1], z) for x, z in edge])

    roof: Dict[str, Any] = {
        "type": "flat",
        "position": [0.0, round(roof_y, 3), 0.0],
        "size": [round(slab_w + 0.6, 3), 0.25, round(slab_d + 0.6, 3)],
    }
    pitched = None
    if iar.config.roof_type != "flat" and not top.is_empty:
        pitched = build_pitched_roof(top, roof_y, iar.config.roof_type, iar.config.roof_pitch_deg)
        if pitched is None:
            roof["note"] = (
                "A pitched roof cannot be generated for this outline (it combines inward corners "
                "with angled walls), so a flat roof is shown."
            )
        elif pitched["type"] != iar.config.roof_type:
            roof["note"] = "The outline is not rectangular, so a hip roof was used instead of a gable roof."
    if pitched:
        roof.update(pitched)
    else:
        flat = top.buffer(0.3, join_style=2)
        roof.update(solid_mesh(flat, roof_y, roof_y + 0.25) or {})
        roof["surface_area_sqm"] = round(float(flat.area), 2)
        roof["peak_y"] = round(roof_y + 0.25, 3)

    return {
        "center_offset": [round(cx, 4), round(cz, 4)],
        "num_floors": num_floors,
        "wall_height": wall_h,
        "storeys": [
            {
                "floor": f, "base": round(bases[f], 4), "wall_height": cfg.storey_wall_height(f),
                "ceiling_height": round(cfg.storey_ceiling(f), 4),
            }
            for f in range(num_floors)
        ],
        "floor_thickness": floor_t,
        "footprint_area_sqm": footprint_area,
        "slab": {
            "position": [0.0, -floor_t * 0.5, 0.0],
            "size": [round(slab_w, 3), floor_t, round(slab_d, 3)],
            **(slab_mesh or {}),
        },
        "storey_slabs": storey_slabs,
        "roof": roof,
        "lower_roofs": low_roofs,
        "walls": wall_meshes,
        "doors": door_meshes,
        "windows": window_meshes,
        "floors": floor_meshes,
        "ceilings": ceiling_meshes,
        "staircases": stair_meshes,
        "railings": railings,
        "columns": column_meshes,
        "wall_faces": wall_faces,
    }
