import json
import math
import shutil
from pathlib import Path
from typing import List, Optional
from fastapi import APIRouter, BackgroundTasks, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse

from app.geometry.design_checks import run_checks
from app.geometry.drawing_sheets import PAPERS, export_sheets
from app.geometry.exporter import export_model_file
from app.geometry.furniture import generate_room_furniture
from app.geometry.furniture_assets import FURNITURE_DIMENSIONS, ensure_furniture_glb
from app.geometry.ifc_export import export_ifc
from app.geometry.plan_exports import export_dxf, export_pdf_report
from app.geometry.quantities import compute_quantities, quantities_csv
from app.geometry.reconstructor import reconstruct_3d_scene
from app.geometry.storeys import align_floor, calibrate_floor, without_floor
from app.processors.dwg_processor import find_dwg_converter
from app.recognition.room_segmenter import rebuild_rooms_from_walls
from app.recognition.validator import validate_architecture
from app.schemas.iar import IARModel
from app.schemas.project import (
    ArchitectureUpdateRequest,
    FloorSource,
    ProjectCreate,
    ProjectRename,
)
from app.services import pipeline, storage

FloorIndex = Query(default=0, ge=0, lt=storage.MAX_FLOORS)

router = APIRouter(prefix="/api", tags=["archivision"])

ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".pdf", ".dxf", ".dwg"}
RASTER_EXTENSIONS = {".jpg", ".jpeg", ".png"}
BUSY_STATUSES = ("analyzing", "generating_3d")
MAX_FILE_SIZE_BYTES = 50 * 1024 * 1024  # 50 MB
# Samples of several floors: ground-floor file -> files of the floors above
SAMPLE_UPPER_FLOORS = {"sample_two_storey_ground.png": ["sample_two_storey_upper.png"]}
SAMPLES_DIR = Path(__file__).resolve().parent.parent.parent.parent / "samples"


def _require_project(project_id: str):
    meta = storage.get_project_meta(project_id)
    if not meta:
        raise HTTPException(status_code=404, detail="Project not found")
    return meta


def _safe_filename(name: str) -> str:
    """Strip any directory components and characters that are unsafe on disk."""
    base = Path(name.replace("\\", "/")).name
    cleaned = "".join(c if (c.isalnum() or c in "._- ()") else "_" for c in base).strip(" .")
    return cleaned or "floor_plan"


def _require_idle(project_id: str):
    meta = _require_project(project_id)
    if meta.status in BUSY_STATUSES:
        raise HTTPException(status_code=409, detail="This project is still processing; wait for it to finish.")
    return meta


def _render_pdf_page(path: Path, page_index: int, out: Path) -> None:
    """Quick preview so the right page can be checked before analysis."""
    import fitz

    with fitz.open(str(path)) as doc:
        doc[page_index].get_pixmap(dpi=100, alpha=False).save(str(out))


def _pdf_page_count(content: bytes) -> int:
    import fitz

    try:
        with fitz.open(stream=content, filetype="pdf") as doc:
            if doc.needs_pass:
                raise HTTPException(status_code=400, detail="This PDF is password protected. Upload an unlocked copy.")
            pages = len(doc)
    except HTTPException:
        raise
    except Exception:
        pages = 0
    if pages == 0:
        raise HTTPException(status_code=400, detail="The PDF could not be opened. It may be corrupt.")
    return pages


def _forget_floor(project_id: str, floor: int, keep_source: bool = False) -> None:
    """
    Discard everything read from a floor's drawing. The ground floor defines scale and position
    of the whole building, so its analysis takes the other floors' analysis with it; their files stay.
    """
    had_drawing = storage.source_file(project_id, floor) is not None
    storage.clear_floor_files(project_id, floor, keep_source)
    custom = storage.get_customization(project_id)
    if floor == 0:
        for stale in ("iar.json", "model_3d.json"):
            (storage.project_dir(project_id) / stale).unlink(missing_ok=True)
        storage.clear_history(project_id)
        custom.furniture = []
        custom.furniture_origin = None
        storage.save_customization(project_id, custom)
        return
    iar = storage.get_iar(project_id)
    if iar is None or not had_drawing:
        return
    storage.drop_floor_from_history(project_id, floor)
    if iar.floor_plan(floor) is None:
        return
    iar = without_floor(iar, floor)
    storage.save_iar(project_id, iar)
    rooms = {room.id for room in iar.rooms}
    custom.furniture = [i for i in custom.furniture if i.room_id in rooms]
    storage.save_customization(project_id, custom)


def _refresh_meta(project_id: str, message: str):
    """Bring the project card in line with its drawings after one was added, replaced or removed."""
    meta = _require_project(project_id)
    iar = storage.get_iar(project_id)
    ground = storage.get_floor_source(project_id, 0)
    meta.source_filename = ground.filename if ground else None
    meta.source_type = ground.source_type if ground else None
    meta.preview_url = meta.thumbnail_url = ground.preview_url if ground else None
    meta.room_count = len(iar.rooms) if iar else 0
    meta.wall_count = len(iar.walls) if iar else 0
    if iar:
        meta.status = "ready" if storage.get_model_3d(project_id) else "analyzed"
    else:
        meta.status = "uploaded" if ground else "created"
    meta.progress = 100 if ground else 0
    meta.status_message = message
    meta.error_message = None
    return storage.save_project_meta(meta)


def _source_type(ext: str) -> str:
    return "image" if ext in RASTER_EXTENSIONS else ext.lstrip(".")


@router.get("/health")
def health():
    return {"status": "ok", "service": "archivision-backend"}


@router.get("/projects")
def list_projects():
    return {"projects": storage.list_projects()}


@router.post("/projects")
def create_project(payload: ProjectCreate):
    proj = storage.create_project(payload.name, payload.description)
    return proj


@router.get("/projects/{project_id}")
def get_project(project_id: str):
    proj = storage.get_project_detail(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    return proj


@router.patch("/projects/{project_id}")
def rename_project(project_id: str, payload: ProjectRename):
    meta = storage.get_project_meta(project_id)
    if not meta:
        raise HTTPException(status_code=404, detail="Project not found")
    meta.name = payload.name.strip()
    storage.save_project_meta(meta)
    return meta


@router.delete("/projects/{project_id}")
def delete_project(project_id: str):
    ok = storage.delete_project(project_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Project not found")
    return {"deleted": True, "id": project_id}


@router.get("/projects/{project_id}/preview")
def get_preview_image(project_id: str, floor: int = FloorIndex):
    _require_project(project_id)
    folder = storage.floor_dir(project_id, floor)
    preview = folder / "preview.png"
    if not preview.exists():
        # If source is an image, serve it directly
        src = storage.source_file(project_id, floor)
        if src and src.suffix.lower() in RASTER_EXTENSIONS:
            return FileResponse(src)
        raise HTTPException(status_code=404, detail="Preview image not available yet")
    return FileResponse(preview, media_type="image/png")


@router.post("/upload")
async def upload_floor_plan(
    file: UploadFile = File(...),
    project_id: Optional[str] = Form(default=None),
    floor: int = Form(default=0, ge=0, lt=storage.MAX_FLOORS),
):
    if not file.filename:
        raise HTTPException(status_code=400, detail="Missing filename")

    filename = _safe_filename(file.filename)
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type '{ext or filename}'. Allowed: JPG, JPEG, PNG, PDF, DXF (DWG only with a server-side converter).",
        )

    if ext == ".dwg" and find_dwg_converter() is None:
        raise HTTPException(
            status_code=422,
            detail=(
                "DWG binary files require an external converter (ODAFileConverter or LibreDWG dwg2dxf), "
                "which is not installed on this server. Please export your CAD drawing as DXF, PDF, or PNG/JPG."
            ),
        )

    content = await file.read()
    if len(content) == 0:
        raise HTTPException(status_code=400, detail="Uploaded file is empty")
    if len(content) > MAX_FILE_SIZE_BYTES:
        raise HTTPException(status_code=400, detail="File exceeds 50 MB size limit")

    # Validate the image before touching any project state, so a bad file neither
    # creates an orphan project nor wipes the analysis of the project it would replace.
    decoded = None
    if ext in RASTER_EXTENSIONS:
        try:
            import cv2
            import numpy as np

            decoded = cv2.imdecode(np.frombuffer(content, np.uint8), cv2.IMREAD_COLOR)
        except Exception:
            decoded = None
        if decoded is None:
            raise HTTPException(status_code=400, detail="The image could not be decoded. It may be corrupt or not a real JPG/PNG.")

    page_count = _pdf_page_count(content) if ext == ".pdf" else 1

    if project_id:
        _require_idle(project_id)
    if floor > 0 and (not project_id or storage.source_file(project_id, 0) is None):
        raise HTTPException(status_code=400, detail="Upload the ground-floor plan first.")
    if not project_id:
        proj = storage.create_project(Path(filename).stem)
        project_id = proj.id

    _forget_floor(project_id, floor)
    folder = storage.floor_dir(project_id, floor)
    dest = folder / "source" / filename
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(content)

    # DXF previews are rendered during analysis
    if decoded is not None:
        import cv2

        cv2.imwrite(str(folder / "preview.png"), decoded)
    elif ext == ".pdf":
        _render_pdf_page(dest, 0, folder / "preview.png")

    src_type = _source_type(ext)
    storage.save_floor_source(project_id, FloorSource(
        floor=floor, filename=filename, source_type=src_type, page_count=page_count,  # type: ignore[arg-type]
    ))
    size = f"{max(1, len(content) // 1024)} KB"
    where = f" for floor {floor + 1}" if floor else ""
    _refresh_meta(project_id, f"Uploaded {filename} ({size}){where}. Ready for analysis.")

    return {
        "project_id": project_id,
        "floor": floor,
        "filename": filename,
        "size_bytes": len(content),
        "source_type": src_type,
        "page_count": page_count,
        "preview_url": storage.preview_url(project_id, floor),
    }


@router.delete("/projects/{project_id}/source")
def remove_source_file(project_id: str, floor: int = FloorIndex):
    """Remove a floor's drawing and everything derived from it."""
    _require_idle(project_id)
    _forget_floor(project_id, floor)
    return _refresh_meta(
        project_id,
        "Floor plan removed. Upload a floor plan to begin." if floor == 0
        else f"The plan of floor {floor + 1} was removed. That floor repeats the ground floor.",
    )


@router.post("/projects/{project_id}/floors/{floor}/page/{page}")
def choose_pdf_page(project_id: str, floor: int, page: int):
    """Use another page (counted from 1) of a floor's PDF. Discards what was read from the old page."""
    _require_idle(project_id)
    source = storage.get_floor_source(project_id, floor) if 0 <= floor < storage.MAX_FLOORS else None
    if source is None or source.source_type != "pdf":
        raise HTTPException(status_code=404, detail="That floor has no PDF drawing.")
    if not 1 <= page <= source.page_count:
        raise HTTPException(status_code=400, detail=f"The PDF has {source.page_count} page(s).")
    if page - 1 != source.page_index:
        _forget_floor(project_id, floor, keep_source=True)
        source.page_index, source.error = page - 1, None
        path = storage.source_file(project_id, floor)
        assert path is not None
        _render_pdf_page(path, page - 1, storage.floor_dir(project_id, floor) / "preview.png")
        storage.save_floor_source(project_id, source)
        _refresh_meta(project_id, f"Floor {floor + 1} uses page {page} of {source.filename}. Ready for analysis.")
    return storage.get_project_detail(project_id)


@router.post("/projects/{project_id}/floors/from-pdf")
def floors_from_pdf(project_id: str):
    """Give the floors above the ground floor the following pages of the ground floor's PDF."""
    _require_idle(project_id)
    ground = storage.get_floor_source(project_id, 0)
    if ground is None or ground.source_type != "pdf" or ground.page_index + 1 >= ground.page_count:
        raise HTTPException(status_code=400, detail="The ground-floor PDF has no further pages.")
    path = storage.source_file(project_id, 0)
    assert path is not None
    added: List[int] = []
    for floor in range(1, min(storage.MAX_FLOORS, ground.page_count - ground.page_index)):
        if storage.source_file(project_id, floor):
            continue  # never replace a drawing that was uploaded for this floor
        folder = storage.floor_dir(project_id, floor)
        (folder / "source").mkdir(parents=True, exist_ok=True)
        copy = folder / "source" / path.name
        shutil.copy2(path, copy)
        page_index = ground.page_index + floor
        _render_pdf_page(copy, page_index, folder / "preview.png")
        storage.save_floor_source(project_id, FloorSource(
            floor=floor, filename=ground.filename, source_type="pdf", page_index=page_index, page_count=ground.page_count,
        ))
        added.append(floor)
    _refresh_meta(project_id, f"{len(added)} more floor(s) taken from {ground.filename}. Ready for analysis.")
    return storage.get_project_detail(project_id)


@router.post("/architecture/{project_id}/align-floor")
def align_floor_plan(project_id: str, payload: ArchitectureUpdateRequest, floor: int = Query(ge=1, lt=storage.MAX_FLOORS)):
    """Line a floor up with the one below it. Returned for review, like recompute-rooms."""
    _require_project(project_id)
    iar = payload.iar if payload.iar is not None else storage.get_iar(project_id)
    if iar is None or not any(w.floor == floor for w in iar.walls):
        raise HTTPException(status_code=400, detail="That floor has no walls to line up.")
    quality = align_floor(iar, floor)
    return {"iar": iar, "matched": round(quality, 3)}


@router.post("/architecture/{project_id}/recompute-rooms")
def recompute_rooms(project_id: str, payload: ArchitectureUpdateRequest):
    """
    Rebuild room polygons from the (edited) wall graph. Names, types and user edits
    are carried over from the previous room that overlaps each new polygon most.
    The result is returned for review; it is saved when the client saves the IAR.
    """
    _require_project(project_id)
    iar = payload.iar if payload.iar is not None else storage.get_iar(project_id)
    if iar is None:
        raise HTTPException(status_code=400, detail="Run floor plan analysis first.")
    return {"iar": rebuild_rooms_from_walls(iar)}


@router.get("/architecture/{project_id}/versions")
def list_plan_versions(project_id: str):
    _require_project(project_id)
    return {"versions": storage.list_versions(project_id)}


@router.post("/architecture/{project_id}/versions/{version_id}/restore")
def restore_plan_version(project_id: str, version_id: str):
    """Bring back an earlier plan. The current plan is kept as a version first."""
    meta = _require_project(project_id)
    if meta.status in BUSY_STATUSES:
        raise HTTPException(status_code=409, detail="This project is still processing.")
    iar = storage.get_version(project_id, version_id)
    if iar is None:
        raise HTTPException(status_code=404, detail="That version no longer exists.")
    storage.snapshot_iar(project_id, "Before restoring a version", iar)
    storage.save_iar(project_id, iar)
    if meta.status == "ready":
        storage.update_project_status(
            project_id, "analyzed", 100, "Earlier version restored. Regenerate the 3D model to apply it."
        )
    return {"iar": iar}


def _scene_for(project_id: str, iar: IARModel) -> dict:
    """The generated model, or a fresh one when none exists or it predates storey slabs/roof areas."""
    scene = storage.get_model_3d(project_id)
    if not scene or "storey_slabs" not in scene:
        scene = reconstruct_3d_scene(iar)
    return scene


@router.get("/quantities/{project_id}")
def get_quantities(project_id: str):
    _require_project(project_id)
    iar = storage.get_iar(project_id)
    if iar is None:
        raise HTTPException(status_code=400, detail="Run floor plan analysis first.")
    custom = storage.get_customization(project_id)
    return {**compute_quantities(iar, _scene_for(project_id, iar), custom.cost_rates), "currency": custom.currency}


@router.post("/analyze/{project_id}")
def analyze_project(
    project_id: str,
    background_tasks: BackgroundTasks,
    floor: Optional[int] = Query(default=None, ge=0, lt=storage.MAX_FLOORS),
):
    """Read one floor's drawing, or every drawing not read yet (all of them when none is left)."""
    meta = _require_project(project_id)
    if meta.status in BUSY_STATUSES:
        raise HTTPException(status_code=409, detail="This project is already being processed.")
    iar = storage.get_iar(project_id)
    sources = {s.floor: s for s in storage.list_floor_sources(project_id, iar)}
    if 0 not in sources:
        raise HTTPException(status_code=400, detail="No floor plan uploaded for this project")
    if floor is None:
        floors = [f for f, s in sources.items() if not s.analyzed] or list(sources)
    elif floor not in sources:
        raise HTTPException(status_code=400, detail=f"Floor {floor + 1} has no drawing of its own.")
    else:
        floors = [floor] if iar is not None else sorted({0, floor})

    storage.update_project_status(
        project_id, "analyzing", 5, "Queued for architectural analysis..."
    )
    background_tasks.add_task(pipeline.run_analysis_pipeline, project_id, floors)
    return {"project_id": project_id, "status": "analyzing", "floors": floors}


@router.get("/analysis/{project_id}")
def get_analysis(project_id: str):
    meta = storage.get_project_meta(project_id)
    if not meta:
        raise HTTPException(status_code=404, detail="Project not found")
    iar = storage.get_iar(project_id)
    return {
        "project_id": project_id,
        "status": meta.status,
        "progress": meta.progress,
        "status_message": meta.status_message,
        "error_message": meta.error_message,
        "preview_url": meta.preview_url,
        "iar": iar,
    }


@router.post("/architecture/{project_id}/update")
def update_architecture(project_id: str, payload: ArchitectureUpdateRequest):
    meta = _require_project(project_id)
    if meta.status in BUSY_STATUSES:
        raise HTTPException(status_code=409, detail="This project is still processing; wait for it to finish before editing.")

    architecture_changed = (
        payload.iar is not None or payload.config is not None or payload.scale_calibration is not None
    )
    iar = payload.iar if payload.iar is not None else storage.get_iar(project_id)
    if architecture_changed and iar is None:
        raise HTTPException(status_code=400, detail="Run floor plan analysis before editing the architecture.")

    if iar is not None and payload.config is not None:
        cfg = payload.config
        iar.config = cfg
        iar.units = cfg.units
        iar.wall_height = cfg.wall_height
        # Vertical dimensions cannot be read from a 2D plan, so the configured values
        # apply to every element the user has not set individually.
        for w in iar.walls:
            if w.source != "user":
                w.height = cfg.storey_wall_height(w.floor)
        for d in iar.doors:
            if d.source != "user":
                d.height = min(cfg.door_height, cfg.wall_height - 0.05)
        for win in iar.windows:
            if win.source != "user":
                win.height = cfg.window_height
                win.sill_height = cfg.window_sill_height

    # Handle 2-point scale calibration
    if iar is not None and payload.scale_calibration is not None:
        cal = payload.scale_calibration
        p1 = cal.get("point1_px")
        p2 = cal.get("point2_px")
        dist_m = float(cal.get("distance_meters", 0))
        if p1 and p2 and dist_m > 0.05:
            px_dist = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
            if px_dist > 5.0:
                new_ppm = px_dist / dist_m
                floor = int(cal.get("floor") or 0)
                calibrate_floor(iar, floor, new_ppm)
                plan = iar.floor_plan(floor)
                scale = plan.scale if plan else iar.scale
                scale.calibrated = True
                scale.source = "user"
                scale.reference_points_px = [tuple(p1), tuple(p2)]  # type: ignore[list-item]
                scale.reference_distance = dist_m
                prefix = f"Floor {floor + 1}: " if plan else ""
                iar.warnings = [
                    w for w in iar.warnings
                    if not (w.startswith((prefix + "Scale is estimated", prefix + "No usable dimensions on this drawing")))
                ]
                # Furniture was placed for the old scale; it is re-placed on the next 3D generation
                custom = storage.get_customization(project_id)
                custom.furniture = []
                custom.furniture_origin = None
                storage.save_customization(project_id, custom)
            else:
                raise HTTPException(status_code=400, detail="Calibration points are too close together.")
        else:
            raise HTTPException(status_code=400, detail="Calibration needs two points and a distance greater than 5 cm.")

    if iar is not None and architecture_changed:
        label = (
            "Before scale calibration" if payload.scale_calibration is not None
            else "Before configuration change" if payload.config is not None
            else "Before plan edit"
        )
        storage.snapshot_iar(project_id, label, iar)
        storage.save_iar(project_id, iar)
        if meta.status == "ready":
            storage.update_project_status(
                project_id, "analyzed", 100, "Architecture edited. Regenerate the 3D model to apply the changes."
            )

    if payload.customization is not None:
        storage.save_customization(project_id, payload.customization)

    return {
        "project_id": project_id,
        "iar": iar,
        "customization": storage.get_customization(project_id),
    }


@router.post("/architecture/{project_id}/auto-furniture")
def auto_populate_furniture(project_id: str):
    _require_project(project_id)
    iar = storage.get_iar(project_id)
    if not iar:
        raise HTTPException(status_code=404, detail="IAR not found")
    scene_data = storage.get_model_3d(project_id) or reconstruct_3d_scene(iar)
    cx, cz = scene_data["center_offset"]
    custom = storage.get_customization(project_id)
    custom.furniture = generate_room_furniture(iar, cx, cz)
    custom.furniture_origin = [cx, cz]
    storage.save_customization(project_id, custom)
    return {"furniture": custom.furniture, "furniture_origin": custom.furniture_origin}


@router.post("/generate-3d/{project_id}")
def generate_3d(project_id: str, background_tasks: BackgroundTasks):
    meta = _require_project(project_id)
    if meta.status in BUSY_STATUSES:
        raise HTTPException(status_code=409, detail="This project is already being processed.")
    if not storage.get_iar(project_id):
        raise HTTPException(status_code=400, detail="Run floor plan analysis before generating 3D")

    storage.update_project_status(
        project_id, "generating_3d", 10, "Queued for 3D geometry reconstruction..."
    )
    background_tasks.add_task(pipeline.run_3d_generation_pipeline, project_id)
    return {"project_id": project_id, "status": "generating_3d"}


@router.get("/model/{project_id}")
def get_model(project_id: str):
    meta = storage.get_project_meta(project_id)
    if not meta:
        raise HTTPException(status_code=404, detail="Project not found")
    scene = storage.get_model_3d(project_id)
    iar = storage.get_iar(project_id)
    custom = storage.get_customization(project_id)
    return {
        "project_id": project_id,
        "status": meta.status,
        "scene": scene,
        "iar": iar,
        "customization": custom,
    }


@router.get("/export/{project_id}")
def export_model(
    project_id: str,
    format: str = Query(default="glb", pattern="^(glb|gltf|obj|ifc|preview|dxf|pdf|sheets|csv)$"),
    paper: str = Query(default="A3", pattern=f"^({'|'.join(PAPERS)})$"),
):
    meta = storage.get_project_meta(project_id)
    if not meta:
        raise HTTPException(status_code=404, detail="Project not found")

    pdir = storage.project_dir(project_id)
    download_stem = _safe_filename(meta.name).replace(" ", "_") or "archivision_model"
    if format == "preview":
        preview = pdir / "preview.png"
        if not preview.exists():
            raise HTTPException(status_code=404, detail="2D preview not found")
        return FileResponse(
            preview,
            media_type="image/png",
            filename=f"{download_stem}_plan.png",
        )

    if format in ("dxf", "pdf", "sheets", "ifc", "csv"):
        iar = storage.get_iar(project_id)
        if not iar or not iar.walls:
            raise HTTPException(status_code=400, detail="There is no analysed plan to export yet.")
        out_file = pdir / ("export_sheets.pdf" if format == "sheets" else f"export.{format}")
        if format == "dxf":
            export_dxf(iar, out_file)
        elif format == "ifc":
            export_ifc(meta.name, iar, _scene_for(project_id, iar), storage.get_customization(project_id), out_file, project_id)
        else:
            custom = storage.get_customization(project_id)
            q = compute_quantities(iar, _scene_for(project_id, iar), custom.cost_rates)
            if format == "csv":
                out_file.write_text(quantities_csv(meta.name, q, custom.currency), encoding="utf-8", newline="")
            elif format == "sheets":
                export_sheets(meta.name, iar, _scene_for(project_id, iar), q, custom.title_block, out_file, paper)
            else:
                export_pdf_report(meta.name, iar, q, custom.currency, out_file)
        suffix = {"pdf": "_report", "csv": "_quantities", "sheets": f"_drawings_{paper}"}.get(format, "")
        return FileResponse(
            out_file,
            media_type={
                "dxf": "image/vnd.dxf", "pdf": "application/pdf", "sheets": "application/pdf",
                "ifc": "application/x-step", "csv": "text/csv",
            }[format],
            filename=f"{download_stem}{suffix}{out_file.suffix}",
        )

    scene = storage.get_model_3d(project_id)
    if not scene:
        iar = storage.get_iar(project_id)
        if not iar:
            raise HTTPException(status_code=400, detail="No 3D model generated yet")
        scene = reconstruct_3d_scene(iar)
        storage.save_model_3d(project_id, scene)

    custom = storage.get_customization(project_id)
    out_file = pdir / f"export.{format}"
    export_model_file(scene, custom, out_file, format)

    media_types = {
        "glb": "model/gltf-binary",
        "gltf": "model/gltf+json",
        "obj": "text/plain",
    }
    return FileResponse(
        out_file,
        media_type=media_types.get(format, "application/octet-stream"),
        filename=f"{download_stem}.{format}",
    )


@router.get("/projects/{project_id}/checks")
def get_design_checks(project_id: str):
    """Room sizes, doors, stairs and windows against the project's limits. Guidance, not an approval."""
    _require_project(project_id)
    iar = storage.get_iar(project_id)
    if not iar or not iar.walls:
        raise HTTPException(status_code=400, detail="There is no analysed plan to check yet.")
    return run_checks(iar, storage.get_customization(project_id).check_limits)


@router.get("/samples")
def list_samples():
    if not SAMPLES_DIR.exists():
        return {"samples": []}
    items = []
    upper = {name for names in SAMPLE_UPPER_FLOORS.values() for name in names}
    for f in sorted(SAMPLES_DIR.iterdir()):
        if f.is_file() and f.suffix.lower() in (".png", ".jpg", ".jpeg", ".pdf", ".dxf") and f.name not in upper:
            items.append({
                "filename": f.name,
                "format": f.suffix.lstrip(".").upper(),
                "size_kb": max(1, f.stat().st_size // 1024),
                "floors": 1 + len(SAMPLE_UPPER_FLOORS.get(f.name, [])),
            })
    return {"samples": items}


@router.post("/samples/{filename}/load")
def load_sample(filename: str, background_tasks: BackgroundTasks):
    sample_path = (SAMPLES_DIR / filename).resolve()
    if (
        sample_path.parent != SAMPLES_DIR.resolve()
        or not sample_path.is_file()
        or sample_path.suffix.lower() not in (".png", ".jpg", ".jpeg", ".pdf", ".dxf")
    ):
        raise HTTPException(status_code=404, detail="Sample file not found")

    proj = storage.create_project(sample_path.stem.replace("_", " ").title(), f"Sample plan: {filename}")
    for floor, name in enumerate([filename, *SAMPLE_UPPER_FLOORS.get(filename, [])]):
        sample = SAMPLES_DIR / name
        folder = storage.floor_dir(proj.id, floor)
        (folder / "source").mkdir(parents=True, exist_ok=True)
        shutil.copy2(sample, folder / "source" / name)
        ext = sample.suffix.lower()
        if ext in RASTER_EXTENSIONS:
            shutil.copy2(sample, folder / "preview.png")
        storage.save_floor_source(proj.id, FloorSource(
            floor=floor, filename=name, source_type=_source_type(ext),  # type: ignore[arg-type]
            page_count=_pdf_page_count(sample.read_bytes()) if ext == ".pdf" else 1,
        ))
    _refresh_meta(proj.id, f"Loaded sample {filename}; analyzing...")
    meta = storage.update_project_status(proj.id, "analyzing", 5, f"Loaded sample {filename}; analyzing...")

    background_tasks.add_task(pipeline.run_analysis_pipeline, proj.id)
    return meta


@router.get("/diagnostics/{project_id}")
def get_diagnostics(project_id: str, floor: int = FloorIndex):
    _require_project(project_id)
    pdir = storage.project_dir(project_id)
    diag_dir = pdir / "diagnostics"
    iar = storage.get_iar(project_id)
    custom = storage.get_customization(project_id)
    scene = storage.get_model_3d(project_id)

    validation = None
    val_path = diag_dir / "validation.json"
    if val_path.exists():
        try:
            validation = json.loads(val_path.read_text(encoding="utf-8"))
        except Exception:
            validation = None
    if validation is None and iar is not None:
        validation = validate_architecture(
            iar, custom, scene["center_offset"] if scene else None
        )

    stages = []
    for key, label, fname in [
        ("original", "1. Original / Normalized Plan", "preview.png"),
        ("preprocessed", "2. Preprocessed & Banner-Stripped", "diagnostics/preprocessed.png"),
        ("wall_mask", "3. Isolated Structural Wall Mask", "diagnostics/wall_mask.png"),
        ("centerlines", "4. Wall Centerlines & Nodes", "diagnostics/centerlines.png"),
        ("openings", "5. Detected Doors & Windows", "diagnostics/openings.png"),
        ("rooms", "6. Room Segmentation & Labels", "diagnostics/rooms.png"),
    ]:
        if (storage.floor_dir(project_id, floor) / fname).exists():
            stages.append({
                "key": key,
                "label": label,
                "url": f"/api/diagnostics/{project_id}/image/{key}?floor={floor}",
            })

    return {
        "project_id": project_id,
        "stages": stages,
        "validation": validation,
    }


@router.get("/diagnostics/{project_id}/image/{stage}")
def get_diagnostic_image(project_id: str, stage: str, floor: int = FloorIndex):
    _require_project(project_id)
    pdir = storage.floor_dir(project_id, floor)
    mapping = {
        "original": pdir / "preview.png",
        "preprocessed": pdir / "diagnostics" / "preprocessed.png",
        "wall_mask": pdir / "diagnostics" / "wall_mask.png",
        "centerlines": pdir / "diagnostics" / "centerlines.png",
        "openings": pdir / "diagnostics" / "openings.png",
        "rooms": pdir / "diagnostics" / "rooms.png",
    }
    target = mapping.get(stage)
    if not target or not target.exists():
        raise HTTPException(status_code=404, detail="Diagnostic image not found")
    return FileResponse(target, media_type="image/png")


@router.get("/assets/furniture/{kind}.glb")
def get_furniture_glb(kind: str):
    if kind not in FURNITURE_DIMENSIONS:
        raise HTTPException(status_code=404, detail=f"Unknown furniture asset '{kind}'")
    try:
        path = ensure_furniture_glb(kind)
    except Exception as exc:
        raise HTTPException(status_code=404, detail=f"Furniture asset error: {exc}") from exc
    return FileResponse(path, media_type="model/gltf-binary")

