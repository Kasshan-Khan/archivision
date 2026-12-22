"""A separate drawing for each floor: upload, recognition, alignment, calibration and 3D."""
from pathlib import Path

import fitz
import numpy as np
import pytest
from fastapi.testclient import TestClient
from shapely.geometry import MultiPoint, Point, Polygon

from app.geometry.exporter import build_trimesh_scene
from app.geometry.reconstructor import reconstruct_3d_scene
from app.geometry.storeys import align_floor, best_offset, calibrate_floor
from app.main import app
from app.schemas.iar import (
    ArchitecturalConfig, DoorElement, FloorPlan, IARModel, RoomPolygon, ScaleInfo, StaircaseElement, WallSegment,
)
from app.schemas.project import ModelCustomization
from app.services import storage

client = TestClient(app)
SAMPLES = Path(__file__).resolve().parents[2] / "samples"
GROUND, UPPER = SAMPLES / "sample_two_storey_ground.png", SAMPLES / "sample_two_storey_upper.png"


def _rect(prefix, x0, y0, x1, y1, floor=0):
    pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    return [
        WallSegment(id=f"{prefix}{i}", start=pts[i], end=pts[(i + 1) % 4], floor=floor, is_exterior=True)
        for i in range(4)
    ]


def _room(rid, x0, y0, x1, y1, floor=0):
    return RoomPolygon(
        id=rid, name=rid, polygon=[(x0, y0), (x1, y0), (x1, y1), (x0, y1)], area_sqm=(x1 - x0) * (y1 - y0), floor=floor
    )


def _two_floors(**upper) -> IARModel:
    """10 x 8 m ground floor; 6 x 8 m upper floor whose drawing starts 2 m further right."""
    stair = [(1.0, 5.0), (4.0, 5.0), (4.0, 6.0), (1.0, 6.0)]
    return IARModel(
        config=ArchitecturalConfig(num_floors=2),
        walls=[*_rect("a", 0, 0, 10, 8), WallSegment(id="a4", start=(6, 0), end=(6, 8)), *_rect("b", 2, 0, 8, 8, 1)],
        rooms=[_room("r1", 0, 0, 6, 8), _room("r2", 6, 0, 10, 8), _room("u1", 2, 0, 8, 8, 1)],
        staircases=[
            StaircaseElement(id="s1", polygon=stair, direction="east", steps=12),
            StaircaseElement(id="s2", polygon=[(x + 2, y) for x, y in stair], floor=1, direction="east", steps=12),
        ],
        floor_plans=[FloorPlan(floor=1, **upper)],
    )


def _upload(path: Path, pid=None, floor=0):
    data = {"floor": str(floor), **({"project_id": pid} if pid else {})}
    return client.post("/api/upload", files={"file": (path.name, path.read_bytes())}, data=data)


def _project(pid):
    return client.get(f"/api/projects/{pid}").json()


@pytest.fixture(scope="module")
def house():
    pid = _upload(GROUND).json()["project_id"]
    assert client.post(f"/api/analyze/{pid}").status_code == 200
    ground = _project(pid)["iar"]
    ground["rooms"][0]["name"] = "My room"
    client.post(f"/api/architecture/{pid}/update", json={"iar": ground})
    assert _upload(UPPER, pid, 1).status_code == 200
    assert client.post(f"/api/analyze/{pid}").json()["floors"] == [1]  # the ground floor is already read
    yield pid
    storage.delete_project(pid)


# --- recognition and alignment


def test_second_drawing_is_read_at_its_own_scale_and_lined_up(house):
    iar = _project(house)["iar"]
    plan = iar["floor_plans"][0]
    assert iar["config"]["num_floors"] == 2
    assert iar["scale"]["pixels_per_meter"] == pytest.approx(100, rel=0.01)
    assert plan["scale"]["pixels_per_meter"] == pytest.approx(90, rel=0.01)
    # Drawn with its corner at pixel (190, 130); the ground floor's corner is at (120, 120)
    assert plan["offset"][0] == pytest.approx(1.20 - 190 / 90, abs=0.03)
    assert plan["offset"][1] == pytest.approx(1.20 - 130 / 90, abs=0.03)
    assert {r["name"] for r in iar["rooms"] if r["floor"] == 1} == {"Bedroom", "Study", "Landing"}
    assert "My room" in {r["name"] for r in iar["rooms"]}, "edits on another floor were lost"
    ids = [e["id"] for k in ("walls", "doors", "windows", "rooms", "staircases") for e in iar[k]]
    assert len(ids) == len(set(ids))


def test_3d_model_uses_both_layouts(house):
    client.post(f"/api/generate-3d/{house}")
    model = client.get(f"/api/model/{house}").json()
    scene = model["scene"]
    assert sum(f["floor"] == 0 for f in scene["floors"]) == 4
    assert sum(f["floor"] == 1 for f in scene["floors"]) == 3
    assert [s["floor"] for s in scene["staircases"]] == [0], "the arriving flight must not go through the roof"
    # Roof over the 6 x 8 m upper floor only (0.08 m half wall + 0.3 m overhang all round)
    assert scene["roof"]["surface_area_sqm"] == pytest.approx(6.76 * 8.76, rel=0.02)
    upstairs = {r["id"] for r in model["iar"]["rooms"] if r["floor"] == 1}
    furniture = [i for i in model["customization"]["furniture"] if i["room_id"] in upstairs]
    assert furniture
    # Stored heights are relative to the storey, and the export puts each item inside its storey once
    base = scene["wall_height"] + scene["floor_thickness"]
    built = build_trimesh_scene(scene, ModelCustomization(**model["customization"]))
    for item in furniture:
        assert 0 <= item["position"][1] < scene["wall_height"]
        parts = [n for n in built.graph.nodes_geometry if n.startswith(f"{item['id']}_{item['kind']}_")]
        low = min(built.geometry[built.graph[n][1]].bounds[0][1] for n in parts)
        assert base - 0.01 <= low < base + scene["wall_height"]
    for fmt in ("glb", "dxf", "pdf", "csv"):
        assert client.get(f"/api/export/{house}?format={fmt}").status_code == 200


def test_offset_prefers_walls_on_walls_and_stairs_on_stairs():
    iar = _two_floors()
    assert best_offset(iar.storey("walls", 0), iar.storey("walls", 1))[0] == (-2.0, 0.0)
    quality = align_floor(iar, 1)
    assert quality == pytest.approx(1.0)
    assert iar.floor_plan(1).offset == (-2.0, 0.0)
    assert iar.staircases[1].polygon == iar.staircases[0].polygon


def test_calibrating_one_floor_leaves_the_other_alone():
    iar = _two_floors(scale=ScaleInfo(pixels_per_meter=100, calibrated=True, source="detected"), offset_source="user")
    before = [w.model_dump() for w in iar.walls if w.floor == 0]
    calibrate_floor(iar, 1, 200)
    assert [w.model_dump() for w in iar.walls if w.floor == 0] == before
    xs = [p[0] for w in iar.walls if w.floor == 1 for p in (w.start, w.end)]
    assert (min(xs), max(xs)) == (3.5, 6.5)  # half the size around the same middle
    # A drawing point still lands on the same wall: left edge was pixel 200 at 100 px/m
    plan = iar.floor_plan(1)
    assert 200 / plan.scale.pixels_per_meter + plan.offset[0] == pytest.approx(3.5)


def test_calibrating_the_ground_floor_rescales_floors_that_borrowed_its_scale():
    iar = _two_floors(scale=ScaleInfo(pixels_per_meter=100, source="estimated"), offset=(-2.0, 0.0))
    align_floor(iar, 1)
    calibrate_floor(iar, 0, 50)
    for floor, width in ((0, 20.0), (1, 12.0)):
        xs = [p[0] for w in iar.walls if w.floor == floor for p in (w.start, w.end)]
        assert max(xs) - min(xs) == pytest.approx(width)
        assert min(xs) == pytest.approx(0.0)


# --- geometry


def _surface(mesh) -> Polygon:
    pts = mesh["vertices_2d"]
    tris = np.reshape(mesh["indices"], (-1, 3))
    return sum((Polygon([pts[i] for i in t]).area for t in tris))


def test_stairs_open_the_floor_above_and_climb_in_their_direction():
    iar = _two_floors()
    align_floor(iar, 1)
    scene = reconstruct_3d_scene(iar)
    stairs = scene["staircases"]
    assert len(stairs) == 1
    v = np.reshape(stairs[0]["vertices"], (-1, 3))
    x0, x1 = v[:, 0].min(), v[:, 0].max()
    rise = stairs[0]["height"]
    assert v[v[:, 0] < x0 + 0.01][:, 1].max() == pytest.approx(rise / 12, abs=0.01)
    assert v[v[:, 0] > x1 - 0.01][:, 1].max() == pytest.approx(rise, abs=0.01)
    upper = next(f for f in scene["floors"] if f["floor"] == 1)
    ceiling = next(c for c in scene["ceilings"] if c["room_id"] == "r1")
    assert _surface(upper) == pytest.approx(6 * 8 - 3, abs=0.05)
    assert _surface(ceiling) == pytest.approx(6 * 8 - 3, abs=0.05)
    bx0, bz0, bx1, bz1 = stairs[0]["bounds"]
    deck = np.reshape(scene["storey_slabs"][0]["vertices"], (-1, 3))
    corners = MultiPoint([(x, z) for x, _, z in deck])
    assert all(corners.distance(Point(c)) < 0.01 for c in ((bx0, bz0), (bx1, bz1)))


def test_a_floor_with_its_own_plan_never_borrows_ground_floor_elements():
    iar = _two_floors()
    iar.doors = [DoorElement(id="d", wall_id="a0")]
    iar.rooms = [r for r in iar.rooms if r.floor == 0]
    assert iar.storey("doors", 1) == [] and iar.storey("rooms", 1) == []
    assert {f["floor"] for f in reconstruct_3d_scene(iar)["floors"]} == {0}


# --- files


def test_replacing_and_removing_only_touches_that_floor():
    assert _upload(UPPER, None, 1).status_code == 400
    pid = _upload(GROUND).json()["project_id"]
    try:
        assert _upload(UPPER, pid, 12).status_code == 422
        _upload(UPPER, pid, 1)
        assert client.post(f"/api/analyze/{pid}").json()["floors"] == [0, 1]
        full = _project(pid)
        assert [f["analyzed"] for f in full["floors"]] == [True, True]
        assert client.get(f"/api/projects/{pid}/preview?floor=1").content != client.get(f"/api/projects/{pid}/preview").content
        assert all("floor=1" in s["url"] for s in client.get(f"/api/diagnostics/{pid}?floor=1").json()["stages"])

        # A drawing that cannot be read leaves the rest of the building intact
        bad = client.post(
            "/api/upload", files={"file": ("bad.dxf", b"not a drawing")}, data={"project_id": pid, "floor": "2"}
        )
        assert bad.status_code == 200
        client.post(f"/api/analyze/{pid}?floor=2")
        p = _project(pid)
        assert p["status"] == "analyzed" and p["error_message"] and p["floors"][2]["error"]
        assert p["iar"]["walls"] == full["iar"]["walls"] and p["iar"]["config"]["num_floors"] == 2

        client.delete(f"/api/projects/{pid}/source?floor=1")
        p = _project(pid)
        assert [f["floor"] for f in p["floors"]] == [0, 2]
        assert p["iar"]["floor_plans"] == [] and all(w["floor"] == 0 for w in p["iar"]["walls"])
        assert [w for w in full["iar"]["walls"] if w["floor"] == 0] == p["iar"]["walls"]
        rooms = {r["id"] for r in p["iar"]["rooms"]}
        assert all(i["room_id"] in rooms for i in p["customization"]["furniture"])
        for version in client.get(f"/api/architecture/{pid}/versions").json()["versions"]:
            assert not storage.get_version(pid, version["id"]).floor_plans
    finally:
        storage.delete_project(pid)


def test_pages_of_one_pdf_become_floors(tmp_path):
    doc = fitz.open()
    for path in (GROUND, UPPER, GROUND):
        page = doc.new_page(width=600, height=600)
        page.insert_image(page.rect, filename=str(path))
    pdf = tmp_path / "set.pdf"
    doc.save(pdf)
    res = _upload(pdf).json()
    pid = res["project_id"]
    try:
        assert res["page_count"] == 3 and res["preview_url"]
        floors = client.post(f"/api/projects/{pid}/floors/from-pdf").json()["floors"]
        assert [(f["floor"], f["page_index"]) for f in floors] == [(0, 0), (1, 1), (2, 2)]
        page2 = client.get(f"/api/projects/{pid}/preview?floor=1").content
        assert client.post(f"/api/projects/{pid}/floors/2/page/2").json()["floors"][2]["page_index"] == 1
        assert client.get(f"/api/projects/{pid}/preview?floor=2").content == page2
        assert client.post(f"/api/projects/{pid}/floors/2/page/9").status_code == 400
        broken = client.post("/api/upload", files={"file": ("x.pdf", b"%PDF-nope")}, data={"project_id": pid})
        assert broken.status_code == 400 and len(_project(pid)["floors"]) == 3
    finally:
        storage.delete_project(pid)
