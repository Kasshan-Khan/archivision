import hashlib
import re
from collections import OrderedDict
from typing import List, Optional, Tuple
import cv2
import numpy as np

from app.processors.base import ProcessedPlan, VectorText
from app.schemas.iar import DimensionAnnotation, RoomType

_ocr_engine = None
_ocr_init_failed = False


def _get_ocr():
    global _ocr_engine, _ocr_init_failed
    if _ocr_init_failed:
        return None
    if _ocr_engine is None:
        try:
            from rapidocr import RapidOCR
            _ocr_engine = RapidOCR()
        except Exception:
            _ocr_init_failed = True
            return None
    return _ocr_engine


_ocr_results: "OrderedDict[bytes, list]" = OrderedDict()


def _run_ocr(ocr, image: np.ndarray) -> list:
    """(box, text) pairs. Recent results are kept, so reading the same drawing again is quick."""
    key = hashlib.sha1(image.tobytes() + str(image.shape).encode()).digest()
    if key not in _ocr_results:
        result = ocr(image)
        boxes, txts = getattr(result, "boxes", None), getattr(result, "txts", None)
        _ocr_results[key] = list(zip(boxes, txts)) if boxes is not None and txts is not None else []
        while len(_ocr_results) > 16:
            _ocr_results.popitem(last=False)
    _ocr_results.move_to_end(key)
    return _ocr_results[key]


ROOM_KEYWORDS: List[Tuple[str, RoomType]] = [
    ("living", "living_room"),
    ("lving", "living_room"),
    ("lounge", "living_room"),
    ("family", "living_room"),
    ("sitting", "living_room"),
    ("drawing", "living_room"),
    ("master bed", "bedroom"),
    ("master bdrm", "bedroom"),
    ("bdrm", "bedroom"),
    ("bedroom", "bedroom"),
    ("bed room", "bedroom"),
    ("bed ", "bedroom"),
    ("mbr", "bedroom"),
    ("kitchen", "kitchen"),
    ("breakfast", "dining"),
    ("nook", "dining"),
    ("pantry", "kitchen"),
    ("master bath", "bathroom"),
    ("bath", "bathroom"),
    ("toilet", "bathroom"),
    ("washroom", "bathroom"),
    ("restroom", "bathroom"),
    ("wc", "bathroom"),
    ("powder", "bathroom"),
    ("dining", "dining"),
    ("foyer", "hallway"),
    ("entry", "hallway"),
    ("hall", "hallway"),
    ("landing", "hallway"),
    ("stair", "hallway"),
    ("corridor", "hallway"),
    ("lobby", "hallway"),
    ("office", "office"),
    ("study", "office"),
    ("work", "office"),
    ("patio", "balcony"),
    ("balcony", "balcony"),
    ("terrace", "balcony"),
    ("veranda", "balcony"),
    ("deck", "balcony"),
    ("porch", "balcony"),
    ("garage", "garage"),
    ("carport", "garage"),
    ("parking", "garage"),
    ("laundry", "other"),
    ("closet", "other"),
    ("utility", "other"),
]


def infer_room_type(label: str) -> RoomType:
    low = label.lower().strip()
    for kw, rtype in ROOM_KEYWORDS:
        if kw in low:
            return rtype
    return "other"


def normalize_room_label(text: str) -> str:
    t = text.strip()
    t = re.sub(r"\blving\b", "Living", t, flags=re.I)
    t = re.sub(r"\bbdrms?\b", "Bedroom", t, flags=re.I)
    return t.title()


def is_likely_room_label(text: str) -> bool:
    low = text.lower().strip()
    if len(low) < 3 or len(low) > 40:
        return False
    # Reject dimension strings
    if re.search(r"\d+['′]", low) or re.search(r"\d+\s*[x×]\s*\d+", low):
        return False
    for kw, _ in ROOM_KEYWORDS:
        if kw in low:
            return True
    return any(w in low for w in ("store", "storage", "room"))


def _clean_ocr_dim_text(text: str) -> str:
    # RapidOCR often reads inch quote " as ° or *
    return (
        text.strip()
        .replace("°", '"')
        .replace("*", '"')
        .replace("′", "'")
        .replace("″", '"')
    )


_DIM_METERS_RE = re.compile(r"^(\d+(?:\.\d+)?)\s*(?:m|meter|meters|metre|metres)$", re.I)
_DIM_CM_RE = re.compile(r"^(\d+(?:\.\d+)?)\s*(?:cm)$", re.I)
_DIM_MM_RE = re.compile(r"^(\d{3,5})\s*(?:mm)?$", re.I)
_DIM_FEET_IN_RE = re.compile(r"(\d+)\s*'\s*(\d+(?:\.\d+)?)?\s*\"?")
_DIM_FEET_RE = re.compile(r"^(\d+(?:\.\d+)?)\s*(?:ft|feet|foot)$", re.I)
_DIM_PAIR_RE = re.compile(r"(.+?)\s*[x×X]\s*(.+)")


def parse_single_dimension_meters(text: str) -> Optional[float]:
    t = _clean_ocr_dim_text(text)
    if m := _DIM_METERS_RE.match(t):
        val = float(m.group(1))
        if 0.3 <= val <= 100.0:
            return val
    if m := _DIM_CM_RE.match(t):
        val = float(m.group(1)) / 100.0
        if 0.3 <= val <= 100.0:
            return val
    if m := _DIM_FEET_IN_RE.fullmatch(t):
        ft = float(m.group(1))
        inches = float(m.group(2)) if m.group(2) else 0.0
        if inches > 11.9 and inches >= 10:
            # Handle OCR drop of apostrophe like 80" meaning 8'0"
            inches = 0.0
        val = (ft * 12.0 + inches) * 0.0254
        if 0.3 <= val <= 100.0:
            return val
    if m := _DIM_FEET_RE.match(t):
        val = float(m.group(1)) * 0.3048
        if 0.3 <= val <= 100.0:
            return val
    if m := _DIM_MM_RE.match(t):
        raw = float(m.group(1))
        if 500 <= raw <= 50000:
            return raw / 1000.0
    return None


def parse_dimension_pair_meters(text: str) -> Optional[Tuple[float, float]]:
    """Parse '12'0\" x 15'6\"' or '4.5m x 3.8m' into (w_meters, h_meters)."""
    t = _clean_ocr_dim_text(text)
    m = _DIM_PAIR_RE.match(t)
    if not m:
        return None
    d1 = parse_single_dimension_meters(m.group(1).strip())
    d2 = parse_single_dimension_meters(m.group(2).strip())
    if d1 is not None and d2 is not None:
        return (round(d1, 3), round(d2, 3))
    return None


def parse_dimension_meters(text: str) -> Optional[float]:
    pair = parse_dimension_pair_meters(text)
    if pair:
        return pair[0]
    return parse_single_dimension_meters(text)


def read_texts(plan: ProcessedPlan) -> List[VectorText]:
    """All lettering on the drawing: the file's own text plus OCR."""
    texts: List[VectorText] = list(plan.vector_texts)

    # Always run OCR for raster images AND PDFs (which frequently embed the plan as a raster image)
    if plan.source_format != "dxf":
        ocr = _get_ocr()
        if ocr is not None:
            try:
                for box, txt in _run_ocr(ocr, plan.image_bgr):
                    txt_s = str(txt).strip()
                    if not txt_s:
                        continue
                    pts = np.array(box, dtype=np.float32)
                    cx = float(np.mean(pts[:, 0]))
                    cy = float(np.mean(pts[:, 1]))
                    # Avoid duplicates if PDF also had vector text at same spot
                    dup = any(
                        abs(vt.position_px[0] - cx) < 25
                        and abs(vt.position_px[1] - cy) < 25
                        and vt.text.lower() == txt_s.lower()
                        for vt in texts
                    )
                    if not dup:
                        bbox = [
                            float(np.min(pts[:, 0])),
                            float(np.min(pts[:, 1])),
                            float(np.max(pts[:, 0])),
                            float(np.max(pts[:, 1])),
                        ]
                        texts.append(
                            VectorText(text=txt_s, position_px=(cx, cy), bbox_px=bbox)
                        )
            except Exception:
                pass
    return texts


def erase_text(plan: ProcessedPlan, texts: List[VectorText]) -> None:
    """Remove lettering from the masks. A stroke that leaves its text box is not lettering."""
    for mask in (plan.wall_mask, plan.thin_mask):
        n, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
        if n <= 1:
            continue
        x0, y0 = stats[:, cv2.CC_STAT_LEFT], stats[:, cv2.CC_STAT_TOP]
        x1, y1 = x0 + stats[:, cv2.CC_STAT_WIDTH], y0 + stats[:, cv2.CC_STAT_HEIGHT]
        drop = np.zeros(n, bool)
        for t in texts:
            if t.bbox_px is None:
                continue
            a, b, c, d = t.bbox_px
            m = 0.15 * (d - b) + 2
            drop |= (x0 >= a - m) & (y0 >= b - m) & (x1 <= c + m) & (y1 <= d + m)
        drop[0] = False
        mask[drop[labels]] = 0


def find_dimensions(texts: List[VectorText], pixels_per_meter: float) -> List[DimensionAnnotation]:
    dimensions: List[DimensionAnnotation] = []
    for idx, vt in enumerate(texts):
        val_m = parse_dimension_meters(vt.text)
        if val_m is not None:
            dimensions.append(
                DimensionAnnotation(
                    id=f"dim_{idx + 1}",
                    text=_clean_ocr_dim_text(vt.text),
                    value_meters=round(val_m, 3),
                    position=(
                        round(vt.position_px[0] / pixels_per_meter, 3),
                        round(vt.position_px[1] / pixels_per_meter, 3),
                    ),
                    bbox=vt.bbox_px,
                )
            )

    return dimensions
