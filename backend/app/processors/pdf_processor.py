from pathlib import Path
from typing import List
import cv2
import fitz  # PyMuPDF
import numpy as np

from app.processors.base import ProcessedPlan, VectorLine, VectorText
from app.processors.image_processor import preprocess_image_array


def process_pdf_file(
    file_path: Path, preview_out: Path | None = None, page_index: int = 0
) -> ProcessedPlan:
    doc = fitz.open(str(file_path))
    if len(doc) == 0:
        raise ValueError("PDF file has no pages.")

    idx = min(max(0, page_index), len(doc) - 1)
    page = doc[idx]
    rect = page.rect
    if rect.width <= 0 or rect.height <= 0:
        raise ValueError("PDF page has invalid dimensions.")

    # Render page at ~200 DPI for crisp raster + preview
    zoom = 200.0 / 72.0
    mat = fitz.Matrix(zoom, zoom)
    pix = page.get_pixmap(matrix=mat, alpha=False)
    img_rgb = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
    img_bgr = cv2.cvtColor(img_rgb, cv2.COLOR_RGB2BGR)

    # Text and vector positions come from page coordinates, so only pure scans are straightened
    is_scan = not page.get_text("text").strip() and not page.get_drawings()
    plan = preprocess_image_array(
        img_bgr, preview_out=preview_out, source_format="pdf_raster", straighten=is_scan
    )

    # Map PDF page points -> normalized preview pixel coordinates
    sx = plan.width / float(rect.width)
    sy = plan.height / float(rect.height)

    # Extract embedded text
    texts: List[VectorText] = []
    text_dict = page.get_text("dict")
    for block in text_dict.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            spans_text = " ".join(s.get("text", "") for s in line.get("spans", [])).strip()
            if not spans_text:
                continue
            bx0, by0, bx1, by1 = line.get("bbox", (0, 0, 0, 0))
            cx = ((bx0 + bx1) * 0.5 - rect.x0) * sx
            cy = ((by0 + by1) * 0.5 - rect.y0) * sy
            texts.append(
                VectorText(
                    text=spans_text,
                    position_px=(cx, cy),
                    bbox_px=[
                        (bx0 - rect.x0) * sx,
                        (by0 - rect.y0) * sy,
                        (bx1 - rect.x0) * sx,
                        (by1 - rect.y0) * sy,
                    ],
                )
            )
    plan.vector_texts = texts

    # Extract embedded vector drawings
    drawings = page.get_drawings()
    vlines: List[VectorLine] = []
    for d in drawings:
        stroke_w = float(d.get("width") or 1.0)
        for item in d.get("items", []):
            op = item[0]
            if op == "l":
                p1, p2 = item[1], item[2]
                vlines.append(
                    VectorLine(
                        start_px=((p1.x - rect.x0) * sx, (p1.y - rect.y0) * sy),
                        end_px=((p2.x - rect.x0) * sx, (p2.y - rect.y0) * sy),
                        stroke_width=stroke_w,
                    )
                )
            elif op == "re":
                r = item[1]
                x0, y0 = (r.x0 - rect.x0) * sx, (r.y0 - rect.y0) * sy
                x1, y1 = (r.x1 - rect.x0) * sx, (r.y1 - rect.y0) * sy
                # Add rectangle edges
                vlines.extend([
                    VectorLine((x0, y0), (x1, y0), stroke_width=stroke_w),
                    VectorLine((x1, y0), (x1, y1), stroke_width=stroke_w),
                    VectorLine((x1, y1), (x0, y1), stroke_width=stroke_w),
                    VectorLine((x0, y1), (x0, y0), stroke_width=stroke_w),
                ])

    # Line work is only needed when the walls are thin single lines
    if len(vlines) >= 8 and np.count_nonzero(plan.wall_mask) < 0.004 * plan.wall_mask.size:
        plan.vector_lines = vlines
        plan.source_format = "pdf_vector"

    if len(doc) > 1:
        plan.warnings.append(
            f"PDF contains {len(doc)} pages; analyzed page {idx + 1}."
        )

    doc.close()
    return plan
