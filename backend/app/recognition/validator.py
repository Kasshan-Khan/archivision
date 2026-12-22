import math
from pathlib import Path
from typing import Any, Dict, List
import cv2
import numpy as np
from shapely.affinity import rotate as shp_rotate
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

from app.processors.base import ProcessedPlan
from app.schemas.iar import IARModel
from app.schemas.project import ModelCustomization


def generate_diagnostic_images(
    pdir: Path,
    plan: ProcessedPlan,
    iar: IARModel,
) -> None:
    diag_dir = pdir / "diagnostics"
    diag_dir.mkdir(parents=True, exist_ok=True)
    ppm = iar.scale.pixels_per_meter

    # 1. Preprocessed image (clean grayscale + binary tint)
    cv2.imwrite(str(diag_dir / "preprocessed.png"), plan.gray)

    # 2. Isolated wall mask
    cv2.imwrite(str(diag_dir / "wall_mask.png"), plan.wall_mask)

    # 3. Centerlines & Nodes
    center_vis = plan.image_bgr.copy()
    for w in iar.walls:
        p1 = (int(round(w.start[0] * ppm)), int(round(w.start[1] * ppm)))
        p2 = (int(round(w.end[0] * ppm)), int(round(w.end[1] * ppm)))
        col = (212, 182, 6) if w.is_exterior else (241, 102, 99)
        cv2.line(center_vis, p1, p2, col, 3, cv2.LINE_AA)
        cv2.circle(center_vis, p1, 4, (0, 220, 255), -1)
        cv2.circle(center_vis, p2, 4, (0, 220, 255), -1)
    cv2.imwrite(str(diag_dir / "centerlines.png"), center_vis)

    # 4. Doors & Windows
    open_vis = center_vis.copy()
    wall_map = {w.id: w for w in iar.walls}
    for d in iar.doors:
        w = wall_map.get(d.wall_id)
        if not w:
            continue
        cx = int(round((w.start[0] + (w.end[0] - w.start[0]) * d.position_ratio) * ppm))
        cy = int(round((w.start[1] + (w.end[1] - w.start[1]) * d.position_ratio) * ppm))
        r = max(8, int(round(d.width * ppm * 0.5)))
        cv2.circle(open_vis, (cx, cy), r, (129, 185, 16), 2, cv2.LINE_AA)
        cv2.putText(open_vis, "D", (cx - 5, cy + 5), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (16, 150, 80), 2)
    for win in iar.windows:
        w = wall_map.get(win.wall_id)
        if not w:
            continue
        cx = int(round((w.start[0] + (w.end[0] - w.start[0]) * win.position_ratio) * ppm))
        cy = int(round((w.start[1] + (w.end[1] - w.start[1]) * win.position_ratio) * ppm))
        cv2.rectangle(open_vis, (cx - 12, cy - 6), (cx + 12, cy + 6), (248, 189, 56), 2)
    cv2.imwrite(str(diag_dir / "openings.png"), open_vis)

    # 5. Room Segmentation
    room_vis = plan.image_bgr.copy()
    overlay = room_vis.copy()
    rng = np.random.default_rng(42)
    for r in iar.rooms:
        if len(r.polygon) < 3:
            continue
        pts = np.array(
            [[int(round(px * ppm)), int(round(py * ppm))] for px, py in r.polygon],
            dtype=np.int32,
        )
        color = [int(c) for c in rng.integers(80, 230, size=3)]
        cv2.fillPoly(overlay, [pts], color)
        cv2.polylines(room_vis, [pts], True, (255, 180, 0), 2)
    cv2.addWeighted(overlay, 0.35, room_vis, 0.65, 0, room_vis)
    for r in iar.rooms:
        if len(r.polygon) < 3:
            continue
        cx = int(round(sum(p[0] for p in r.polygon) / len(r.polygon) * ppm))
        cy = int(round(sum(p[1] for p in r.polygon) / len(r.polygon) * ppm))
        cv2.putText(
            room_vis,
            f"{r.name} ({r.area_sqm}m2)",
            (max(10, cx - 50), cy),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.45,
            (20, 20, 20),
            2,
            cv2.LINE_AA,
        )
    cv2.imwrite(str(diag_dir / "rooms.png"), room_vis)


def validate_architecture(
    iar: IARModel, custom: ModelCustomization, center_offset: List[float] | None = None
) -> Dict[str, Any]:
    """Run geometric sanity checks on walls, rooms, openings, and furniture."""
    issues: List[Dict[str, str]] = []
    wall_lines = {w.id: LineString([w.start, w.end]) for w in iar.walls}
    wall_list = list(iar.walls)

    # 1. Disconnected walls & unintended small gaps
    disconnected = 0
    near_gaps = 0
    for i, w in enumerate(wall_list):
        li = wall_lines[w.id]
        p1, p2 = Point(w.start), Point(w.end)
        min_d1, min_d2 = 1e9, 1e9
        for j, w2 in enumerate(wall_list):
            if i == j or w2.floor != w.floor:
                continue
            lj = wall_lines[w2.id]
            min_d1 = min(min_d1, p1.distance(lj))
            min_d2 = min(min_d2, p2.distance(lj))
        if min_d1 > 0.35 and min_d2 > 0.35:
            disconnected += 1
        elif (0.04 < min_d1 < 0.28) or (0.04 < min_d2 < 0.28):
            near_gaps += 1

    if disconnected:
        issues.append({
            "severity": "warning",
            "category": "disconnected_walls",
            "message": f"{disconnected} wall(s) have both endpoints disconnected (>0.35m from neighbors).",
        })
    if near_gaps:
        issues.append({
            "severity": "warning",
            "category": "unintended_gaps",
            "message": f"{near_gaps} wall endpoint(s) sit 4–28cm away from another wall; consider snapping.",
        })

    # 2. Duplicate walls
    dup_count = 0
    for i in range(len(wall_list)):
        for j in range(i + 1, len(wall_list)):
            if wall_list[i].floor != wall_list[j].floor:
                continue
            la, lb = wall_lines[wall_list[i].id], wall_lines[wall_list[j].id]
            if la.distance(lb) < 0.08 and abs(la.length - lb.length) < 0.2:
                if la.interpolate(0.5, normalized=True).distance(lb) < 0.1:
                    dup_count += 1
    if dup_count:
        issues.append({
            "severity": "warning",
            "category": "duplicate_walls",
            "message": f"{dup_count} potentially duplicate overlapping wall pair(s).",
        })

    # 3. Invalid room polygons
    invalid_rooms = 0
    room_polys: Dict[str, Polygon] = {}
    for r in iar.rooms:
        p = Polygon(r.polygon) if len(r.polygon) >= 3 else Polygon()
        if p.is_empty or not p.is_valid or p.area < 0.5:
            invalid_rooms += 1
        else:
            room_polys[r.id] = p
    if invalid_rooms:
        issues.append({
            "severity": "error",
            "category": "invalid_rooms",
            "message": f"{invalid_rooms} room polygon(s) are invalid or under 0.5 m².",
        })

    # 4. Invalid openings
    bad_openings = 0
    for d in iar.doors:
        wl = wall_lines.get(d.wall_id)
        if wl is None or d.width > wl.length + 0.1:
            bad_openings += 1
    for win in iar.windows:
        wl = wall_lines.get(win.wall_id)
        if wl is None or win.width > wl.length + 0.1:
            bad_openings += 1
    if bad_openings:
        issues.append({
            "severity": "error",
            "category": "invalid_openings",
            "message": f"{bad_openings} door/window opening(s) have invalid host wall or exceed wall length.",
        })

    # 5. Furniture outside rooms & furniture collisions
    cx, cz = (center_offset[0], center_offset[1]) if center_offset else (0.0, 0.0)
    if not center_offset and iar.walls:
        xs = [w.start[0] for w in iar.walls] + [w.end[0] for w in iar.walls]
        ys = [w.start[1] for w in iar.walls] + [w.end[1] for w in iar.walls]
        cx, cz = 0.5 * (min(xs) + max(xs)), 0.5 * (min(ys) + max(ys))

    outside_furn = 0
    furn_collisions = 0
    room_floor = {r.id: r.floor for r in iar.rooms}
    floor_fps: List[tuple] = []
    for item in custom.furniture:
        if item.kind in ("ceiling_light", "ceiling_fan", "rug"):
            continue
        px, pz = item.position[0] + cx, item.position[2] + cz
        w, _, d = item.dimensions
        fp = box(px - w * 0.5, pz - d * 0.5, px + w * 0.5, pz + d * 0.5)
        if abs(item.rotation_y) > 1e-4:
            fp = shp_rotate(fp, -math.degrees(item.rotation_y), origin=(px, pz))
        rp = room_polys.get(item.room_id)
        if rp is not None and not rp.buffer(0.05).contains(fp):
            outside_furn += 1
        level = room_floor.get(item.room_id, 0)
        for prev_level, prev in floor_fps:
            if prev_level == level and fp.intersection(prev).area > 0.02:
                furn_collisions += 1
        floor_fps.append((level, fp))

    if outside_furn:
        issues.append({
            "severity": "warning",
            "category": "furniture_outside_room",
            "message": f"{outside_furn} furniture item(s) extend outside their assigned room boundary.",
        })
    if furn_collisions:
        issues.append({
            "severity": "warning",
            "category": "furniture_collisions",
            "message": f"{furn_collisions} furniture overlap(s) detected.",
        })

    # 6. Storeys: a way up, and support from the floor below
    for f in range(iar.config.num_floors - 1):
        if not iar.storey("staircases", f):
            issues.append({
                "severity": "warning",
                "category": "missing_stairs",
                "message": f"No staircase leads from floor {f + 1} to floor {f + 2}. Add one with the stairs tool in the 2D editor.",
            })
        if iar.has_own_layout(f + 1):
            below, above = (
                unary_union([Polygon(r.polygon).buffer(0.01) for r in iar.storey("rooms", k) if len(r.polygon) >= 3] or [Polygon()])
                for k in (f, f + 1)
            )
            if above.area > 1 and below.area > 1 and above.intersection(below).area < 0.6 * above.area:
                issues.append({
                    "severity": "warning",
                    "category": "floor_alignment",
                    "message": f"Much of floor {f + 2} is not above floor {f + 1}. Check its position in the 2D editor.",
                })

    return {
        "valid": not any(i["severity"] == "error" for i in issues),
        "issue_count": len(issues),
        "issues": issues,
        "metrics": {
            "walls": len(iar.walls),
            "rooms": len(iar.rooms),
            "doors": len(iar.doors),
            "windows": len(iar.windows),
            "furniture": len(custom.furniture),
            "disconnected_walls": disconnected,
            "near_gaps": near_gaps,
            "duplicate_walls": dup_count,
            "invalid_rooms": invalid_rooms,
            "invalid_openings": bad_openings,
            "furniture_outside_room": outside_furn,
            "furniture_collisions": furn_collisions,
        },
    }
