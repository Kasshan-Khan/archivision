from pathlib import Path
from typing import List, Tuple
import cv2
import ezdxf
import numpy as np

from app.processors.base import ProcessedPlan, VectorArc, VectorLine, VectorText
from app.processors.image_processor import preprocess_image_array

# DXF $INSUNITS mapping to meters
INSUNITS_TO_METERS = {
    1: 0.0254,     # Inches
    2: 0.3048,     # Feet
    4: 0.001,      # Millimeters
    5: 0.01,       # Centimeters
    6: 1.0,        # Meters
}


def process_dxf_file(file_path: Path, preview_out: Path | None = None) -> ProcessedPlan:
    try:
        doc = ezdxf.readfile(str(file_path))
    except Exception as exc:
        raise ValueError(f"Failed to parse DXF file: {exc}") from exc

    msp = doc.modelspace()
    insunits = int(doc.header.get("$INSUNITS", 0) or 0)
    unit_to_m = INSUNITS_TO_METERS.get(insunits)
    scale_source = "detected" if unit_to_m is not None else "estimated"

    raw_lines: List[Tuple[Tuple[float, float], Tuple[float, float], str]] = []
    raw_arcs: List[Tuple[Tuple[float, float], float, float, float, str]] = []
    raw_texts: List[Tuple[str, Tuple[float, float]]] = []

    def handle_entity(ent):
        dxftype = ent.dxftype()
        layer = str(getattr(ent.dxf, "layer", "0") or "0")
        if dxftype == "LINE":
            s = ent.dxf.start
            e = ent.dxf.end
            raw_lines.append(((float(s.x), float(s.y)), (float(e.x), float(e.y)), layer))
        elif dxftype == "LWPOLYLINE":
            pts = [(float(p[0]), float(p[1])) for p in ent.get_points("xy")]
            for i in range(len(pts) - 1):
                raw_lines.append((pts[i], pts[i + 1], layer))
            if ent.closed and len(pts) > 2:
                raw_lines.append((pts[-1], pts[0], layer))
        elif dxftype == "POLYLINE":
            pts = [(float(v.dxf.location.x), float(v.dxf.location.y)) for v in ent.vertices]
            for i in range(len(pts) - 1):
                raw_lines.append((pts[i], pts[i + 1], layer))
            if ent.is_closed and len(pts) > 2:
                raw_lines.append((pts[-1], pts[0], layer))
        elif dxftype == "ARC":
            c = ent.dxf.center
            raw_arcs.append((
                (float(c.x), float(c.y)),
                float(ent.dxf.radius),
                float(ent.dxf.start_angle),
                float(ent.dxf.end_angle),
                layer,
            ))
        elif dxftype == "TEXT":
            txt = str(ent.dxf.text or "").strip()
            ins = ent.dxf.insert
            if txt:
                raw_texts.append((txt, (float(ins.x), float(ins.y))))
        elif dxftype == "MTEXT":
            txt = ent.plain_text().strip()
            ins = ent.dxf.insert
            if txt:
                raw_texts.append((txt, (float(ins.x), float(ins.y))))
        elif dxftype == "INSERT":
            try:
                for sub in ent.virtual_entities():
                    handle_entity(sub)
            except Exception:
                pass

    for entity in msp:
        handle_entity(entity)

    if not raw_lines and not raw_arcs:
        raise ValueError("DXF file contains no supported geometric entities (LINE/POLYLINE/ARC).")

    # Compute bounding box in DXF units
    xs: List[float] = []
    ys: List[float] = []
    for p1, p2, _ in raw_lines:
        xs.extend([p1[0], p2[0]])
        ys.extend([p1[1], p2[1]])
    for c, r, _, _, _ in raw_arcs:
        xs.extend([c[0] - r, c[0] + r])
        ys.extend([c[1] - r, c[1] + r])

    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    span_x = max(1e-6, max_x - min_x)
    span_y = max(1e-6, max_y - min_y)
    max_span = max(span_x, span_y)

    # Heuristic unit inference if $INSUNITS is missing
    if unit_to_m is None:
        if max_span > 1500:
            unit_to_m = 0.001  # mm
        elif max_span > 150:
            unit_to_m = 0.01   # cm
        else:
            unit_to_m = 1.0    # meters

    # Render onto a clean 1400px canvas with padding (flip Y so +Y up -> +Y down in image)
    target_dim = 1200
    pad = 80
    scale_px_per_dxf = target_dim / max_span
    img_w = int(round(span_x * scale_px_per_dxf)) + 2 * pad
    img_h = int(round(span_y * scale_px_per_dxf)) + 2 * pad

    def to_px(pt: Tuple[float, float]) -> Tuple[float, float]:
        px = (pt[0] - min_x) * scale_px_per_dxf + pad
        py = (max_y - pt[1]) * scale_px_per_dxf + pad
        return (px, py)

    img_bgr = np.full((img_h, img_w, 3), 255, dtype=np.uint8)
    binary = np.zeros((img_h, img_w), dtype=np.uint8)

    vector_lines: List[VectorLine] = []
    line_segments: List[Tuple[float, float, float, float]] = []
    for p1, p2, layer in raw_lines:
        q1 = to_px(p1)
        q2 = to_px(p2)
        vector_lines.append(VectorLine(start_px=q1, end_px=q2, layer=layer))
        line_segments.append((q1[0], q1[1], q2[0], q2[1]))
        pt1 = (int(round(q1[0])), int(round(q1[1])))
        pt2 = (int(round(q2[0])), int(round(q2[1])))
        layer_upper = layer.upper()
        if "DOOR" in layer_upper:
            color = (180, 110, 40)
        elif "WIN" in layer_upper:
            color = (200, 140, 30)
        else:
            color = (25, 25, 30)
            cv2.line(binary, pt1, pt2, 255, thickness=3)
        cv2.line(img_bgr, pt1, pt2, color, thickness=2, lineType=cv2.LINE_AA)

    vector_arcs: List[VectorArc] = []
    for c, r, sa, ea, layer in raw_arcs:
        qc = to_px(c)
        qr = r * scale_px_per_dxf
        vector_arcs.append(VectorArc(center_px=qc, radius_px=qr, start_angle_deg=sa, end_angle_deg=ea, layer=layer))
        if qr >= 3:
            cv2.ellipse(
                img_bgr,
                (int(round(qc[0])), int(round(qc[1]))),
                (int(round(qr)), int(round(qr))),
                0,
                -ea,
                -sa,
                (180, 110, 40),
                1,
                cv2.LINE_AA,
            )

    lines_only = img_bgr.copy()
    vector_texts: List[VectorText] = []
    for txt, pos in raw_texts:
        qp = to_px(pos)
        vector_texts.append(VectorText(text=txt, position_px=qp))
        cv2.putText(
            img_bgr,
            txt[:24],
            (int(round(qp[0])), int(round(qp[1]))),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.45,
            (80, 80, 90),
            1,
            cv2.LINE_AA,
        )

    if preview_out is not None:
        preview_out.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(preview_out), img_bgr)

    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    pixels_per_meter = scale_px_per_dxf / unit_to_m

    warnings: List[str] = []
    if scale_source == "estimated":
        warnings.append(
            "DXF $INSUNITS header was not set; scale was estimated from drawing extent. Please verify or calibrate."
        )

    # Walls drawn as two faces are read from the picture, like any other drawing with hollow walls.
    # Single-line walls and layer-based openings are read from the CAD entities themselves.
    seen = preprocess_image_array(lines_only, source_format="dxf", straighten=False)
    if seen.wall_style == "hollow" and (seen.width, seen.height) == (img_w, img_h):
        seen.image_bgr = img_bgr
        seen.vector_texts = vector_texts
        seen.detected_pixels_per_meter = pixels_per_meter
        seen.scale_source = scale_source
        seen.warnings = warnings
        return seen

    return ProcessedPlan(
        image_bgr=img_bgr,
        gray=gray,
        binary=binary,
        wall_mask=binary.copy(),
        thin_mask=np.zeros_like(binary),
        width=img_w,
        height=img_h,
        source_format="dxf",
        line_segments=line_segments,
        vector_lines=vector_lines,
        vector_arcs=vector_arcs,
        vector_texts=vector_texts,
        detected_pixels_per_meter=pixels_per_meter,
        scale_source=scale_source,
        warnings=warnings,
    )
