"""
Drawing sheets for printing: floor plans with dimension chains, elevations and schedules, each at
a standard scale with a title block. All positions on the paper are in millimetres.
"""
import math
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import fitz  # PyMuPDF
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

from app.geometry.elevations import elevation
from app.geometry.mesh import filled_outline, polygons
from app.geometry.plan_symbols import opening_frame, storey_symbols
from app.geometry.quantities import door_type
from app.schemas.iar import IARModel
from app.schemas.project import TitleBlock

MM = 72 / 25.4
PAPERS = {"A4": (297.0, 210.0), "A3": (420.0, 297.0), "A2": (594.0, 420.0), "A1": (841.0, 594.0)}
SCALES = (20, 25, 50, 75, 100, 125, 150, 200, 250, 500, 1000, 2000)
BORDER, TITLE_H = 10.0, 26.0
INK, GREY, LIGHT = (0.08, 0.09, 0.11), (0.42, 0.45, 0.5), (0.8, 0.82, 0.85)
FILLS = {
    "wall": (1.0, 1.0, 1.0), "slab": (0.86, 0.87, 0.88), "roof": (0.9, 0.91, 0.93), "door": (0.94, 0.92, 0.89),
    "glass": (0.86, 0.93, 0.97), "frame": (0.7, 0.72, 0.74), "railing": (0.35, 0.37, 0.4), "column": (0.95, 0.95, 0.96),
}
Pt = Tuple[float, float]


def format_length(metres: float, units: str) -> str:
    if units == "centimeters":
        return f"{metres * 100:.0f}"
    if units == "feet":
        halves = round(metres / 0.0254 * 2)
        feet, rest = divmod(halves, 24)
        return f"{feet}'-{rest // 2}{'½' if rest % 2 else ''}\""
    return f"{metres:.2f}"


def format_area(sqm: float, units: str) -> str:
    return f"{sqm / 0.09290304:.0f} sq ft" if units == "feet" else f"{sqm:.1f} m²"


UNIT_NOTE = {"meters": "Dimensions in metres", "centimeters": "Dimensions in centimetres", "feet": "Dimensions in feet and inches"}


class _Sheets:
    def __init__(self, paper: str) -> None:
        self.doc = fitz.open()
        self.w, self.h = PAPERS[paper]
        # The CJK font covers names in other scripts, which would print as "?" otherwise
        self.fonts = {"reg": fitz.Font("helv"), "bold": fitz.Font("hebo"), "any": fitz.Font("cjk")}
        self.titles: List[Tuple[str, str]] = []

    @property
    def area(self) -> Tuple[float, float, float, float]:
        """The part of the sheet that is free for drawings."""
        return BORDER + 5, BORDER + 5, self.w - BORDER - 5, self.h - BORDER - TITLE_H - 4

    def new(self, title: str, scale: str) -> None:
        self.page = self.doc.new_page(width=self.w * MM, height=self.h * MM)
        self.titles.append((title, scale))

    def _font(self, text: str, bold: bool) -> fitz.Font:
        return self.fonts["bold" if bold else "reg"] if all(ord(ch) < 256 for ch in text) else self.fonts["any"]

    def text_width(self, text: str, size: float, bold: bool = False) -> float:
        return self._font(text, bold).text_length(text, fontsize=size * MM) / MM

    def fit(self, text: str, size: float, width: float, bold: bool = False) -> str:
        while text and self.text_width(text, size, bold) > width:
            text = text[:-2].rstrip() + "…" if len(text) > 2 else ""
        return text

    def text(
        self, x: float, y: float, text: str, size: float = 2.5, bold: bool = False, color=INK, align: str = "left", upright: bool = False,
    ) -> None:
        """`size` is the font size in mm; (x, y) lies on the base line. Upright text reads from the right side of the sheet."""
        if not text:
            return
        shift = {"left": 0.0, "center": 0.5, "right": 1.0}[align] * self.text_width(text, size, bold)
        writer = fitz.TextWriter(self.page.rect, color=color)
        at = fitz.Point(x * MM, y * MM)
        writer.append((at.x - shift * MM, at.y), text, font=self._font(text, bold), fontsize=size * MM)
        writer.write_text(self.page, morph=(at, fitz.Matrix(90)) if upright else None)

    def line(self, points: Sequence[Pt], width: float = 0.18, color=INK, dashes: Optional[str] = None) -> None:
        self.page.draw_polyline([(x * MM, y * MM) for x, y in points], color=color, width=width * MM, dashes=dashes, lineCap=1, lineJoin=1)

    def fill(self, shapes: Sequence[Any], fill, color=None, width: float = 0.18, to=lambda p: p) -> None:
        shape = self.page.new_shape()
        drawn = False
        for poly in shapes:
            for ring in (poly.exterior, *poly.interiors):
                shape.draw_polyline([(x * MM, y * MM) for x, y in (to(p) for p in ring.coords)])
                drawn = True
        if drawn:
            shape.finish(fill=fill, color=color, width=width * MM, even_odd=True, closePath=True, lineJoin=1)
            shape.commit()

    def box(self, x0: float, y0: float, x1: float, y1: float, width: float = 0.18, color=INK, fill=None) -> None:
        self.page.draw_rect(fitz.Rect(x0 * MM, y0 * MM, x1 * MM, y1 * MM), color=color, width=width * MM, fill=fill)

    def table(self, x: float, y: float, headers: List[str], rows: List[List[str]], widths: List[float], bottom: float) -> int:
        """Draws as many rows as fit above `bottom` and returns their number."""
        height, size = 5.2, 2.5
        total = sum(widths)

        def row(cells: List[str], top: float, bold: bool) -> None:
            left = x
            for name, cell, w in zip(headers, cells, widths):
                cell, words = self.fit(cell, size, w - 2, bold), name in ("Room", "Mark", "Type")
                self.text(left + 1 if words else left + w - 1, top + height - 1.6, cell, size, bold, INK, "left" if words else "right")
                left += w
            self.line([(x, top + height), (x + total, top + height)], 0.13 if not bold else 0.3, LIGHT if not bold else INK)

        row(headers, y, True)
        count = max(0, min(len(rows), int((bottom - y - height) / height)))
        for n in range(count):
            row(rows[n], y + height * (n + 1), False)
        return count

    def title_blocks(self, project: str, block: TitleBlock, units: str, estimated: bool) -> None:
        total = len(self.titles)
        for n, (page, (title, scale)) in enumerate(zip(self.doc, self.titles), 1):
            self.page = page
            x0, x1, y1 = BORDER, self.w - BORDER, self.h - BORDER
            y0 = y1 - TITLE_H
            self.box(BORDER, BORDER, x1, y1, 0.5)
            self.line([(x0, y0), (x1, y0)], 0.5)
            inner = x1 - x0
            # project | drawing | who and when | number
            stops = [x0, x0 + inner * 0.34, x0 + inner * 0.62, x0 + inner * 0.86, x1]
            for x in stops[1:-1]:
                self.line([(x, y0), (x, y1)], 0.25)

            def cell(k: int, row: float, label: str, value: str, size: float = 2.6, bold: bool = False) -> None:
                left, width = stops[k] + 2, stops[k + 1] - stops[k] - 4
                self.text(left, y0 + row, label, 1.8, color=GREY)
                self.text(left, y0 + row + size + 0.9, self.fit(value, size, width, bold), size, bold)

            cell(0, 4, "PROJECT", project, 4.2, True)
            cell(0, 13, "CLIENT", block.client or "–")
            cell(0, 19.5, "ADDRESS", block.address or "–")
            cell(1, 4, "DRAWING", title, 3.6, True)
            cell(1, 13, "SCALE", f"{scale} on this paper size" if scale.startswith("1:") else scale)
            cell(1, 19.5, "UNITS", UNIT_NOTE[units])
            cell(2, 4, "DATE", date.today().isoformat())
            cell(2, 11.5, "DRAWN BY", block.drawn_by or "–")
            cell(2, 19, "REVISION", block.revision or "–")
            cell(3, 4, "SHEET", f"{n} / {total}", 5.0, True)
            cell(3, 15, "DRAWING NO.", f"{block.number}-{n:02d}" if block.number else f"A-{n:02d}", 3.2)
            note = "Check all sizes on site. Not a construction document."
            if estimated:
                note = "SCALE ESTIMATED: sizes are approximate until the plan is calibrated. " + note
            self.text(x1 - 1.5, y0 - 1.5, note, 2.0, estimated, (0.7, 0.3, 0.05) if estimated else GREY, "right")

    def scale_bar(self, x: float, y: float, scale: int, units: str) -> None:
        per = 0.3048 if units == "feet" else 1.0
        step = next((s for s in (1, 2, 5, 10, 20, 50, 100) if s * per * 1000 / scale >= 8), 100)
        w = step * per * 1000 / scale
        for k in range(4):
            self.box(x + k * w, y, x + (k + 1) * w, y + 1.4, 0.13, INK, INK if k % 2 == 0 else (1, 1, 1))
        for k in range(5):
            self.text(x + k * w, y + 4, f"{k * step}", 2.0, align="center")
        self.text(x + 4 * w + 3, y + 4, "ft" if units == "feet" else "m", 2.0)


def pick_scale(width: float, height: float, room_w: float, room_h: float) -> int:
    """The largest standard scale at which width x height metres fit into the space (mm)."""
    return next((s for s in SCALES if width * 1000 / s <= room_w and height * 1000 / s <= room_h), SCALES[-1])


def opening_marks(iar: IARModel) -> Tuple[Dict[Tuple[int, str], str], List[List[Any]], List[List[Any]]]:
    """Marks such as D1 or W2 for every size and type of door and window, and the two schedules."""
    groups: Dict[str, Dict[Tuple, List[Tuple[int, str]]]] = {"D": {}, "W": {}}
    for floor in range(iar.config.num_floors):
        walls = {w.id for w in iar.storey("walls", floor)}
        for d in iar.storey("doors", floor):
            if d.wall_id in walls:
                groups["D"].setdefault((door_type(d), round(d.width, 2), round(d.height, 2)), []).append((floor, d.id))
        for w in iar.storey("windows", floor):
            if w.wall_id in walls:
                key = (f"{w.style.capitalize()} window", round(w.width, 2), round(w.height, 2), round(w.sill_height, 2))
                groups["W"].setdefault(key, []).append((floor, w.id))
    marks, tables = {}, {"D": [], "W": []}
    for letter, found in groups.items():
        for n, key in enumerate(sorted(found), 1):
            mark = f"{letter}{n}"
            tables[letter].append([mark, *key, found[key]])
            marks.update({place: mark for place in found[key]})
    return marks, tables["D"], tables["W"]


def facade_stops(iar: IARModel, floor: int, side: str) -> Tuple[List[float], List[float]]:
    """
    Where to dimension a side of the plan: all corners and openings, and the corners alone.
    Sides: "top" and "bottom" give x positions, "left" and "right" give y positions.
    """
    plan = storey_symbols(iar, floor)
    walls = [w for w in plan["walls"].values() if w.kind == "wall"]
    strips = {w.id: LineString([w.start, w.end]).buffer(w.thickness / 2, cap_style=3, join_style=2) for w in walls}
    outline = filled_outline(list(strips.values()))
    if outline.is_empty:
        return [], []
    axis = 0 if side in ("top", "bottom") else 1
    out = {"top": (0, -1), "bottom": (0, 1), "left": (-1, 0), "right": (1, 0)}[side]
    x0, y0, x1, y1 = outline.bounds
    far = max(x1 - x0, y1 - y0) + 1

    def visible(p: Pt) -> bool:
        """Nothing of the building stands between this point and the dimension line."""
        a = (p[0] + out[0] * 0.02, p[1] + out[1] * 0.02)
        return LineString([a, (p[0] + out[0] * far, p[1] + out[1] * far)]).intersection(outline).length < 0.01

    corners: List[float] = [outline.bounds[axis], outline.bounds[axis + 2]]
    for part in polygons(outline):
        ring = list(part.simplify(0.01).exterior.coords)
        for p, q in zip(ring, ring[1:]):
            if abs(p[1 - axis] - q[1 - axis]) < 0.02 and abs(p[axis] - q[axis]) > 0.05:
                if visible(((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)):
                    corners += [p[axis], q[axis]]
    openings: List[float] = []
    for op in [*plan["doors"], *plan["windows"]]:
        w = plan["walls"][op.wall_id]
        if w.kind != "wall" or abs(w.start[1 - axis] - w.end[1 - axis]) > 0.05:
            continue
        c, _, _ = opening_frame(w, op)
        if visible((c[0] + out[0] * w.thickness / 2, c[1] + out[1] * w.thickness / 2)):
            openings += [c[axis] - op.width / 2, c[axis] + op.width / 2]

    def tidy(values: List[float], keep: Sequence[float] = ()) -> List[float]:
        result = sorted(keep)
        for v in sorted(values):
            if all(abs(v - r) > 0.03 for r in result):
                result = sorted([*result, v])
        return result

    main = tidy(corners, (corners[0], corners[1]))
    return tidy(openings, main), main


class _Plan:
    def __init__(self, sheets: _Sheets, iar: IARModel, floor: int, marks: Dict[Tuple[int, str], str], net: Dict[str, float]) -> None:
        self.s, self.iar, self.floor = sheets, iar, floor
        self.units = iar.config.units
        self.plan = storey_symbols(iar, floor)
        shapes = self.plan["wall_polys"] + self.plan["column_polys"] + [LineString(p) for _, p in self.plan["lines"] if len(p) > 1]
        self.bounds = unary_union(shapes).bounds
        walls = [w for w in self.plan["walls"].values() if w.kind == "wall"]
        self.solid = unary_union([Polygon()] + [LineString([w.start, w.end]).buffer(w.thickness / 2, cap_style=3, join_style=2) for w in walls])
        self.marks, self.net = marks, net

    def draw(self, scale: int, ox: float, oy: float) -> None:
        """(ox, oy) is where the plan's upper left corner goes, in mm."""
        s, k = self.s, 1000 / scale
        x0, y0, _, _ = self.bounds

        def to(p: Pt) -> Pt:
            return ox + (p[0] - x0) * k, oy + (p[1] - y0) * k

        s.fill(self.plan["wall_polys"], (0.25, 0.27, 0.31), INK, 0.25, to)
        s.fill(self.plan["column_polys"], (0.25, 0.27, 0.31), INK, 0.25, to)
        styles = {"door": (0.3, INK), "swing": (0.13, GREY), "window": (0.18, INK), "stair": (0.15, GREY), "railing": (0.18, INK), "hidden": (0.13, GREY)}
        for layer, points in self.plan["lines"]:
            width, colour = styles[layer]
            s.line([to(p) for p in points], width, colour, "[4 3] 0" if layer == "hidden" else None)

        big = scale <= 100
        name_size, small = (3.0, 2.3) if big else (2.4, 1.9)
        for r, spot in self.plan["rooms"]:
            x, y = to(spot)
            clear = max(polygons(Polygon(r.polygon).buffer(0).difference(self.solid)) or [Polygon()], key=lambda p: p.area)
            # The free width at the height of the label, and its middle
            row = LineString([(self.bounds[0] - 1, spot[1]), (self.bounds[2] + 1, spot[1])]).intersection(clear)
            free = [g for g in getattr(row, "geoms", [row]) if not g.is_empty and g.length > 0.05]
            if not free:
                continue
            here = min(free, key=lambda g: g.distance(Point(spot)))
            left, right = here.bounds[0], here.bounds[2]
            lines = [(r.name, name_size, True, INK), (format_area(self.net.get(r.id, r.area_sqm), self.units), small, False, INK)]
            bx0, by0, bx1, by1 = clear.bounds
            if clear.area > 0.97 * (bx1 - bx0) * (by1 - by0):
                lines.append((f"{format_length(bx1 - bx0, self.units)} × {format_length(by1 - by0, self.units)}", small, False, GREY))
            room_w, room_h = (right - left) * k - 1, (by1 - by0) * k
            if s.text_width(r.name, name_size, True) > room_w:
                lines[0] = (r.name, 1.8, True, INK)
            # Leave out what does not fit into a small room; the schedule lists every room
            while lines and (len(lines) * 3.4 > room_h or max(s.text_width(t, z, b) for t, z, b, _ in lines) > room_w):
                lines.pop()
            if lines:
                half = max(s.text_width(t, z, b) for t, z, b, _ in lines) / 2 + 0.5
                x = min(max(x, to((left, 0))[0] + half), to((right, 0))[0] - half)
            top = y - (len(lines) - 1) * 1.7 + 1
            for n, (t, z, bold, colour) in enumerate(lines):
                s.text(x, top + n * 3.4, t, z, bold, colour, "center")

        radius = 2.1 if big else 1.7
        middle = Point((self.bounds[0] + self.bounds[2]) / 2, (self.bounds[1] + self.bounds[3]) / 2)
        taken: List[Pt] = []
        for op in [*self.plan["doors"], *self.plan["windows"]]:
            mark = self.marks.get((self.floor, op.id))
            if not mark:
                continue
            wall = self.plan["walls"][op.wall_id]
            c, d, n = opening_frame(wall, op)
            window = mark.startswith("W")
            # Windows are marked on the inside; doors on the side without the swing
            sign = 1 if n[0] * (middle.x - c[0]) + n[1] * (middle.y - c[1]) > 0 else -1
            if not window and op.swing_direction not in ("sliding", "double"):
                sign = -1 if op.swing_direction.endswith("out") else 1
            x, y = to(c)
            off = wall.thickness / 2 * k + radius + 0.6
            # A mark that would cover another one goes to the other side or along the wall
            step = 2 * radius + 0.4
            spots = [(x + n[0] * off * a + d[0] * b, y + n[1] * off * a + d[1] * b) for b in (0, step, -step) for a in (sign, -sign)]
            x, y = next((p for p in spots if all(math.dist(p, q) >= step for q in taken)), spots[0])
            taken.append((x, y))
            s.page.draw_circle((x * MM, y * MM), radius * MM, color=INK, fill=(1, 1, 1), width=0.13 * MM)
            s.text(x, y + 0.65, mark, 1.9 if big else 1.6, align="center")

        self._dimensions(to, k)

    def _dimensions(self, to: Any, k: float) -> None:
        x0, y0, x1, y1 = self.bounds
        for side in ("bottom", "left", "top", "right"):
            full, main = facade_stops(self.iar, self.floor, side)
            if len(main) < 2:
                continue
            chains = [full, main, [main[0], main[-1]]]
            chains = [c for n, c in enumerate(chains) if n == 0 or c != chains[n - 1]]
            if side in ("top", "right"):
                # The far sides only need what differs from the near ones
                other = facade_stops(self.iar, self.floor, {"top": "bottom", "right": "left"}[side])[0]
                chains = [c for c in chains[:1] if c != other and len(c) > 2]
            for n, chain in enumerate(chains):
                off = 8 + 7 * n
                level = {"bottom": to((0, y1))[1] + off, "top": to((0, y0))[1] - off, "left": to((x0, 0))[0] - off, "right": to((x1, 0))[0] + off}[side]
                self._chain(chain, side in ("left", "right"), level, to, k, side)

    def _chain(self, stops: List[float], upright: bool, level: float, to: Any, k: float, side: str) -> None:
        s = self.s
        at = [to((0, v))[1] if upright else to((v, 0))[0] for v in stops]

        def place(along: float, across: float) -> Pt:
            return (level + across, along) if upright else (along, level + across)

        s.line([place(at[0] - 1.5, 0), place(at[-1] + 1.5, 0)], 0.13)
        inward = {"bottom": -1, "right": -1, "top": 1, "left": 1}[side]
        for a in at:
            s.line([place(a, 3.0 * inward), place(a, -1.2 * inward)], 0.1, GREY)
            s.line([place(a - 0.9, 0.9 if not upright else -0.9), place(a + 0.9, -0.9 if not upright else 0.9)], 0.3)
        size, raised = 2.1, False
        for a, b, va, vb in zip(at, at[1:], stops, stops[1:]):
            label = format_length(vb - va, self.units)
            narrow = s.text_width(label, size) > b - a - 0.8
            # Numbers of narrow parts take turns above and below the line
            raised = narrow and not raised
            across = (3.0 if raised else 0.9) if not narrow or raised else -2.4
            middle = (a + b) / 2
            if upright:
                s.text(level - across, middle, label, size, align="center", upright=True)
            else:
                s.text(middle, level - across, label, size, align="center")


SIDE_NAMES = {"front": "Front", "right": "Right side", "back": "Back", "left": "Left side"}


def _elevations(s: _Sheets, iar: IARModel, scene: Dict[str, Any]) -> None:
    views = {side: elevation(scene, side, iar.config.railing_height) for side in SIDE_NAMES}
    boxes = {side: unary_union([p for _, p in parts]).bounds for side, parts in views.items() if parts}
    if not boxes:
        return
    ax0, ay0, ax1, ay1 = s.area
    cell_w, cell_h = (ax1 - ax0) / 2, (ay1 - ay0) / 2
    wide = max(b[2] - b[0] for b in boxes.values())
    high = max(b[3] - min(0.0, b[1]) for b in boxes.values())
    scale = pick_scale(wide, high, cell_w - 44, cell_h - 22)
    s.new("Elevations", f"1:{scale}")
    k, units = 1000 / scale, iar.config.units
    levels = [(st["base"], f"Floor {st['floor'] + 1}") for st in scene["storeys"]]
    for n, (side, (u0, v0, u1, v1)) in enumerate(boxes.items()):
        left = ax0 + (n % 2) * cell_w
        ground = ay0 + (n // 2) * cell_h + cell_h - 14
        ox = left + (cell_w - 26 - (u1 - u0) * k) / 2 - u0 * k

        def to(p: Pt) -> Pt:
            return ox + p[0] * k, ground - p[1] * k

        for kind, poly in views[side]:
            s.fill([poly], FILLS[kind], INK, 0.09 if kind in ("railing", "frame") else 0.15, to)
        s.line([(to((u0, 0))[0] - 6, ground - v0 * k), (to((u1, 0))[0] + 6, ground - v0 * k)], 0.6)
        x = to((u1, 0))[0] + 5
        marks = [*levels, (v1, "Top")]
        last = math.inf
        for level, name in marks:
            y = ground - level * k
            s.line([(x, y), (x + 5, y)], 0.13)
            s.fill([Polygon([(x + 1.2, y), (x + 0.2, y - 1.5), (x + 2.2, y - 1.5)])], INK)
            if last - y > 4.5:
                sign = "±" if abs(level) < 0.005 else "+" if level > 0 else "−"
                s.text(x + 5.6, y - 0.4, f"{sign}{format_length(abs(level), units)}", 2.1)
                s.text(x + 5.6, y + 2.0, name, 1.7, color=GREY)
                last = y
        s.text(left + (cell_w - 26) / 2, ground + 9, SIDE_NAMES[side], 3.2, True, align="center")
    s.text(ax0, ay0 + 1, "Front is the side at the bottom of the plan. Levels are measured from the finished ground floor.", 2.0, color=GREY)


def _schedules(s: _Sheets, iar: IARModel, q: Dict[str, Any], doors: List[List[Any]], windows: List[List[Any]]) -> None:
    units = iar.config.units

    def length(v: float) -> str:
        return format_length(v, units)

    def floors(places: List[Tuple[int, str]]) -> str:
        return ", ".join(str(f + 1) for f in sorted({f for f, _ in places}))

    tables = [
        ("Rooms", ["Room", "Floor", "Net area", "Perimeter", "Ceiling"], [
            [r["name"], str(r["floor"] + 1), format_area(r["area_sqm"], units), length(r["perimeter_m"]),
             "open" if r["outdoor"] else length(iar.config.storey_ceiling(r["floor"]))] for r in q["rooms"]
        ], [0.36, 0.1, 0.2, 0.18, 0.16]),
        ("Doors", ["Mark", "Type", "Width", "Height", "Count", "Floors"], [
            [m, kind, length(w), length(h), str(len(p)), floors(p)] for m, kind, w, h, p in doors
        ], [0.12, 0.34, 0.15, 0.15, 0.11, 0.13]),
        ("Windows", ["Mark", "Type", "Width", "Height", "Sill", "Count", "Floors"], [
            [m, kind, length(w), length(h), length(sill), str(len(p)), floors(p)] for m, kind, w, h, sill, p in windows
        ], [0.12, 0.28, 0.13, 0.13, 0.12, 0.1, 0.12]),
    ]
    ax0, ay0, ax1, ay1 = s.area
    columns = 2 if s.w >= 400 else 1
    gap = 12.0
    width = (ax1 - ax0 - gap * (columns - 1)) / columns
    column, y = -1, math.inf
    for title, headers, rows, shares in tables:
        done = 0
        while done < len(rows):
            if y + 22 > ay1:
                column += 1
                if column % columns == 0:
                    s.new("Schedules", "not to scale")
                y = ay0
            x = ax0 + (column % columns) * (width + gap)
            s.text(x, y + 4, title if not done else f"{title} (continued)", 3.6, True)
            count = s.table(x, y + 6, headers, rows[done:], [width * p for p in shares], ay1)
            done += max(1, count)
            y += 6 + 5.2 * (count + 1) + 9


def export_sheets(
    project: str, iar: IARModel, scene: Dict[str, Any], q: Dict[str, Any], block: TitleBlock, out_path: Path, paper: str = "A3"
) -> Path:
    s = _Sheets(paper)
    cfg = iar.config
    marks, doors, windows = opening_marks(iar)
    ax0, ay0, ax1, ay1 = s.area
    own = [f for f in range(cfg.num_floors) if iar.has_own_layout(f)]
    plans = [_Plan(s, iar, f, marks, {r["room_id"]: r["area_sqm"] for r in q["rooms"]}) for f in own if storey_symbols(iar, f)["wall_polys"]]
    # Space for the dimension chains on the left and below, one chain on the other sides, and the scale bar
    room_w, room_h = ax1 - ax0 - 26 - 12, ay1 - ay0 - 12 - 34
    if plans:
        # All floors at the same scale, so the sheets can be laid on top of each other
        scale = max(pick_scale(p.bounds[2] - p.bounds[0], p.bounds[3] - p.bounds[1], room_w, room_h) for p in plans)
        for p in plans:
            repeats = [str(f + 1) for f in range(cfg.num_floors) if f not in own] if p.floor == 0 else []
            title = "Floor plan" if cfg.num_floors == 1 else f"Floor {p.floor + 1} plan"
            s.new(title + (f" (also floor {', '.join(repeats)})" if repeats else ""), f"1:{scale}")
            w, h = (p.bounds[2] - p.bounds[0]) * 1000 / scale, (p.bounds[3] - p.bounds[1]) * 1000 / scale
            p.draw(scale, ax0 + 26 + max(0.0, (room_w - w) / 2), ay0 + 12 + max(0.0, (room_h - h) / 2))
            s.scale_bar(ax0 + 2, ay1 - 6, scale, cfg.units)
    _elevations(s, iar, scene)
    _schedules(s, iar, q, doors, windows)
    s.title_blocks(project, block, cfg.units, iar.scale.source == "estimated")
    s.doc.set_metadata({"title": f"{project} drawings", "creator": "ArchiVision"})
    s.doc.subset_fonts()
    s.doc.save(str(out_path), garbage=4, deflate=True)
    s.doc.close()
    return out_path
