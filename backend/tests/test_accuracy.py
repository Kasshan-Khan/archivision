"""
Ground-truth accuracy tests.

The sample plans in /samples are drawn at known scales (see samples/generate_samples.py
and the dimension labels printed on each drawing), so the reconstructed geometry can be
checked against real measurements instead of only counting detected elements.
"""
import io
import json
import math
from pathlib import Path

import pytest
import trimesh
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)
SAMPLES_DIR = Path(__file__).resolve().parent.parent.parent / "samples"


def _analyze(name: str):
    path = SAMPLES_DIR / name
    with path.open("rb") as f:
        pid = client.post("/api/upload", files={"file": (path.name, f, "application/octet-stream")}).json()["project_id"]
    assert client.post(f"/api/analyze/{pid}").status_code == 200
    res = client.get(f"/api/analysis/{pid}").json()
    assert res["status"] == "analyzed", res
    return pid, res["iar"]


def _wall_extent(iar):
    xs = [v for w in iar["walls"] for v in (w["start"][0], w["end"][0])]
    ys = [v for w in iar["walls"] for v in (w["start"][1], w["end"][1])]
    return max(xs) - min(xs), max(ys) - min(ys)


def _room(iar, name):
    matches = [r for r in iar["rooms"] if r["name"].lower() == name.lower()]
    assert matches, f"room {name!r} not found in {[r['name'] for r in iar['rooms']]}"
    return matches[0]


@pytest.fixture
def cleanup():
    created = []
    yield created
    for pid in created:
        client.delete(f"/api/projects/{pid}")


def test_png_2bhk_scale_rooms_and_doors_match_drawing(cleanup):
    # Drawn at 100 px = 1 m; labelled "10.0m" x "7.0m" overall, Living Room 4.5 x 3.8 m
    pid, iar = _analyze("sample_2bhk_apartment.png")
    cleanup.append(pid)
    assert iar["scale"]["source"] == "detected" and iar["scale"]["calibrated"]
    w, h = _wall_extent(iar)
    assert w == pytest.approx(10.0, abs=0.1)
    assert h == pytest.approx(7.0, abs=0.1)
    assert len(iar["rooms"]) == 5
    assert _room(iar, "Living Room")["area_sqm"] == pytest.approx(4.5 * 3.8, rel=0.05)
    assert {r["name"] for r in iar["rooms"]} >= {"Living Room", "Kitchen", "Master Bedroom", "Bedroom 2", "Bathroom"}
    assert len(iar["doors"]) == 4
    for d in iar["doors"]:
        assert 0.75 <= d["width"] <= 1.0, d
    assert iar["windows"] == []  # the drawing has no glazing


def test_vector_pdf_scale_from_overall_dimensions(cleanup):
    # 50 pt = 1 m; labelled 12.0 m x 8.0 m; Living Room is 6.0 x 4.4 m
    pid, iar = _analyze("sample_modern_villa.pdf")
    cleanup.append(pid)
    assert iar["scale"]["source"] == "detected"
    w, h = _wall_extent(iar)
    assert w == pytest.approx(12.0, abs=0.1)
    assert h == pytest.approx(8.0, abs=0.1)
    assert _room(iar, "Living Room")["area_sqm"] == pytest.approx(6.0 * 4.4, rel=0.05)


def test_dxf_units_and_door_centres(cleanup):
    # $INSUNITS = metres, 9 x 6 m; door hinges at x=2.0 (r=1.0) on the bottom wall
    pid, iar = _analyze("sample_studio_office.dxf")
    cleanup.append(pid)
    w, h = _wall_extent(iar)
    assert (w, h) == (pytest.approx(9.0, abs=0.01), pytest.approx(6.0, abs=0.01))
    walls = {x["id"]: x for x in iar["walls"]}
    centres = []
    for d in iar["doors"]:
        wall = walls[d["wall_id"]]
        cx = wall["start"][0] + (wall["end"][0] - wall["start"][0]) * d["position_ratio"]
        cy = wall["start"][1] + (wall["end"][1] - wall["start"][1]) * d["position_ratio"]
        centres.append((round(cx - 0.6, 2), round(cy - 0.6, 2)))  # 0.6 m render padding
    # Bottom-wall door spans 2.0 -> 3.0 m, so its centre is 2.5 m (not the hinge at 2.0)
    assert any(abs(cx - 2.5) < 0.05 and abs(cy - 6.0) < 0.05 for cx, cy in centres), centres
    assert len(iar["windows"]) == 2


def test_open_plan_gap_is_not_turned_into_a_window(cleanup):
    # The L-shaped plan has a 2.7 m open boundary between living and kitchen with
    # no glazing drawn: it must not become a window or a solid wall.
    pid, iar = _analyze("sample_l_shaped_house.png")
    cleanup.append(pid)
    ppm = iar["scale"]["pixels_per_meter"]
    open_mid = (520 / ppm, 520 / ppm)  # drawing pixel (520, 520)
    for win in iar["windows"]:
        wall = next(w for w in iar["walls"] if w["id"] == win["wall_id"])
        mx = wall["start"][0] + (wall["end"][0] - wall["start"][0]) * win["position_ratio"]
        my = wall["start"][1] + (wall["end"][1] - wall["start"][1]) * win["position_ratio"]
        assert math.hypot(mx - open_mid[0], my - open_mid[1]) > 1.0, win
    assert len(iar["windows"]) == 3  # two on the top wall, one on the bottom wall
    assert iar["scale"]["source"] == "estimated"  # no dimension labels on this drawing
    assert any("Scale is estimated" in w for w in iar["warnings"])


def test_axis_aligned_walls_stay_axis_aligned(cleanup):
    pid, iar = _analyze("sample_irregular_angled_home.png")
    cleanup.append(pid)
    diagonal = 0
    for w in iar["walls"]:
        dx, dy = abs(w["end"][0] - w["start"][0]), abs(w["end"][1] - w["start"][1])
        if min(dx, dy) > 0.02:
            diagonal += 1
            assert abs(dx - dy) < 0.1, w  # the only non-axis wall is the 45-degree chamfer
    assert diagonal == 1


def test_export_formats_are_complete_and_named(cleanup):
    pid, _ = _analyze("sample_2bhk_apartment.png")
    cleanup.append(pid)
    client.post(f"/api/generate-3d/{pid}")
    glb = client.get(f"/api/export/{pid}?format=glb")
    scene = trimesh.load(io.BytesIO(glb.content), file_type="glb")
    for group in ("archivision_model", "structure", "openings", "rooms", "furniture"):
        assert group in scene.graph.nodes
    materials = {g.visual.material.name for g in scene.geometry.values() if getattr(g.visual, "material", None) is not None}
    assert {"wall_exterior_plaster", "wall_interior_plaster", "door_standard", "ceiling", "roof"} <= materials, materials
    gltf = json.loads(client.get(f"/api/export/{pid}?format=gltf").content)
    assert all(b["uri"].startswith("data:") for b in gltf["buffers"]), "GLTF must be self-contained"


def test_editing_architecture_invalidates_generated_model(cleanup):
    pid, iar = _analyze("sample_2bhk_apartment.png")
    cleanup.append(pid)
    client.post(f"/api/generate-3d/{pid}")
    assert client.get(f"/api/model/{pid}").json()["scene"] is not None
    iar["walls"][0]["end"] = [iar["walls"][0]["end"][0] + 0.5, iar["walls"][0]["end"][1]]
    r = client.post(f"/api/architecture/{pid}/update", json={"iar": iar})
    assert r.status_code == 200
    model = client.get(f"/api/model/{pid}").json()
    assert model["scene"] is None
    assert model["status"] == "analyzed"


def test_config_applies_to_detected_openings_and_is_validated(cleanup):
    pid, iar = _analyze("sample_irregular_angled_home.png")
    cleanup.append(pid)
    cfg = dict(iar["config"], door_height=2.2, window_height=1.4, window_sill_height=0.8)
    r = client.post(f"/api/architecture/{pid}/update", json={"config": cfg})
    assert r.status_code == 200
    out = r.json()["iar"]
    assert all(d["height"] == 2.2 for d in out["doors"])
    assert all(w["height"] == 1.4 and w["sill_height"] == 0.8 for w in out["windows"])
    bad = dict(cfg, ceiling_height=3.5, wall_height=3.0)
    assert client.post(f"/api/architecture/{pid}/update", json={"config": bad}).status_code == 422


def test_calibration_rescales_plan_metrics(cleanup):
    pid, iar = _analyze("sample_2bhk_apartment.png")
    cleanup.append(pid)
    before = _wall_extent(iar)[0]
    door_w = iar["doors"][0]["width"]
    ppm = iar["scale"]["pixels_per_meter"]
    # Claim the 10 m wall is 20 m long: everything in plan should double
    r = client.post(
        f"/api/architecture/{pid}/update",
        json={"scale_calibration": {"point1_px": [100, 100], "point2_px": [100 + 10 * ppm, 100], "distance_meters": 20.0}},
    )
    out = r.json()["iar"]
    assert _wall_extent(out)[0] == pytest.approx(before * 2, rel=0.01)
    assert out["doors"][0]["width"] == pytest.approx(door_w * 2, rel=0.02)
    assert out["scale"]["source"] == "user"
    bad = client.post(
        f"/api/architecture/{pid}/update",
        json={"scale_calibration": {"point1_px": [1, 1], "point2_px": [2, 2], "distance_meters": 3}},
    )
    assert bad.status_code == 400


def test_path_traversal_is_rejected(cleanup):
    r = client.post(
        "/api/upload",
        files={"file": ("../../evil.png", b"\x89PNG\r\n\x1a\nnot really", "image/png")},
    )
    assert r.status_code == 400  # undecodable image; and the name is sanitised before writing
    assert not any(p["name"] == "evil" for p in client.get("/api/projects").json()["projects"])  # no orphan project
    assert not (Path(__file__).resolve().parent.parent / "data" / "evil.png").exists()
    assert client.get("/api/projects/..%2F..%2Fapp").status_code == 404
    assert client.post("/api/samples/..%2Fbackend%2Frequirements.txt/load").status_code == 404
    assert client.get("/api/assets/furniture/..%2F..%2Fsecret.glb").status_code == 404


def test_rebuild_rooms_follows_wall_edits_and_keeps_names(cleanup):
    pid, iar = _analyze("sample_2bhk_apartment.png")
    cleanup.append(pid)
    living = _room(iar, "Living Room")
    # Unchanged walls: same rooms, names carried over
    same = client.post(f"/api/architecture/{pid}/recompute-rooms", json={"iar": iar}).json()["iar"]
    assert len(same["rooms"]) == len(iar["rooms"])
    assert _room(same, "Living Room")["area_sqm"] == pytest.approx(living["area_sqm"], rel=0.02)
    # Remove an interior wall: the rooms it separated merge, total floor area is conserved
    interior = [w for w in iar["walls"] if not w["is_exterior"]]
    assert interior
    edited = dict(iar, walls=[w for w in iar["walls"] if w["id"] != interior[0]["id"]])
    merged = client.post(f"/api/architecture/{pid}/recompute-rooms", json={"iar": edited}).json()["iar"]
    assert 1 <= len(merged["rooms"]) < len(iar["rooms"])
    total = sum(r["area_sqm"] for r in iar["rooms"])
    assert sum(r["area_sqm"] for r in merged["rooms"]) == pytest.approx(total, rel=0.03)


def test_remove_source_resets_project(cleanup):
    pid, _ = _analyze("sample_2bhk_apartment.png")
    cleanup.append(pid)
    res = client.delete(f"/api/projects/{pid}/source")
    assert res.status_code == 200
    detail = client.get(f"/api/projects/{pid}").json()
    assert detail["source_filename"] is None
    assert detail["iar"] is None
    assert detail["preview_url"] is None
    assert client.post(f"/api/analyze/{pid}").status_code == 400
