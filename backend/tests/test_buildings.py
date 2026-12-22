"""Stair shapes, storey heights, balconies, columns, lower roofs, room finishes and furniture."""
import json

import numpy as np
import pytest
import trimesh
from pydantic import ValidationError
from shapely.affinity import rotate
from shapely.geometry import Point, Polygon, box

from app.geometry.exporter import build_trimesh_scene
from app.geometry.furniture import generate_room_furniture
from app.geometry.furniture_assets import EXTRA_HEIGHT, FURNITURE_DIMENSIONS, build_furniture_parts, ensure_furniture_glb
from app.geometry.quantities import compute_quantities
from app.geometry.reconstructor import reconstruct_3d_scene
from app.geometry.stairs import outline, treads
from app.schemas.iar import (
    ArchitecturalConfig, ColumnElement, DoorElement, IARModel, RoomPolygon, StaircaseElement, WallSegment, WindowElement,
)
from app.schemas.project import ModelCustomization

CEILING_ITEMS = {"ceiling_fan", "ceiling_light"}

STAIRS = {
    "straight": [(8, 1), (9, 1), (9, 5), (8, 5)],
    "l_shaped": [(6.5, 2), (9.5, 2), (9.5, 5.2), (6.5, 5.2)],
    "u_shaped": [(7, 2), (9.2, 2), (9.2, 5), (7, 5)],
    "spiral": [(7, 2), (8.8, 2), (8.8, 3.8), (7, 3.8)],
}


def _wall(wid, a, b, floor=0, ext=True, kind="wall", t=0.2):
    return WallSegment(id=wid, start=a, end=b, floor=floor, is_exterior=ext, kind=kind, thickness=t)


def _room(rid, kind, ring, floor=0):
    return RoomPolygon(id=rid, name=rid, room_type=kind, polygon=ring, area_sqm=Polygon(ring).area, floor=floor)


def house(shape="u_shaped", roof="hip", door_to_roof=False) -> IARModel:
    """10 x 8 m on two floors, a 4 x 6 m garage beside it and a 3 x 1.5 m balcony upstairs."""
    main = [(0, 0), (10, 0), (10, 8), (0, 8)]
    walls = [_wall(f"g{i}", main[i], main[(i + 1) % 4]) for i in range(4)]
    walls += [_wall(f"u{i}", main[i], main[(i + 1) % 4], 1) for i in range(4)]
    walls += [
        _wall("s1", (10, 1), (14, 1)), _wall("s2", (14, 1), (14, 7)), _wall("s3", (14, 7), (10, 7)),
        _wall("mid", (5, 0), (5, 8), ext=False, t=0.12),
        _wall("b1", (1, 8), (1, 9.5), 1, kind="railing", t=0.1), _wall("b2", (1, 9.5), (4, 9.5), 1, kind="railing", t=0.1),
        _wall("b3", (4, 9.5), (4, 8), 1, kind="low_wall", t=0.1),
    ]
    doors = [
        DoorElement(id="D1", wall_id="mid", width=0.9),
        DoorElement(id="D2", wall_id="s3", width=3, style="garage", swing_direction="sliding"),
        DoorElement(id="D3", wall_id="u2", position_ratio=0.75, width=0.9, floor=1),
    ]
    if door_to_roof:
        doors.append(DoorElement(id="D4", wall_id="u1", width=0.9, floor=1))
    return IARModel(
        config=ArchitecturalConfig(num_floors=2, roof_type=roof, floor_wall_heights={1: 2.6}),
        walls=walls,
        rooms=[
            _room("living", "living_room", [(0, 0), (5, 0), (5, 8), (0, 8)]),
            _room("hall", "hallway", [(5, 0), (10, 0), (10, 8), (5, 8)]),
            _room("garage", "garage", [(10, 1), (14, 1), (14, 7), (10, 7)]),
            _room("bed", "bedroom", main, 1),
            _room("balcony", "balcony", [(1, 8), (4, 8), (4, 9.5), (1, 9.5)], 1),
        ],
        doors=doors,
        windows=[WindowElement(id="W1", wall_id="g0", position_ratio=0.25, width=1.5)],
        staircases=[StaircaseElement(id="S", polygon=STAIRS[shape], shape=shape, steps=17)],
        columns=[ColumnElement(id="C", position=(13, 9), shape="round")],
        bounds_meters=(0, 0, 14, 10),
    )


def _solid(mesh) -> trimesh.Trimesh:
    return trimesh.Trimesh(np.array(mesh["vertices"]).reshape(-1, 3), np.array(mesh["indices"]).reshape(-1, 3))


@pytest.mark.parametrize("shape", STAIRS)
def test_every_stair_shape_climbs_one_storey_evenly(shape):
    stair = StaircaseElement(id="S", polygon=STAIRS[shape], shape=shape, steps=17)
    found = treads(stair)
    shares = [share for _, share in found]
    assert shares == sorted(shares) and shares[-1] <= 1.0
    steps = np.diff([0.0, *shares, 1.0])
    assert steps.max() <= 1 / 17 + 1e-6  # nobody has to climb two steps at once
    area = outline(stair).buffer(0.02)
    assert all(area.covers(Polygon(ring)) for ring, _ in found)

    scene = reconstruct_3d_scene(house(shape))
    built = scene["staircases"][0]
    assert built["height"] == pytest.approx(3.2)
    assert max(t["y"] for t in built["treads"]) == pytest.approx(3.2, abs=0.2)
    # The floor above is open over the stairs
    slab = _solid(scene["storey_slabs"][0])
    cx, cz = scene["center_offset"]
    middle = Polygon(found[len(found) // 2][0]).centroid
    hits = slab.triangles[slab.face_normals[:, 1] > 0.9][:, :, [0, 2]]
    assert not any(Polygon(t).buffer(-1e-6).contains(Point(middle.x - cx, middle.y - cz)) for t in hits)


@pytest.mark.parametrize("roof,door_to_roof", [("flat", True), ("hip", False), ("gable", False)])
def test_storeys_balcony_and_garage_roof(roof, door_to_roof):
    iar = house("u_shaped", roof, door_to_roof)
    scene = reconstruct_3d_scene(iar)
    json.dumps(scene)
    assert [(s["base"], s["wall_height"]) for s in scene["storeys"]] == [(0.0, 3.0), (3.2, 2.6)]
    for key in ("storey_slabs", "staircases", "lower_roofs", "columns"):
        assert scene[key], key
        for mesh in scene[key]:
            assert _solid(mesh).volume > 0, mesh["id"]

    # The garage is roofed on its own; a flat roof that a door leads to is a terrace with a guard
    lower = scene["lower_roofs"][0]
    assert lower["terrace"] is door_to_roof
    assert lower["surface_area_sqm"] >= 23
    kinds = {r["kind"] for r in scene["railings"]}
    assert {"balcony", "stairs", "stairwell"} <= kinds
    assert ("terrace" in kinds) is door_to_roof
    # Railings go round the balcony except on the house side and the low wall
    assert sum(r["length_m"] for r in scene["railings"] if r["kind"] == "balcony") == pytest.approx(4.5, abs=0.2)
    assert any(w["kind"] == "low" for w in scene["walls"])
    # Nothing covers a balcony on the top floor
    assert not any(c["room_id"] == "balcony" for c in scene["ceilings"])

    q = {i["key"]: i["quantity"] for i in compute_quantities(iar, scene, {})["items"]}
    assert (q["doors"], q["garage_doors"], q["columns"]) == (len(iar.doors) - 1, 1, 1)
    # A terrace is a floor, not roof covering
    assert (q["roofing"] > scene["roof"]["surface_area_sqm"]) is not door_to_roof
    exported = build_trimesh_scene(scene, ModelCustomization())
    low, high = exported.bounds
    assert high[1] == pytest.approx(scene["roof"]["peak_y"], abs=0.3) and low[1] == pytest.approx(-0.2, abs=0.01)


def test_storey_heights_must_leave_room_for_doors():
    with pytest.raises(ValidationError):
        ArchitecturalConfig(num_floors=2, floor_wall_heights={1: 1.9})
    assert ArchitecturalConfig(num_floors=3, floor_wall_heights={1: 2.6}).storey_base(2) == pytest.approx(6.0)


def test_room_finishes_reach_the_model_file():
    scene = reconstruct_3d_scene(house())
    custom = ModelCustomization(room_finishes={"living": {"floor_material": "tile", "floor_color": "#ff0000", "wall_color": "#00ff00"}})
    exported = build_trimesh_scene(scene, custom)
    colours = {tuple(g.visual.material.baseColorFactor[:3]) for g in exported.geometry.values()}
    assert (255, 0, 0) in colours and (0, 255, 0) in colours


@pytest.mark.parametrize("kind", sorted(FURNITURE_DIMENSIONS))
def test_furniture_model_has_its_listed_size(kind):
    bounds = np.array([part.bounds for part in build_furniture_parts(kind)])
    low, high = bounds[:, 0].min(axis=0), bounds[:, 1].max(axis=0)
    width, height, depth = FURNITURE_DIMENSIONS[kind]
    wanted = np.array([[-width / 2, 0, -depth / 2], [width / 2, EXTRA_HEIGHT.get(kind, height), depth / 2]])
    # A tap may reach over the edge of a bath; nothing else sticks out by more than a few centimetres
    assert (low >= wanted[0] - 0.14).all() and (high <= wanted[1] + 0.14).all()
    if kind not in CEILING_ITEMS | {"washbasin"}:  # these hang from the ceiling or on the wall
        assert low[1] == pytest.approx(0, abs=0.02)
        assert (high - low) == pytest.approx(wanted[1] - wanted[0], abs=0.14)
    assert all(np.isfinite(part.vertex_normals).all() for part in build_furniture_parts(kind))
    assert ensure_furniture_glb(kind).read_bytes()[:4] == b"glTF"


def test_furniture_keeps_clear_of_stairs_doors_and_low_windows():
    iar = house()
    cx, cz = reconstruct_3d_scene(iar)["center_offset"]
    items = generate_room_furniture(iar, cx, cz)
    assert {"living", "bed"} <= {item.room_id for item in items}

    def footprint(item):
        w, _, d = FURNITURE_DIMENSIONS[item.kind]
        x, z = item.position[0] + cx, item.position[2] + cz
        return rotate(box(x - w / 2, z - d / 2, x + w / 2, z + d / 2), -np.degrees(item.rotation_y), origin=(x, z))

    rooms = {r.id: Polygon(r.polygon) for r in iar.rooms}
    stair = outline(iar.staircases[0])
    in_front_of_window = box(1.75, 0, 3.25, 0.5)  # W1, its sill is 0.9 m high
    for item in items:
        shape = footprint(item)
        assert rooms[item.room_id].buffer(0.05).covers(shape), item.kind
        if item.kind in CEILING_ITEMS:
            continue
        assert shape.intersection(stair).area < 0.01, item.kind
        if item.room_id == "living" and FURNITURE_DIMENSIONS[item.kind][1] > 0.95:
            assert shape.intersection(in_front_of_window).area < 0.01, item.kind
