from pathlib import Path
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)
SAMPLES_DIR = Path(__file__).resolve().parent.parent.parent / "samples"


def _run_full_plan_verification(
    file_path: Path,
    mime: str,
    min_walls: int,
    min_rooms: int,
    min_doors: int = 0,
    min_windows: int = 0,
    min_furniture: int = 1,
):
    with file_path.open("rb") as f:
        up = client.post("/api/upload", files={"file": (file_path.name, f, mime)})
    assert up.status_code == 200, up.text
    pid = up.json()["project_id"]

    try:
        an = client.post(f"/api/analyze/{pid}")
        assert an.status_code == 200
        res = client.get(f"/api/analysis/{pid}").json()
        assert res["status"] == "analyzed", res
        iar = res["iar"]
        assert len(iar["walls"]) >= min_walls, f"{file_path.name}: got {len(iar['walls'])} walls"
        assert len(iar["rooms"]) >= min_rooms, f"{file_path.name}: got {len(iar['rooms'])} rooms"
        assert len(iar["doors"]) >= min_doors, f"{file_path.name}: got {len(iar['doors'])} doors"
        assert len(iar["windows"]) >= min_windows, f"{file_path.name}: got {len(iar['windows'])} windows"

        gen = client.post(f"/api/generate-3d/{pid}")
        assert gen.status_code == 200
        model = client.get(f"/api/model/{pid}").json()
        assert model["status"] == "ready"
        assert len(model["scene"]["walls"]) >= 1
        assert "vertices" in model["scene"]["walls"][0]
        assert len(model["scene"]["floors"]) >= min_rooms
        assert len(model["customization"]["furniture"]) >= min_furniture, (
            f"{file_path.name}: got {len(model['customization']['furniture'])} furniture"
        )

        # Diagnostics & Geometric Validation
        diag = client.get(f"/api/diagnostics/{pid}")
        assert diag.status_code == 200
        val = diag.json()["validation"]
        assert val["valid"] is True, f"{file_path.name}: validation failed: {val['issues']}"
        m = val["metrics"]
        assert m["invalid_rooms"] == 0
        assert m["invalid_openings"] == 0
        assert m["furniture_outside_room"] == 0
        assert m["furniture_collisions"] == 0

        # GLB & OBJ Export
        glb = client.get(f"/api/export/{pid}?format=glb")
        assert glb.status_code == 200
        assert glb.content[:4] == b"glTF"

        obj = client.get(f"/api/export/{pid}?format=obj")
        assert obj.status_code == 200
        assert b"v " in obj.content
    finally:
        client.delete(f"/api/projects/{pid}")


def test_health():
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_dwg_rejected_with_clear_message():
    r = client.post(
        "/api/upload",
        files={"file": ("house.dwg", b"AC1027dummy", "application/acad")},
    )
    assert r.status_code == 422
    assert "ODAFileConverter" in r.json()["detail"] or "DXF" in r.json()["detail"]


def test_plan_1_dxf_studio():
    _run_full_plan_verification(
        SAMPLES_DIR / "sample_studio_office.dxf",
        "application/dxf",
        min_walls=5,
        min_rooms=2,
        min_doors=2,
        min_windows=1,
        min_furniture=2,
    )


def test_plan_2_pdf_vector_villa():
    _run_full_plan_verification(
        SAMPLES_DIR / "sample_modern_villa.pdf",
        "application/pdf",
        min_walls=6,
        min_rooms=4,
        min_furniture=4,
    )


def test_plan_3_png_2bhk_rectangular():
    _run_full_plan_verification(
        SAMPLES_DIR / "sample_2bhk_apartment.png",
        "image/png",
        min_walls=5,
        min_rooms=4,
        min_doors=2,
        min_furniture=4,
    )


def test_plan_4_l_shaped_house():
    _run_full_plan_verification(
        SAMPLES_DIR / "sample_l_shaped_house.png",
        "image/png",
        min_walls=6,
        min_rooms=3,
        min_doors=2,
        min_windows=2,
        min_furniture=4,
    )


def test_plan_5_irregular_angled_home():
    _run_full_plan_verification(
        SAMPLES_DIR / "sample_irregular_angled_home.png",
        "image/png",
        min_walls=6,
        min_rooms=3,
        min_doors=2,
        min_windows=1,
        min_furniture=4,
    )


def test_scale_calibration_and_furniture_glb_endpoint():
    png_path = SAMPLES_DIR / "sample_2bhk_apartment.png"
    with png_path.open("rb") as f:
        pid = client.post("/api/upload", files={"file": (png_path.name, f, "image/png")}).json()["project_id"]
    try:
        client.post(f"/api/analyze/{pid}")
        cal = client.post(
            f"/api/architecture/{pid}/update",
            json={
                "scale_calibration": {
                    "point1_px": [100, 100],
                    "point2_px": [1100, 100],
                    "distance_meters": 10.0,
                }
            },
        )
        assert cal.status_code == 200
        assert cal.json()["iar"]["scale"]["calibrated"] is True
        assert cal.json()["iar"]["scale"]["source"] == "user"

        glb = client.get("/api/assets/furniture/double_bed.glb")
        assert glb.status_code == 200
        assert glb.content[:4] == b"glTF"
    finally:
        client.delete(f"/api/projects/{pid}")
