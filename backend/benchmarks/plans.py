"""
One house with known geometry, drawn in the styles real floor plans come in.

The bundled samples are clean. Real drawings have hollow or hatched walls, furniture, scan noise,
colour and low resolution. Drawing the *same* house each way shows which style costs accuracy.
"""
import math
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Tuple

import cv2
import numpy as np

PPM = 90  # pixels per metre of the drawings
MARGIN = 1.3  # metres of paper around the house


@dataclass
class Wall:
    a: Tuple[float, float]
    b: Tuple[float, float]
    thickness: float


@dataclass
class Opening:
    kind: str
    centre: Tuple[float, float]
    width: float
    horizontal: bool
    swing: Tuple[int, int] = (1, 1)  # hinge end, side the leaf opens to


@dataclass
class House:
    walls: List[Wall]
    openings: List[Opening]
    rooms: Dict[str, Tuple[float, float, float, float]]
    size: Tuple[float, float]


EXT, INT = 0.24, 0.12
HOUSE = House(
    size=(12.0, 9.0),
    walls=[
        Wall((0, 0), (12, 0), EXT), Wall((12, 0), (12, 9), EXT),
        Wall((12, 9), (0, 9), EXT), Wall((0, 9), (0, 0), EXT),
        Wall((5, 0), (5, 9), INT), Wall((5, 4.2), (12, 4.2), INT),
        Wall((8.6, 0), (8.6, 4.2), INT), Wall((9.2, 4.2), (9.2, 9), INT),
        Wall((0, 5.4), (5, 5.4), INT),
    ],
    openings=[
        Opening("door", (2.6, 9), 1.0, True, (1, -1)),
        Opening("door", (5, 3.2), 0.9, False, (1, 1)),
        Opening("door", (5, 6.9), 0.9, False, (-1, 1)),
        Opening("door", (3.6, 5.4), 0.9, True, (-1, -1)),
        Opening("door", (8.6, 3.3), 0.8, False, (1, 1)),
        Opening("door", (9.2, 5.1), 0.8, False, (1, 1)),
        Opening("window", (2.4, 0), 1.8, True), Opening("window", (6.8, 0), 1.5, True),
        Opening("window", (10.3, 0), 1.2, True), Opening("window", (0, 2.6), 1.6, False),
        Opening("window", (0, 7.2), 1.2, False), Opening("window", (12, 2.0), 1.4, False),
        Opening("window", (12, 6.6), 0.9, False), Opening("window", (7.1, 9), 1.8, True),
    ],
    rooms={
        "Living Room": (0, 0, 5, 5.4), "Kitchen": (0, 5.4, 5, 9), "Bedroom": (5, 0, 8.6, 4.2),
        "Study": (8.6, 0, 12, 4.2), "Dining Room": (5, 4.2, 9.2, 9), "Bathroom": (9.2, 4.2, 12, 9),
    },
)


def _px(p) -> Tuple[int, int]:
    return int(round((p[0] + MARGIN) * PPM)), int(round((p[1] + MARGIN) * PPM))


def _wall_mask(house: House) -> np.ndarray:
    h, w = int((house.size[1] + 2 * MARGIN) * PPM), int((house.size[0] + 2 * MARGIN) * PPM)
    mask = np.zeros((h, w), np.uint8)
    for wall in house.walls:
        t = wall.thickness / 2
        x0, x1 = sorted((wall.a[0], wall.b[0]))
        y0, y1 = sorted((wall.a[1], wall.b[1]))
        # Exterior walls run through the corner; interior ones stop at the wall they meet
        cv2.rectangle(mask, _px((x0 - t, y0 - t)), _px((x1 + t, y1 + t)), 255, -1)
    for o in house.openings:
        t = 0.16
        a, b = o.centre[0] - o.width / 2, o.centre[0] + o.width / 2
        c, d = o.centre[1] - o.width / 2, o.centre[1] + o.width / 2
        if o.horizontal:
            cv2.rectangle(mask, _px((a, o.centre[1] - t)), _px((b, o.centre[1] + t)), 0, -1)
        else:
            cv2.rectangle(mask, _px((o.centre[0] - t, c)), _px((o.centre[0] + t, d)), 0, -1)
    return mask


def _openings(img, house: House, ink, line: int, arcs: bool = True) -> None:
    for o in house.openings:
        cx, cy = o.centre
        r = o.width / 2
        if o.kind == "window":
            for off in (-0.11, 0.0, 0.11):
                a = (cx - r, cy + off) if o.horizontal else (cx + off, cy - r)
                b = (cx + r, cy + off) if o.horizontal else (cx + off, cy + r)
                cv2.line(img, _px(a), _px(b), ink, line, cv2.LINE_AA)
        elif arcs:
            end, side = o.swing
            hinge = (cx + end * r, cy) if o.horizontal else (cx, cy + end * r)
            tip = (hinge[0], hinge[1] + side * o.width) if o.horizontal else (hinge[0] + side * o.width, hinge[1])
            cv2.line(img, _px(hinge), _px(tip), ink, line, cv2.LINE_AA)
            shut = (cx - end * r, cy) if o.horizontal else (cx, cy - end * r)
            a0 = math.atan2(shut[1] - hinge[1], shut[0] - hinge[0])
            a1 = math.atan2(tip[1] - hinge[1], tip[0] - hinge[0])
            turn = (a1 - a0 + math.pi) % (2 * math.pi) - math.pi
            pts = [
                _px((hinge[0] + o.width * math.cos(a0 + turn * k / 24), hinge[1] + o.width * math.sin(a0 + turn * k / 24)))
                for k in range(25)
            ]
            cv2.polylines(img, [np.array(pts, np.int32)], False, ink, line, cv2.LINE_AA)


def _labels(img, house: House, ink) -> None:
    font = cv2.FONT_HERSHEY_SIMPLEX
    for name, (x0, y0, x1, y1) in house.rooms.items():
        x, y = _px(((x0 + x1) / 2, (y0 + y1) / 2))
        for text, scale, dy in ((name, 0.62, 0), (f"{x1 - x0:.1f}m x {y1 - y0:.1f}m", 0.5, 24)):
            (tw, _), _ = cv2.getTextSize(text, font, scale, 1)
            cv2.putText(img, text, (x - tw // 2, y + dy), font, scale, ink, 1, cv2.LINE_AA)


def _furniture(img, ink) -> None:
    """Beds, sofas, counters, a table and bathroom fixtures, drawn as plans show them."""
    def rect(x0, y0, x1, y1, t=2):
        cv2.rectangle(img, _px((x0, y0)), _px((x1, y1)), ink, t, cv2.LINE_AA)
    rect(0.3, 1.0, 1.2, 3.6); rect(0.3, 1.0, 0.55, 3.6)  # sofa
    rect(1.8, 1.8, 2.9, 2.6)  # coffee table
    rect(0.15, 8.3, 1.9, 8.85); rect(0.15, 5.6, 0.75, 8.3)  # counters
    for cx, cy in ((0.35, 6.2), (0.55, 6.2), (0.35, 6.5), (0.55, 6.5)):
        cv2.circle(img, _px((cx, cy)), 8, ink, 2, cv2.LINE_AA)
    rect(6.0, 0.2, 7.6, 2.2); rect(6.1, 0.3, 6.75, 0.7); rect(6.85, 0.3, 7.5, 0.7)  # bed
    cv2.line(img, _px((6.0, 0.95)), _px((7.6, 0.95)), ink, 2, cv2.LINE_AA)
    rect(10.8, 0.4, 11.8, 1.9)  # desk
    rect(6.3, 5.9, 8.1, 6.9)  # dining table
    for cx in (6.7, 7.2, 7.7):
        rect(cx - 0.2, 5.45, cx + 0.2, 5.8); rect(cx - 0.2, 7.0, cx + 0.2, 7.35)
    rect(10.0, 8.1, 11.8, 8.85); cv2.ellipse(img, _px((10.9, 8.47)), (66, 26), 0, 0, 360, ink, 2, cv2.LINE_AA)
    cv2.ellipse(img, _px((11.5, 7.55)), (24, 17), 0, 0, 360, ink, 2, cv2.LINE_AA)
    rect(11.2, 4.4, 11.85, 5.1)


def _base(house: House, paper=(255, 255, 255)) -> Tuple[np.ndarray, np.ndarray]:
    mask = _wall_mask(house)
    return np.full((*mask.shape, 3), paper, np.uint8), mask


def _outline(img, mask, ink, line) -> None:
    contours, _ = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    cv2.drawContours(img, contours, -1, ink, line, cv2.LINE_AA)


INK = (25, 25, 25)


def solid(house=HOUSE):
    img, mask = _base(house)
    img[mask > 0] = INK
    _openings(img, house, INK, 2)
    _labels(img, house, INK)
    return img


def furnished(house=HOUSE):
    img = solid(house)
    _furniture(img, (60, 60, 60))
    return img


def hollow(house=HOUSE):
    img, mask = _base(house)
    _outline(img, mask, INK, 2)
    _openings(img, house, INK, 2)
    _labels(img, house, INK)
    return img


def hollow_furnished(house=HOUSE):
    img = hollow(house)
    _furniture(img, (60, 60, 60))
    return img


def hatched(house=HOUSE):
    img, mask = _base(house)
    lines = np.zeros_like(mask)
    for k in range(-mask.shape[0], mask.shape[1], 9):
        cv2.line(lines, (k, mask.shape[0]), (k + mask.shape[0], 0), 255, 1)
    img[(lines > 0) & (mask > 0)] = INK
    _outline(img, mask, INK, 2)
    _openings(img, house, INK, 2)
    _labels(img, house, INK)
    return img


def grey_walls(house=HOUSE):
    img, mask = _base(house)
    img[mask > 0] = (185, 185, 185)
    _outline(img, mask, (90, 90, 90), 1)
    _openings(img, house, (90, 90, 90), 1)
    _labels(img, house, INK)
    return img


def tinted(house=HOUSE):
    """Mid-grey walls without any outline."""
    img, mask = _base(house)
    img[mask > 0] = (190, 190, 190)
    _openings(img, house, (120, 120, 120), 1)
    _labels(img, house, INK)
    _furniture(img, (120, 120, 120))
    return img


def coloured_rooms(house=HOUSE):
    img, mask = _base(house)
    tints = [(205, 225, 245), (215, 240, 215), (240, 220, 205), (200, 235, 240), (225, 210, 235), (240, 235, 200)]
    for tint, (x0, y0, x1, y1) in zip(tints, house.rooms.values()):
        cv2.rectangle(img, _px((x0, y0)), _px((x1, y1)), tint, -1)
    img[mask > 0] = (60, 50, 45)
    _openings(img, house, (60, 50, 45), 2)
    _labels(img, house, INK)
    _furniture(img, (120, 110, 100))
    return img


def blueprint(house=HOUSE):
    img, mask = _base(house, (120, 60, 20))
    white = (245, 245, 245)
    img[mask > 0] = white
    _openings(img, house, white, 2)
    _labels(img, house, white)
    return img


def low_resolution(house=HOUSE):
    img = furnished(house)
    return cv2.resize(img, None, fx=0.45, fy=0.45, interpolation=cv2.INTER_AREA)


def scan(house=HOUSE):
    """Slightly rotated, grey paper, uneven light, noise and JPEG artefacts."""
    img = furnished(house)
    h, w = img.shape[:2]
    m = cv2.getRotationMatrix2D((w / 2, h / 2), 1.6, 1.0)
    img = cv2.warpAffine(img, m, (w, h), borderValue=(255, 255, 255)).astype(np.float32)
    img *= np.linspace(0.80, 0.97, w, dtype=np.float32)[None, :, None]
    rng = np.random.default_rng(7)
    img = np.clip(img + rng.normal(0, 9, (h, w, 1)), 0, 255).astype(np.uint8)
    img = cv2.GaussianBlur(img, (3, 3), 0)
    return cv2.imdecode(cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 45])[1], cv2.IMREAD_COLOR)


def no_swings(house=HOUSE):
    """Doors shown as plain gaps, with no leaf or arc."""
    img, mask = _base(house)
    img[mask > 0] = INK
    _openings(img, house, INK, 2, arcs=False)
    _labels(img, house, INK)
    return img


STYLES: Dict[str, Callable[..., np.ndarray]] = {
    f.__name__: f
    for f in (
        solid, furnished, no_swings, hollow, hollow_furnished, hatched, grey_walls, tinted,
        coloured_rooms, blueprint, low_resolution, scan,
    )
}


def _wall_rings(house: House):
    """Wall outlines in metres, cut by the openings, as an architect's CAD file holds them."""
    from shapely.geometry import box
    from shapely.ops import unary_union

    walls = unary_union([
        box(min(w.a[0], w.b[0]) - w.thickness / 2, min(w.a[1], w.b[1]) - w.thickness / 2,
            max(w.a[0], w.b[0]) + w.thickness / 2, max(w.a[1], w.b[1]) + w.thickness / 2)
        for w in house.walls
    ])
    cuts = [
        box(o.centre[0] - o.width / 2, o.centre[1] - 0.2, o.centre[0] + o.width / 2, o.centre[1] + 0.2)
        if o.horizontal
        else box(o.centre[0] - 0.2, o.centre[1] - o.width / 2, o.centre[0] + 0.2, o.centre[1] + o.width / 2)
        for o in house.openings
    ]
    shape = walls.difference(unary_union(cuts))
    return [ring for p in getattr(shape, "geoms", [shape]) for ring in (p.exterior, *p.interiors)]


def _opening_lines(house: House):
    """Glazing lines, door leaves and swing arcs (as points) in metres."""
    for o in house.openings:
        cx, cy = o.centre
        r = o.width / 2
        if o.kind == "window":
            for off in (-0.11, 0.0, 0.11):
                yield [(cx - r, cy + off), (cx + r, cy + off)] if o.horizontal else [(cx + off, cy - r), (cx + off, cy + r)]
            continue
        end, side = o.swing
        hinge = (cx + end * r, cy) if o.horizontal else (cx, cy + end * r)
        a0 = math.pi * (end > 0) if o.horizontal else -math.pi / 2 * end
        a1 = math.pi / 2 * side if o.horizontal else math.pi * (side < 0)
        turn = (a1 - a0 + math.pi) % (2 * math.pi) - math.pi
        yield [hinge, (hinge[0] + o.width * math.cos(a1), hinge[1] + o.width * math.sin(a1))]
        yield [
            (hinge[0] + o.width * math.cos(a0 + turn * k / 24), hinge[1] + o.width * math.sin(a0 + turn * k / 24))
            for k in range(25)
        ]


def write_dxf(path, house: House = HOUSE) -> None:
    """Double-line walls in millimetres, everything on layer 0 as in many exported files."""
    import ezdxf

    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    mm = lambda p: (p[0] * 1000, -p[1] * 1000)  # noqa: E731
    for ring in _wall_rings(house):
        msp.add_lwpolyline([mm(p) for p in ring.coords[:-1]], close=True)
    for line in _opening_lines(house):
        msp.add_lwpolyline([mm(p) for p in line])
    for name, (x0, y0, x1, y1) in house.rooms.items():
        msp.add_text(name, dxfattribs={"insert": mm(((x0 + x1) / 2, (y0 + y1) / 2)), "height": 200})
    doc.saveas(str(path))


def write_pdf(path, house: House = HOUSE) -> None:
    """A vector PDF at 1:75 with hollow walls and real text."""
    import fitz

    k = 72 / 0.0254 / 75
    doc = fitz.open()
    page = doc.new_page(width=(house.size[0] + 3) * k, height=(house.size[1] + 3) * k)
    pt = lambda p: fitz.Point((p[0] + 1.5) * k, (p[1] + 1.5) * k)  # noqa: E731
    shape = page.new_shape()
    for line in [list(r.coords) for r in _wall_rings(house)] + list(_opening_lines(house)):
        shape.draw_polyline([pt(p) for p in line])
        shape.finish(width=0.7, color=(0.1, 0.1, 0.1), closePath=False)
    shape.commit()
    for name, (x0, y0, x1, y1) in house.rooms.items():
        c = pt(((x0 + x1) / 2, (y0 + y1) / 2))
        for text, dy in ((name, 0), (f"{x1 - x0:.1f}m x {y1 - y0:.1f}m", 10)):
            page.insert_text(fitz.Point(c.x - 2.4 * len(text), c.y + dy), text, fontsize=8)
    doc.save(str(path))
