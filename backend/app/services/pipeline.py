import json
from typing import Callable, List, Optional

from app.geometry.furniture import generate_room_furniture, recentre_furniture
from app.geometry.furniture_assets import ensure_all_furniture_glbs
from app.geometry.reconstructor import reconstruct_3d_scene
from app.geometry.storeys import KINDS, align_floor, bbox, floor_prefix, rail_balconies, transform_floor, without_floor
from app.processors.base import ProcessedPlan
from app.processors.dxf_processor import process_dxf_file
from app.processors.dwg_processor import DWGConversionError, convert_dwg_to_dxf
from app.processors.image_processor import process_image_file
from app.processors.pdf_processor import process_pdf_file
from app.recognition.ocr_extractor import erase_text, find_dimensions, read_texts
from app.recognition.opening_detector import detect_openings
from app.recognition.room_segmenter import (
    estimate_scale_from_overall_dimensions,
    estimate_scale_from_room_dimensions,
    segment_rooms,
)
from app.recognition.staircase_detector import detect_staircases
from app.recognition.validator import generate_diagnostic_images, validate_architecture
from app.recognition.wall_detector import detect_walls
from app.schemas.iar import ArchitecturalConfig, FloorPlan, IARModel, ScaleInfo
from app.services import storage


def _rescale_walls_and_openings(walls, doors, windows, factor: float):
    for w in walls:
        w.start = (round(w.start[0] * factor, 3), round(w.start[1] * factor, 3))
        w.end = (round(w.end[0] * factor, 3), round(w.end[1] * factor, 3))
        w.thickness = round(max(0.06, min(0.6, w.thickness * factor)), 3)
    for d in doors:
        d.width = round(max(0.55, min(2.4, d.width * factor)), 2)
    for win in windows:
        win.width = round(max(0.45, min(3.2, win.width * factor)), 2)


def _load_plan(project_id: str, floor: int, logs: List[str]) -> ProcessedPlan:
    src_file = storage.source_file(project_id, floor)
    source = storage.get_floor_source(project_id, floor)
    if src_file is None or source is None:
        raise FileNotFoundError("No uploaded floor plan file found for this floor.")
    preview_out = storage.floor_dir(project_id, floor) / "preview.png"
    ext = src_file.suffix.lower()
    logs.append(f"Source file: {src_file.name} ({ext})")
    if ext in (".jpg", ".jpeg", ".png", ".webp", ".bmp"):
        plan = process_image_file(src_file, preview_out=preview_out)
    elif ext == ".pdf":
        plan = process_pdf_file(src_file, preview_out=preview_out, page_index=source.page_index)
    elif ext == ".dxf":
        plan = process_dxf_file(src_file, preview_out=preview_out)
    elif ext == ".dwg":
        dxf_out = src_file.with_name(f"{src_file.stem}_converted.dxf")
        convert_dwg_to_dxf(src_file, dxf_out)
        plan = process_dxf_file(dxf_out, preview_out=preview_out)
    else:
        raise ValueError(f"Unsupported file format: {ext}")
    logs.append(
        f"Preprocessed: {plan.width}x{plan.height}px, format={plan.source_format}, skew={plan.skew_angle_deg}deg"
    )
    return plan


def _recognise(
    project_id: str,
    floor: int,
    config: ArchitecturalConfig,
    known_scale: Optional[ScaleInfo],
    ground: Optional[IARModel],
    logs: List[str],
    report: Callable[[int, str], None],
) -> IARModel:
    """
    Read one drawing. The result is a single-storey model in the drawing's own frame.
    `known_scale` is a scale measured earlier; `ground` helps when an upper floor shows no dimensions.
    """
    report(10, "Loading and preprocessing floor plan...")
    plan = _load_plan(project_id, floor, logs)

    if floor == 0:
        meta = storage.get_project_meta(project_id)
        if meta:
            meta.preview_url = meta.thumbnail_url = f"/api/projects/{project_id}/preview"
            storage.save_project_meta(meta)

    sheet = recognise_plan(plan, config, known_scale, ground, logs, report)
    generate_diagnostic_images(storage.floor_dir(project_id, floor), plan, sheet)
    return sheet


def recognise_plan(
    plan: ProcessedPlan,
    config: ArchitecturalConfig,
    known_scale: Optional[ScaleInfo] = None,
    ground: Optional[IARModel] = None,
    logs: Optional[List[str]] = None,
    report: Callable[[int, str], None] = lambda progress, stage: None,
) -> IARModel:
    """Turn a preprocessed drawing into a single-storey model. Reads and writes no files."""
    logs = logs if logs is not None else []
    report(20, "Reading room labels and dimensions...")
    texts = read_texts(plan)
    erase_text(plan, texts)
    plan.opening_labels = [t.position_px for t in texts if "opening" in t.text.lower()]
    logs.append(f"Drawing: walls are {plan.wall_style}; {len(texts)} text items")

    report(45, "Detecting structural walls and centerlines...")
    same_sheet = ground is not None and all(
        abs(a - b) <= 0.01 * b for a, b in zip((plan.width, plan.height), ground.image_size)
    )
    if known_scale and known_scale.calibrated:
        ppm, scale_source, calibrated = known_scale.pixels_per_meter, known_scale.source, True
    elif plan.detected_pixels_per_meter:
        ppm = plan.detected_pixels_per_meter
        scale_source = plan.scale_source
        calibrated = scale_source == "detected"
    else:
        ppm = ground.scale.pixels_per_meter if ground and same_sheet else round(max(plan.width, plan.height) / 16.0, 2)
        scale_source, calibrated = "estimated", False

    walls = detect_walls(plan, ppm, config)
    logs.append(f"Wall detector: {len(walls)} wall segments (initial ppm={ppm})")

    # Attempt automatic scale calibration BEFORE opening detection so door/window
    # pixel-to-meter thresholds match real architectural sizes
    scale_conflict = False
    new_ppm = None
    if not calibrated and len(walls) >= 4:
        room_ppm = estimate_scale_from_room_dimensions(walls, texts, ppm)
        overall_ppm = estimate_scale_from_overall_dimensions(walls, texts, ppm)
        logs.append(f"Scale candidates: room-labels={room_ppm}, overall-dimensions={overall_ppm}")
        candidates = [v for v in (room_ppm, overall_ppm) if v]
        if len(candidates) == 2:
            if abs(candidates[0] - candidates[1]) / max(candidates) <= 0.1:
                new_ppm = round(sum(candidates) / 2.0, 3)
            else:
                scale_conflict = True
        elif candidates:
            new_ppm = candidates[0]
        if new_ppm:
            scale_source, calibrated = "detected", True
            logs.append(f"Auto-calibrated scale from dimension annotations: ppm={new_ppm}")

    scale_note = None
    if not calibrated and ground is not None:
        if same_sheet:
            scale_note = "No usable dimensions on this drawing. It has the same sheet size as the ground floor, so that scale was used."
        elif walls and ground.storey("walls", 0):
            g, u = bbox(ground.storey("walls", 0)), bbox(walls)
            rx, ry = ((u[k + 2] - u[k]) / max(g[k + 2] - g[k], 1e-6) for k in (0, 1))
            if rx > 0 and ry > 0 and abs(rx - ry) <= 0.04 * max(rx, ry):
                new_ppm = round(ppm * (rx + ry) / 2, 3)
                scale_note = "No usable dimensions on this drawing. Its outline has the ground floor's proportions, so it was scaled to the same size."

    if new_ppm:
        _rescale_walls_and_openings(walls, [], [], ppm / new_ppm)
        ppm = new_ppm
    dimensions = find_dimensions(texts, ppm)

    report(72, "Detecting doors, windows, and room topology...")
    walls, doors, windows = detect_openings(plan, walls, ppm, config)
    logs.append(f"Openings: {len(doors)} doors, {len(windows)} windows (walls after bridging={len(walls)})")

    rooms = segment_rooms(walls, texts, ppm)
    stairs = detect_staircases(plan, ppm)
    logs.append(f"Room segmenter: {len(rooms)} rooms, {len(stairs)} staircases")

    warnings: List[str] = list(plan.warnings)
    if scale_conflict:
        warnings.append(
            "Dimension annotations disagree about the drawing scale; it was not applied automatically."
        )
    if scale_note:
        warnings.append(f"{scale_note} Check it with Scale Calibration in the 2D editor.")
    elif not calibrated:
        warnings.append(
            "Scale is estimated (no usable dimension annotations). All sizes are approximate: "
            "use Scale Calibration in the 2D editor before relying on measurements."
        )
    if not walls:
        warnings.append(
            "No walls were automatically detected. You can draw walls manually in the 2D editor."
        )
    if not rooms and walls:
        warnings.append(
            "Rooms could not be closed automatically. Snap wall endpoints in the 2D editor."
        )

    return IARModel(
        units=config.units,
        wall_height=config.wall_height,
        scale=(
            known_scale.model_copy()
            if known_scale and known_scale.calibrated
            else ScaleInfo(pixels_per_meter=ppm, calibrated=calibrated, source=scale_source)  # type: ignore[arg-type]
        ),
        config=config,
        image_size=(plan.width, plan.height),
        bounds_meters=(0.0, 0.0, round(plan.width / ppm, 3), round(plan.height / ppm, 3)),
        rooms=rooms,
        walls=walls,
        doors=doors,
        windows=windows,
        staircases=stairs,
        dimensions=dimensions,
        warnings=warnings,
    )


def _add_floor(building: IARModel, floor: int, sheet: IARModel, keep_offset, logs: List[str]) -> IARModel:
    """Put a recognised upper floor into the building and line it up with the floor below."""
    out = without_floor(building, floor)
    for kind in KINDS:
        items = getattr(sheet, kind)
        for e in items:
            e.id = f"f{floor}_{e.id}"
            e.floor = floor
            if hasattr(e, "wall_id"):
                e.wall_id = f"f{floor}_{e.wall_id}"
        setattr(out, kind, [*getattr(out, kind), *items])
    out.floor_plans.append(FloorPlan(floor=floor, scale=sheet.scale, image_size=sheet.image_size))
    out.floor_plans.sort(key=lambda p: p.floor)
    prefix = floor_prefix(floor)
    out.warnings += [prefix + w for w in sheet.warnings]
    if keep_offset is not None:
        transform_floor(out, floor, 1.0, keep_offset)
        out.floor_plan(floor).offset_source = "user"  # type: ignore[union-attr]
    elif sheet.walls:
        quality = align_floor(out, floor)
        logs.append(f"Alignment: {quality:.0%} of the wall length sits on walls below")
        if quality < 0.3:
            out.warnings.append(
                prefix + "Its position over the floor below is uncertain. Check it with Floor position in the 2D editor."
            )
    for name in rail_balconies(out, floor):
        out.warnings.append(
            prefix + f"The open sides of {name} are built as railings. Change them to walls in the 2D editor if they are not."
        )
    if out.config.num_floors <= floor:
        out.config = out.config.model_copy(update={"num_floors": floor + 1})
    return out


def _refresh_furniture(project_id: str, iar: IARModel, analysed: List[int]):
    """Furnish the newly read floors and keep the furniture of the others where it is."""
    ensure_all_furniture_glbs()
    cx, cz = reconstruct_3d_scene(iar)["center_offset"]
    custom = storage.get_customization(project_id)
    ox, oz = custom.furniture_origin or [cx, cz]
    keep_rooms = {r.id for r in iar.rooms if r.floor not in analysed}
    new_rooms = {r.id for r in iar.rooms if r.floor in analysed}
    kept = [i for i in custom.furniture if i.room_id in keep_rooms]
    for item in kept:
        item.position = [round(item.position[0] + ox - cx, 4), item.position[1], round(item.position[2] + oz - cz, 4)]
    fresh = [i for i in generate_room_furniture(iar, cx, cz) if i.room_id in new_rooms]
    used = {i.id for i in kept}
    n = 0
    for item in fresh:
        n += 1
        while f"furn_{n}" in used:
            n += 1
        item.id = f"furn_{n}"
    custom.furniture = kept + fresh
    custom.furniture_origin = [cx, cz]
    storage.save_customization(project_id, custom)
    return custom


def run_analysis_pipeline(project_id: str, floors: Optional[List[int]] = None) -> None:
    """
    Recognise the drawings of `floors` (default: every floor that has one), lowest first.
    A drawing that fails leaves the other floors untouched.
    """
    logs: List[str] = []
    todo = sorted(floors if floors is not None else [s.floor for s in storage.list_floor_sources(project_id, None)])
    building = storage.get_iar(project_id)
    done: List[int] = []
    failures: List[str] = []
    dwg_failed = False

    try:
        for i, floor in enumerate(todo):
            label = f"Floor {floor + 1}: " if len(todo) > 1 or floor else ""

            def report(pct: int, message: str, i=i, label=label) -> None:
                storage.update_project_status(
                    project_id, "analyzing", int((i * 100 + pct) / len(todo)), label + message
                )

            source = storage.get_floor_source(project_id, floor)
            floor_logs: List[str] = []
            try:
                config = building.config if building else ArchitecturalConfig()
                if floor == 0:
                    sheet = _recognise(
                        project_id, 0, config, building.scale if building else None, None, floor_logs, report
                    )
                    if building:
                        upper = without_floor(building, 0)
                        for kind in KINDS:
                            setattr(sheet, kind, [*getattr(sheet, kind), *getattr(upper, kind)])
                        sheet.floor_plans = upper.floor_plans
                        prefixes = tuple(floor_prefix(f) for f in range(1, storage.MAX_FLOORS))
                        sheet.warnings += [w for w in upper.warnings if w.startswith(prefixes)]
                        for p in sheet.floor_plans:
                            if p.offset_source == "estimated" and p.floor not in todo:
                                align_floor(sheet, p.floor)
                    building = sheet
                else:
                    if building is None:
                        raise ValueError("The ground floor has to be analysed first.")
                    old = building.floor_plan(floor)
                    keep = old.offset if old and old.offset_source == "user" else None
                    sheet = _recognise(
                        project_id, floor, config, old.scale if old else None, building, floor_logs, report
                    )
                    building = _add_floor(building, floor, sheet, keep, floor_logs)
                done.append(floor)
                error = None
            except Exception as exc:
                error = str(exc)
                floor_logs.append(f"ERROR: {exc}")
                failures.append(f"{label}{exc}")
                dwg_failed = dwg_failed or isinstance(exc, DWGConversionError)
            logs += [label + line for line in floor_logs]
            if source:
                source.error = error
                storage.save_floor_source(project_id, source)
            if floor == 0 and error:
                break

        if building is None or 0 in todo and 0 not in done:
            storage.update_project_status(
                project_id, "error", 0, "DWG conversion unavailable" if dwg_failed else "Analysis failed", failures[0]
            )
            return

        if done:
            storage.snapshot_iar(project_id, "Before re-analysis" if 0 in done else "Before reading a floor plan", building)
            storage.save_iar(project_id, building)
            custom = _refresh_furniture(project_id, building, done)
            logs.append(f"Furniture placer: {len(custom.furniture)} items placed")
            val = validate_architecture(building, custom, custom.furniture_origin)
            val["logs"] = logs
            diag = storage.project_dir(project_id) / "diagnostics"
            diag.mkdir(parents=True, exist_ok=True)
            (diag / "validation.json").write_text(json.dumps(val, indent=2), encoding="utf-8")

        read = [e for e in building.walls if e.floor in done]
        message = (
            f"Detected {len(read)} walls, {sum(r.floor in done for r in building.rooms)} rooms, "
            f"{sum(d.floor in done for d in building.doors)} doors, {sum(w.floor in done for w in building.windows)} windows"
            + (f" on {len(done)} floors." if len(done) > 1 else ".")
        ) if done else "The drawing could not be analysed."
        storage.update_project_status(
            project_id, "analyzed", 100, message, "; ".join(failures) or None
        )
    except Exception as exc:
        storage.update_project_status(project_id, "error", 0, "Analysis failed", str(exc))


def run_3d_generation_pipeline(project_id: str) -> None:
    try:
        storage.update_project_status(
            project_id, "generating_3d", 25, "Reconstructing continuous 3D wall polygons & rooms..."
        )
        iar = storage.get_iar(project_id)
        if iar is None:
            raise ValueError("No Intermediate Architectural Representation (IAR) found. Run analysis first.")

        ensure_all_furniture_glbs()
        scene_data = reconstruct_3d_scene(iar)
        storage.save_model_3d(project_id, scene_data)

        custom = storage.get_customization(project_id)
        cx, cz = scene_data["center_offset"]
        if not custom.furniture and iar.rooms:
            custom.furniture = generate_room_furniture(iar, cx, cz)
            custom.furniture_origin = [cx, cz]
            storage.save_customization(project_id, custom)
        elif custom.furniture:
            storage.save_customization(project_id, recentre_furniture(custom, cx, cz))

        pdir = storage.project_dir(project_id)
        diag_dir = pdir / "diagnostics"
        diag_dir.mkdir(parents=True, exist_ok=True)
        val = validate_architecture(iar, custom, scene_data["center_offset"])
        val_path = diag_dir / "validation.json"
        if val_path.exists():
            try:
                old = json.loads(val_path.read_text(encoding="utf-8"))
                val["logs"] = old.get("logs", [])
            except Exception:
                pass
        val_path.write_text(json.dumps(val, indent=2), encoding="utf-8")

        storage.update_project_status(
            project_id,
            "ready",
            100,
            f"3D model ready ({len(scene_data['walls'])} continuous wall meshes, {len(scene_data['floors'])} rooms, {len(custom.furniture)} furniture items).",
        )
    except Exception as exc:
        storage.update_project_status(
            project_id, "error", 0, "3D generation failed", str(exc)
        )
