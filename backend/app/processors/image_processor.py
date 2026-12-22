import math
from pathlib import Path
from typing import List, Tuple
import cv2
import numpy as np

from app.processors.base import ProcessedPlan
from app.recognition.wall_mask import find_walls


def normalize_image(
    img: np.ndarray, target_max_dim: int = 1600, min_dim: int = 1000
) -> np.ndarray:
    h, w = img.shape[:2]
    max_dim = max(h, w)
    scale = 1.0
    if max_dim > target_max_dim:
        scale = target_max_dim / float(max_dim)
    elif max_dim < min_dim:
        scale = min_dim / float(max_dim)
    if abs(scale - 1.0) > 1e-3:
        new_w = max(1, int(round(w * scale)))
        new_h = max(1, int(round(h * scale)))
        interp = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_CUBIC
        img = cv2.resize(img, (new_w, new_h), interpolation=interp)
    return img


def _suppress_page_banners(img_bgr: np.ndarray, gray: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """
    Remove solid full-width header/footer banners (e.g., title block dark bars at top/bottom)
    so they are never misclassified as building walls.
    """
    h, w = gray.shape[:2]
    dark = gray < 110
    row_ratio = np.mean(dark, axis=1)

    cleaned_bgr = img_bgr.copy()
    cleaned_gray = gray.copy()

    # Check top 25% and bottom 15% for thick solid page banners (>= 28 consecutive dark rows)
    # so genuine 10-25px thick exterior house walls are never stripped.
    top_limit = int(h * 0.25)
    bot_start = int(h * 0.85)

    run_len = 0
    banner_end = -1
    for y in range(top_limit):
        if row_ratio[y] > 0.78:
            run_len += 1
            if run_len >= 28:
                banner_end = y
        else:
            if banner_end >= 0:
                break
            run_len = 0

    if banner_end >= 0:
        clear_to = min(h, banner_end + 18)
        cleaned_bgr[:clear_to, :] = 255
        cleaned_gray[:clear_to, :] = 255

    run_len = 0
    banner_start = h
    for y in range(h - 1, bot_start - 1, -1):
        if row_ratio[y] > 0.78:
            run_len += 1
            if run_len >= 28:
                banner_start = y
        else:
            if banner_start < h:
                break
            run_len = 0

    if banner_start < h:
        clear_from = max(0, banner_start - 16)
        cleaned_bgr[clear_from:, :] = 255
        cleaned_gray[clear_from:, :] = 255

    return cleaned_bgr, cleaned_gray


def _correct_skew(img_bgr: np.ndarray, gray: np.ndarray) -> Tuple[np.ndarray, np.ndarray, float]:
    """
    Detect dominant orientation skew in [-12, +12] degrees and deskew if > 0.7 deg.
    """
    edges = cv2.Canny(gray, 50, 150)
    lines = cv2.HoughLinesP(
        edges, 1, np.pi / 180.0, threshold=80,
        minLineLength=max(60, int(min(gray.shape) * 0.08)), maxLineGap=10
    )
    if lines is None:
        return img_bgr, gray, 0.0

    deltas: List[float] = []
    for x1, y1, x2, y2 in np.asarray(lines).reshape(-1, 4):
        ang = math.degrees(math.atan2(y2 - y1, x2 - x1)) % 90.0
        if ang > 45.0:
            ang -= 90.0
        if abs(ang) <= 12.0:
            deltas.append(ang)

    if len(deltas) < 6:
        return img_bgr, gray, 0.0

    med = float(np.median(deltas))
    if abs(med) < 0.7:
        return img_bgr, gray, 0.0

    # Grow the canvas so rotated corners are not cut off
    h, w = gray.shape[:2]
    mat = cv2.getRotationMatrix2D((w * 0.5, h * 0.5), med, 1.0)
    cos, sin = abs(mat[0, 0]), abs(mat[0, 1])
    new_w, new_h = int(math.ceil(w * cos + h * sin)), int(math.ceil(w * sin + h * cos))
    mat[0, 2] += (new_w - w) * 0.5
    mat[1, 2] += (new_h - h) * 0.5
    rot_gray = cv2.warpAffine(
        gray, mat, (new_w, new_h), flags=cv2.INTER_CUBIC, borderValue=255
    )
    rot_bgr = cv2.warpAffine(
        img_bgr, mat, (new_w, new_h), flags=cv2.INTER_CUBIC, borderValue=(255, 255, 255)
    )
    return rot_bgr, rot_gray, round(med, 2)


def rectify_photographed_page(img_bgr: np.ndarray) -> np.ndarray | None:
    """
    If the image is a photo of a sheet of paper on a darker surface, return the sheet seen
    straight on with even lighting. Returns None for ordinary scans and digital drawings.
    """
    h, w = img_bgr.shape[:2]
    k = 900.0 / max(h, w)
    small = cv2.resize(img_bgr, (max(1, int(w * k)), max(1, int(h * k))), interpolation=cv2.INTER_AREA)
    gray = cv2.GaussianBlur(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), (7, 7), 0)
    _, bright = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    bright = cv2.morphologyEx(bright, cv2.MORPH_CLOSE, np.ones((25, 25), np.uint8))
    contours, _ = cv2.findContours(bright, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    page = max(contours, key=cv2.contourArea)
    share = cv2.contourArea(page) / float(gray.size)
    if not 0.25 < share < 0.96:
        return None
    hull = cv2.convexHull(page)
    if cv2.contourArea(page) < 0.95 * cv2.contourArea(hull):
        return None
    quad = cv2.approxPolyDP(hull, 0.02 * cv2.arcLength(hull, True), True).reshape(-1, 2)
    if len(quad) != 4:
        return None
    # Paper must be clearly brighter than what surrounds it
    mask = np.zeros_like(gray)
    cv2.fillConvexPoly(mask, quad.astype(np.int32), 255)
    ring = cv2.dilate(mask, np.ones((31, 31), np.uint8)) & ~cv2.dilate(mask, np.ones((7, 7), np.uint8))
    if np.count_nonzero(ring) < 500:
        return None
    inner = float(np.median(gray[mask > 0]))
    if inner < 140 or inner - float(np.median(gray[ring > 0])) < 45:
        return None

    pts = quad.astype(np.float32) / k
    s, d = pts.sum(axis=1), pts[:, 0] - pts[:, 1]
    src = np.array([pts[s.argmin()], pts[d.argmax()], pts[s.argmax()], pts[d.argmin()]], np.float32)
    if len({tuple(p) for p in src}) != 4:
        return None
    out_w = int(max(np.linalg.norm(src[1] - src[0]), np.linalg.norm(src[2] - src[3])))
    out_h = int(max(np.linalg.norm(src[3] - src[0]), np.linalg.norm(src[2] - src[1])))
    # Trim 1% so the paper edge itself is not read as a wall
    mx, my = 0.01 * out_w, 0.01 * out_h
    dst = np.array([[-mx, -my], [out_w + mx, -my], [out_w + mx, out_h + my], [-mx, out_h + my]], np.float32)
    flat = cv2.warpPerspective(img_bgr, cv2.getPerspectiveTransform(src, dst), (out_w, out_h), flags=cv2.INTER_CUBIC)
    # Divide by the paper's own brightness to remove shadows and uneven light
    size = max(31, int(0.06 * max(out_w, out_h)) | 1)
    paper = cv2.GaussianBlur(cv2.dilate(flat, np.ones((size, size), np.uint8)), (size, size), 0)
    return cv2.divide(flat, np.maximum(paper, 1), scale=255)


def preprocess_image_array(
    img_bgr: np.ndarray,
    preview_out: Path | None = None,
    source_format: str = "image",
    straighten: bool = True,
) -> ProcessedPlan:
    if img_bgr is None or img_bgr.size == 0:
        raise ValueError("Empty or unreadable image.")

    if len(img_bgr.shape) == 2:
        img_bgr = cv2.cvtColor(img_bgr, cv2.COLOR_GRAY2BGR)
    elif img_bgr.shape[2] == 4:
        alpha = img_bgr[:, :, 3:4].astype(np.float32) / 255.0
        rgb = img_bgr[:, :, :3].astype(np.float32)
        white = np.full_like(rgb, 255.0)
        img_bgr = (rgb * alpha + white * (1.0 - alpha)).astype(np.uint8)

    warnings: List[str] = []
    page = rectify_photographed_page(img_bgr) if straighten else None
    if page is not None:
        img_bgr = page
        warnings.append(
            "The plan looks like a photo of a page, so its perspective and lighting were corrected. "
            "Check one known dimension with Scale Calibration."
        )
    img_bgr = normalize_image(img_bgr)

    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    if float(np.mean(gray)) < 110.0:
        gray = 255 - gray

    # Suppress dark title banners before thresholding
    _, clean_gray = _suppress_page_banners(img_bgr, gray)

    # Skew correction. The straightened image replaces the original everywhere (preview, OCR,
    # overlays) so that walls, text and the picture in the editor share one coordinate system.
    skew_deg = 0.0
    if straighten:
        img_bgr, clean_gray, skew_deg = _correct_skew(img_bgr, clean_gray)
        if skew_deg:
            warnings.append(f"The drawing was rotated by {abs(skew_deg):.1f}° to straighten it.")
    h, w = clean_gray.shape[:2]

    if preview_out is not None:
        preview_out.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(preview_out), img_bgr)

    # Denoise preserving crisp architectural corners
    denoised = cv2.bilateralFilter(clean_gray, d=5, sigmaColor=40, sigmaSpace=40)

    # Dark-ink mask: ignore light gray watermarks (>170) while capturing dark architectural lines
    _, dark_thresh = cv2.threshold(denoised, 155, 255, cv2.THRESH_BINARY_INV)
    adaptive = cv2.adaptiveThreshold(
        denoised, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 25, 12
    )
    # Combine: pixel must be genuinely dark (<175) AND locally darker than background
    _, not_watermark = cv2.threshold(denoised, 175, 255, cv2.THRESH_BINARY_INV)
    binary = cv2.bitwise_or(dark_thresh, cv2.bitwise_and(adaptive, not_watermark))

    # Separate walls (however they are drawn) from the thin strokes of everything else
    wall_mask, wall_style = find_walls(denoised, binary)
    thin_mask = cv2.bitwise_and(binary, cv2.bitwise_not(cv2.dilate(wall_mask, np.ones((3, 3), np.uint8))))

    # Extract general Hough line segments for fallback/double-line/staircase detection
    edges = cv2.Canny(denoised, 50, 150, apertureSize=3)
    raw_lines = cv2.HoughLinesP(
        edges,
        rho=1,
        theta=np.pi / 180.0,
        threshold=45,
        minLineLength=max(20, int(min(w, h) * 0.02)),
        maxLineGap=10,
    )
    segments: List[Tuple[float, float, float, float]] = []
    if raw_lines is not None:
        for x1, y1, x2, y2 in np.asarray(raw_lines).reshape(-1, 4):
            segments.append((float(x1), float(y1), float(x2), float(y2)))

    return ProcessedPlan(
        image_bgr=img_bgr,
        gray=clean_gray,
        binary=binary,
        wall_mask=wall_mask,
        thin_mask=thin_mask,
        wall_style=wall_style,
        width=w,
        height=h,
        source_format=source_format,
        line_segments=segments,
        skew_angle_deg=skew_deg,
        perspective_corrected=page is not None,
        warnings=warnings,
    )


def process_image_file(file_path: Path, preview_out: Path | None = None) -> ProcessedPlan:
    img = cv2.imread(str(file_path), cv2.IMREAD_UNCHANGED)
    if img is None:
        raise ValueError(f"Could not decode image file: {file_path.name}")
    return preprocess_image_array(img, preview_out=preview_out, source_format="image")
