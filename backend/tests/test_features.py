"""Roofs, quantities, 2D exports, straightening and plan history."""
import csv
import io
import math
from collections import Counter

import cv2
import ezdxf
import fitz
import numpy as np
import pytest
import trimesh
from fastapi.testclient import TestClient
from shapely.geometry import Polygon, box

from app.geometry.plan_exports import export_dxf
from app.geometry.quantities import compute_quantities, quantities_csv
from app.geometry.reconstructor import reconstruct_3d_scene
from app.geometry.roof import OVERHANG, build_pitched_roof, covering_rectangles
from app.main import app
from app.processors.image_processor import preprocess_image_array, rectify_photographed_page
from app.schemas.iar import ArchitecturalConfig, DoorElement, IARModel, RoomPolygon, WallSegment, WindowElement
from app.services import storage

client = TestClient(app)

L_SHAPE = Polygon([(0, 0), (10, 0), (10, 5), (5, 5), (5, 9), (0, 9)])


def _box_house(floors: int = 1, **config) -> IARModel:
    """One 6 x 4 m room (wall centre lines), 0.2 m walls, one door, one window."""
    pts = [(0.0, 0.0), (6.0, 0.0), (6.0, 4.0), (0.0, 4.0)]
    walls = [
        WallSegment(id=f"w{i}", start=pts[i], end=pts[(i + 1) % 4], thickness=0.2, height=3.0, is_exterior=True)
        for i in range(4)
    ]
    return IARModel(
        config=ArchitecturalConfig(num_floors=floors, wall_height=3.0, ceiling_height=2.8, floor_thickness=0.2, **config),
        walls=walls,
        doors=[DoorElement(id="d1", wall_id="w0", position_ratio=0.5, width=1.0, height=2.0)],
        windows=[WindowElement(id="n1", wall_id="w2", position_ratio=0.5, width=2.0, height=1.0, sill_height=0.9)],
        rooms=[RoomPolygon(id="r1", name="Living", room_type="living_room", polygon=pts, area_sqm=24.0)],
    )


def _mesh(part) -> trimesh.Trimesh:
    m = trimesh.Trimesh(np.reshape(part["vertices"], (-1, 3)), np.reshape(part["indices"], (-1, 3)), process=False)
    m.merge_vertices()
    return m


def _assert_closed_and_outward(part) -> None:
    """Every edge is used equally often in both directions, i.e. all sub-solids are closed."""
    mesh = _mesh(part)
    edges = Counter(tuple(e) for e in mesh.edges.tolist())
    assert all(edges[(b, a)] == n for (a, b), n in edges.items())
    assert mesh.volume > 0


# --- roofs


@pytest.mark.parametrize("kind", ["gable", "hip"])
def test_rectangular_roof_has_exact_height_area_and_closed_parts(kind):
    roof = build_pitched_roof(box(0, 0, 10, 6), 3.0, kind, 30.0)
    slope = math.tan(math.radians(30))
    assert roof["type"] == kind
    assert roof["peak_y"] == pytest.approx(3.0 + slope * 3.0 + 0.14, abs=0.01)
    assert roof["surface_area_sqm"] == pytest.approx((10 + 2 * OVERHANG) * (6 + 2 * OVERHANG) / math.cos(math.radians(30)), rel=0.01)
    _assert_closed_and_outward(roof)
    # Vertical sheet thickness x plan area
    assert _mesh(roof).volume == pytest.approx(0.14 * 10.8 * 6.8, rel=0.01)
    if kind == "gable":
        _assert_closed_and_outward(roof["gables"])
        # Two triangles, 6 m wide and 3 m * tan(30) high, 0.2 m thick
        assert _mesh(roof["gables"]).volume == pytest.approx(2 * 0.5 * 6 * 3 * slope * 0.2, rel=0.01)
    else:
        assert roof["gables"] is None


def test_l_shaped_roof_covers_the_wings_but_not_the_courtyard():
    rects = [box(*r) for r in covering_rectangles(L_SHAPE)]
    assert len(rects) == 2
    roof = build_pitched_roof(L_SHAPE, 3.0, "gable", 30.0)
    v = np.reshape(roof["vertices"], (-1, 3))
    plan = [Polygon([(v[i][0], v[i][2]) for i in roof["indices"][k:k + 3]]) for k in range(0, len(roof["indices"]), 3)]
    from shapely.ops import unary_union

    covered = unary_union([p.buffer(0) for p in plan if p.area > 1e-6])
    assert covered.buffer(0.01).contains(L_SHAPE)
    assert not covered.intersects(box(7, 7, 10, 9))


def test_unsupported_outline_reports_flat_fallback():
    star = Polygon([(0, 0), (8, 1), (9, 8), (5, 4), (1, 9)])
    assert build_pitched_roof(star, 3.0, "gable", 30.0) is None


def test_storey_slabs_and_roof_mesh_volumes():
    scene = reconstruct_3d_scene(_box_house(floors=2, roof_type="hip"))
    assert [s["floor"] for s in scene["storey_slabs"]] == [1]
    slab = _mesh(scene["storey_slabs"][0])
    assert slab.is_watertight
    assert slab.volume == pytest.approx(6.2 * 4.2 * 0.2, rel=0.01)
    assert scene["roof"]["type"] == "hip"


def test_extruded_ring_faces_point_outwards():
    scene = reconstruct_3d_scene(_box_house())
    full = [w for w in scene["walls"] if w["id"].startswith("ext_walls")]
    assert full and all(_mesh(w).volume > 0 for w in full)


# --- quantities


def test_quantities_match_hand_calculation():
    iar = _box_house()
    q = compute_quantities(iar, reconstruct_3d_scene(iar), {"flooring": 10.0, "bogus": 5})
    items = {i["key"]: i for i in q["items"]}
    net = 5.8 * 3.8
    perimeter = 2 * (5.8 + 3.8)
    openings = 1.0 * 2.0 + 2.0 * 1.0
    assert items["flooring"]["quantity"] == pytest.approx(net, abs=0.02)
    assert items["interior_paint"]["quantity"] == pytest.approx(perimeter * 2.8 - openings, abs=0.05)
    assert items["exterior_finish"]["quantity"] == pytest.approx(2 * (6.2 + 4.2) * 3.0 - openings, abs=0.05)
    assert items["masonry"]["quantity"] == pytest.approx((2 * (6.0 + 4.0) * 3.0 - openings) * 0.2, abs=0.05)
    assert items["skirting"]["quantity"] == pytest.approx(perimeter - 1.0, abs=0.02)
    assert items["doors"]["quantity"] == 1 and items["windows"]["quantity"] == 1
    assert q["total_cost"] == pytest.approx(items["flooring"]["quantity"] * 10, abs=0.01)
    assert q["priced_items"] == 1


def test_no_cost_is_invented_without_rates():
    iar = _box_house()
    q = compute_quantities(iar, reconstruct_3d_scene(iar))
    assert q["total_cost"] is None
    assert all(i["cost"] is None and i["rate"] is None for i in q["items"])


def test_repeated_storeys_are_counted():
    one, two = (_box_house(floors=n) for n in (1, 2))
    q1, q2 = (compute_quantities(i, reconstruct_3d_scene(i)) for i in (one, two))
    assert q2["total_floor_area_sqm"] == pytest.approx(2 * q1["total_floor_area_sqm"])
    assert {i["key"]: i["quantity"] for i in q2["items"]}["doors"] == 2


def test_csv_neutralises_formulas():
    iar = _box_house()
    iar.rooms[0].name = "=HYPERLINK(1)"
    rows = list(csv.reader(io.StringIO(quantities_csv("Plan", compute_quantities(iar, reconstruct_3d_scene(iar)), "USD"))))
    assert any(r and r[0] == "'=HYPERLINK(1)" for r in rows)


# --- straightening


def _drawing() -> np.ndarray:
    img = np.full((900, 1200, 3), 255, np.uint8)
    cv2.rectangle(img, (150, 150), (1050, 750), (0, 0, 0), 16)
    cv2.line(img, (600, 150), (600, 750), (0, 0, 0), 12)
    cv2.line(img, (150, 450), (600, 450), (0, 0, 0), 12)
    return img


def test_skewed_scan_preview_matches_recognition(tmp_path):
    img = _drawing()
    mat = cv2.getRotationMatrix2D((600, 450), 4.0, 1.0)
    skewed = cv2.warpAffine(img, mat, (1200, 900), borderValue=(255, 255, 255))
    out = tmp_path / "preview.png"
    plan = preprocess_image_array(skewed, preview_out=out)
    assert abs(abs(plan.skew_angle_deg) - 4.0) < 0.5
    assert any("rotated" in w for w in plan.warnings)
    preview = cv2.imread(str(out))
    assert preview.shape[:2] == plan.image_bgr.shape[:2] == (plan.height, plan.width)
    # The long outer wall is now level: its dark rows span very few pixels vertically
    dark = cv2.cvtColor(preview, cv2.COLOR_BGR2GRAY) < 100
    ys, xs = np.nonzero(dark)
    top = [ys[xs == x].min() for x in np.linspace(xs.min() + 60, xs.max() - 60, 8).astype(int)]
    assert max(top) - min(top) <= 8


def test_photographed_page_is_rectified_and_scans_are_untouched():
    img = _drawing()
    assert rectify_photographed_page(img) is None
    src = np.array([[0, 0], [1200, 0], [1200, 900], [0, 900]], np.float32)
    dst = np.array([[200, 150], [1300, 230], [1230, 1050], [130, 960]], np.float32)
    photo = cv2.warpPerspective(img, cv2.getPerspectiveTransform(src, dst), (1450, 1200), borderValue=(60, 70, 80))
    flat = rectify_photographed_page(photo)
    assert flat is not None
    dark = cv2.cvtColor(flat, cv2.COLOR_BGR2GRAY) < 100
    ys, xs = np.nonzero(dark)
    top = [ys[xs == x].min() for x in np.linspace(xs.min() + 60, xs.max() - 60, 8).astype(int)]
    assert max(top) - min(top) <= 10
    ratio = (xs.max() - xs.min()) / (ys.max() - ys.min())
    assert ratio == pytest.approx(916 / 616, rel=0.1)


# --- API: exports and history


@pytest.fixture(scope="module")
def project():
    r = client.post("/api/samples/sample_2bhk_apartment.png/load")
    pid = r.json()["id"]
    assert client.post(f"/api/analyze/{pid}").status_code == 200
    yield pid
    storage.delete_project(pid)


def test_plan_exports(project, tmp_path):
    iar = client.get(f"/api/analysis/{project}").json()["iar"]
    dxf = client.get(f"/api/export/{project}?format=dxf")
    assert dxf.status_code == 200
    dxf_file = tmp_path / "plan.dxf"
    dxf_file.write_bytes(dxf.content)
    msp = ezdxf.readfile(dxf_file).modelspace()
    assert {"A-WALL", "A-DOOR", "A-ROOM", "A-TEXT"} <= {e.dxf.layer for e in msp}
    assert len(msp.query("MTEXT")) == len(iar["rooms"])

    pdf = client.get(f"/api/export/{project}?format=pdf")
    assert pdf.status_code == 200 and len(pdf.content) < 1_500_000
    text = "".join(p.get_text() for p in fitz.open(stream=pdf.content, filetype="pdf"))
    for room in iar["rooms"]:
        assert room["name"] in text
    assert "Quantities" in text

    sheet = client.get(f"/api/export/{project}?format=csv")
    assert "Floor finish" in sheet.content.decode("utf-8-sig")


def test_dxf_keeps_real_dimensions_and_openings(tmp_path):
    msp = ezdxf.readfile(export_dxf(_box_house(), tmp_path / "h.dxf")).modelspace()
    xs = [p[0] for e in msp.query('LWPOLYLINE[layer=="A-WALL"]') for p in e.get_points()]
    assert max(xs) - min(xs) == pytest.approx(6.2, abs=0.01)
    glazing = msp.query('LINE[layer=="A-WINDOW"]')
    assert len(glazing) == 3
    assert all(abs(g.dxf.start.x - g.dxf.end.x) == pytest.approx(2.0) for g in glazing)
    assert msp.query('ARC[layer=="A-DOOR"]').first.dxf.radius == pytest.approx(1.0)


def test_quantities_use_saved_rates(project):
    custom = client.get(f"/api/model/{project}").json()["customization"]
    custom.update(cost_rates={"doors": 100.0}, currency="INR")
    assert client.post(f"/api/architecture/{project}/update", json={"customization": custom}).status_code == 200
    q = client.get(f"/api/quantities/{project}").json()
    doors = next(i for i in q["items"] if i["key"] == "doors")
    assert q["currency"] == "INR"
    assert q["total_cost"] == doors["quantity"] * 100.0


def test_versions_are_kept_and_restored(project):
    before = client.get(f"/api/analysis/{project}").json()["iar"]
    edited = {**before, "walls": before["walls"][1:]}
    client.post(f"/api/architecture/{project}/update", json={"iar": edited})
    versions = client.get(f"/api/architecture/{project}/versions").json()["versions"]
    assert versions[0]["walls"] == len(before["walls"])
    # Saving without changes adds nothing
    now = client.get(f"/api/analysis/{project}").json()["iar"]
    client.post(f"/api/architecture/{project}/update", json={"iar": now})
    assert len(client.get(f"/api/architecture/{project}/versions").json()["versions"]) == len(versions)

    r = client.post(f"/api/architecture/{project}/versions/{versions[0]['id']}/restore")
    assert len(r.json()["iar"]["walls"]) == len(before["walls"])
    assert len(client.get(f"/api/architecture/{project}/versions").json()["versions"]) == len(versions) + 1
    assert client.post(f"/api/architecture/{project}/versions/..%2Fiar/restore").status_code == 404
    assert client.post(f"/api/architecture/{project}/versions/nope/restore").status_code == 404
