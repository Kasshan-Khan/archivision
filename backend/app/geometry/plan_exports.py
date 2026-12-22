"""2D deliverables: a layered DXF drawing and a printable PDF report."""
import math
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Tuple

import ezdxf
import fitz  # PyMuPDF
from shapely.ops import unary_union

from app.geometry.plan_symbols import storey_symbols
from app.schemas.iar import IARModel


DXF_LAYERS = {
    "door": "A-DOOR", "swing": "A-DOOR", "hidden": "A-DOOR", "window": "A-WINDOW", "stair": "A-STAIR", "railing": "A-RAIL",
}


def export_dxf(iar: IARModel, out_path: Path) -> Path:
    doc = ezdxf.new("R2010", setup=True)
    doc.header["$INSUNITS"] = 6  # metres
    for name, color in (("A-WALL", 7), ("A-DOOR", 3), ("A-WINDOW", 5), ("A-ROOM", 8), ("A-STAIR", 6), ("A-TEXT", 2), ("A-RAIL", 4), ("A-COLS", 1)):
        doc.layers.add(name, color=color)
    msp = doc.modelspace()
    xs = [x for w in iar.walls for x in (w.start[0], w.end[0])]
    width = (max(xs) - min(0.0, min(xs)) if xs else 10.0) + 3.0

    for floor in range(iar.config.num_floors):
        st = storey_symbols(iar, floor)
        # Storeys are laid out side by side; plan y points down, DXF y points up
        def pt(p, ox=floor * width):
            return (p[0] + ox, -p[1])

        for poly in st["wall_polys"]:
            for ring in [poly.exterior, *poly.interiors]:
                msp.add_lwpolyline([pt(p) for p in ring.coords[:-1]], close=True, dxfattribs={"layer": "A-WALL"})
        for layer, points in st["lines"]:
            attribs = {"layer": DXF_LAYERS[layer]}
            if layer == "swing":
                continue  # drawn as true arcs below
            if len(points) == 2:
                msp.add_line(pt(points[0]), pt(points[1]), dxfattribs=attribs)
            else:
                msp.add_lwpolyline([pt(p) for p in points], dxfattribs=attribs)
        for leaf in st["leaves"]:
            hinge, opened, closed = (pt(p) for p in leaf)
            a0 = math.degrees(math.atan2(closed[1] - hinge[1], closed[0] - hinge[0]))
            a1 = math.degrees(math.atan2(opened[1] - hinge[1], opened[0] - hinge[0]))
            if (a1 - a0) % 360 > 180:
                a0, a1 = a1, a0
            msp.add_arc(hinge, math.dist(hinge, opened), a0, a1, dxfattribs={"layer": "A-DOOR"})
        for poly in st["column_polys"]:
            msp.add_lwpolyline([pt(p) for p in poly.exterior.coords[:-1]], close=True, dxfattribs={"layer": "A-COLS"})
        for r, spot in st["rooms"]:
            msp.add_lwpolyline([pt(p) for p in r.polygon], close=True, dxfattribs={"layer": "A-ROOM"})
            label = msp.add_mtext(f"{r.name}\\P{r.area_sqm:.1f} m²", dxfattribs={"layer": "A-TEXT", "char_height": 0.2})
            label.set_location(pt(spot), attachment_point=5)
    doc.saveas(out_path)
    return out_path


# --- PDF -------------------------------------------------------------------------------

INK, MUTED, RULE = (0.12, 0.15, 0.2), (0.42, 0.46, 0.52), (0.85, 0.87, 0.9)
LINE_STYLES = {"door": (MUTED, 1.0), "window": ((0.15, 0.5, 0.75), 0.7), "railing": (INK, 0.6)}
PAGE_W, PAGE_H, MARGIN = 595.0, 842.0, 48.0


class _Report:
    def __init__(self) -> None:
        self.doc = fitz.open()
        # A built-in Unicode font, so names in Hindi, Cyrillic etc. print instead of "?"
        self.fonts = {"reg": fitz.Font("cjk"), "bold": fitz.Font("hebo")}
        self.new_page()

    def new_page(self) -> None:
        self.page = self.doc.new_page(width=PAGE_W, height=PAGE_H)
        self.y = MARGIN

    def _font(self, text: str, bold: bool):
        if bold and all(ord(ch) < 256 for ch in text):
            return self.fonts["bold"]
        return self.fonts["reg"]

    def width(self, text: str, size: float, bold: bool = False) -> float:
        return self._font(text, bold).text_length(text, fontsize=size)

    def text(self, x: float, y: float, text: str, size: float = 9.5, bold: bool = False, color=INK, align: str = "left") -> None:
        w = self.width(text, size, bold)
        x -= w if align == "right" else w / 2 if align == "center" else 0
        writer = fitz.TextWriter(self.page.rect, color=color)
        writer.append((x, y), text, font=self._font(text, bold), fontsize=size)
        writer.write_text(self.page)

    def heading(self, text: str, need: float = 60) -> None:
        if self.y + need > PAGE_H - MARGIN:
            self.new_page()
        self.y += 20
        self.text(MARGIN, self.y, text, 13, bold=True)
        self.y += 10

    def table(self, headers: List[str], rows: List[List[str]], widths: List[float]) -> None:
        total = PAGE_W - 2 * MARGIN
        cols = [total * w for w in widths]

        def draw(cells: List[str], bold: bool, color) -> None:
            x = MARGIN
            for i, (cell, cw) in enumerate(zip(cells, cols)):
                while cell and self.width(cell, 9, bold) > cw - 6:
                    cell = cell[:-2] + "…" if len(cell) > 2 else ""
                self.text(x if i == 0 else x + cw - 2, self.y + 12, cell, 9, bold, color, "left" if i == 0 else "right")
                x += cw
            self.y += 17
            self.page.draw_line((MARGIN, self.y), (PAGE_W - MARGIN, self.y), color=RULE, width=0.5)

        draw(headers, True, MUTED)
        for row in rows:
            if self.y + 20 > PAGE_H - MARGIN:
                self.new_page()
                draw(headers, True, MUTED)
            draw(row, False, INK)
        self.y += 6


def _draw_plan(rep: _Report, iar: IARModel, floor: int, height: float, net_areas: Dict[str, float]) -> None:
    st = storey_symbols(iar, floor)
    if not st["wall_polys"]:
        return
    x0, y0, x1, y1 = unary_union(st["wall_polys"] + st["column_polys"]).bounds
    pad = 30.0  # room for the dimension lines
    w_avail = PAGE_W - 2 * MARGIN - 2 * pad
    s = min(w_avail / (x1 - x0), (height - 2 * pad) / (y1 - y0))
    ox = MARGIN + pad + (w_avail - (x1 - x0) * s) / 2
    oy = rep.y + pad
    page = rep.page

    def pt(p):
        return fitz.Point(ox + (p[0] - x0) * s, oy + (p[1] - y0) * s)

    shape = page.new_shape()
    for poly in [*st["wall_polys"], *st["column_polys"]]:
        for ring in [poly.exterior, *poly.interiors]:
            shape.draw_polyline([pt(p) for p in ring.coords])
    shape.finish(fill=(0.2, 0.23, 0.28), color=None, even_odd=True, closePath=True)
    shape.commit()
    for layer, points in st["lines"]:
        colour, width = LINE_STYLES.get(layer, (MUTED, 0.6))
        page.draw_polyline([pt(p) for p in points], color=colour, width=width, dashes="[2 2] 0" if layer == "hidden" else None)
    for r, spot in st["rooms"]:
        p = pt(spot)
        rep.text(p.x, p.y, r.name, 8.5, True, INK, "center")
        rep.text(p.x, p.y + 11, f"{net_areas.get(r.id, r.area_sqm):.1f} m²", 8, False, MUTED, "center")

    # Overall dimensions
    left, right, top, bottom = ox, ox + (x1 - x0) * s, oy, oy + (y1 - y0) * s
    yy, xx = bottom + 14, left - 12
    page.draw_line((left, yy), (right, yy), color=MUTED, width=0.6)
    page.draw_line((xx, top), (xx, bottom), color=MUTED, width=0.6)
    for x in (left, right):
        page.draw_line((x, yy - 3), (x, yy + 3), color=MUTED, width=0.6)
    for y in (top, bottom):
        page.draw_line((xx - 3, y), (xx + 3, y), color=MUTED, width=0.6)
    rep.text((left + right) / 2, yy + 11, f"{x1 - x0:.2f} m", 8, False, MUTED, "center")
    rep.text(xx - 5, (top + bottom) / 2, f"{y1 - y0:.2f} m", 8, False, MUTED, "right")
    rep.y = bottom + pad


def export_pdf_report(
    project_name: str, iar: IARModel, q: Dict[str, Any], currency: str, out_path: Path
) -> Path:
    rep = _Report()
    rep.text(MARGIN, rep.y + 16, project_name, 20, bold=True)
    rep.text(PAGE_W - MARGIN, rep.y + 14, date.today().isoformat(), 9, color=MUTED, align="right")
    rep.y += 34
    rep.text(
        MARGIN, rep.y,
        f"Net floor area {q['total_floor_area_sqm']:.1f} m²   ·   Footprint {q['footprint_area_sqm']:.1f} m²   ·   "
        f"{q['num_floors']} floor{'s' if q['num_floors'] > 1 else ''}   ·   {len(q['rooms'])} rooms", 10, color=MUTED,
    )
    rep.y += 16
    if q["scale_source"] == "estimated":
        rep.text(MARGIN, rep.y, "The drawing scale is estimated. All sizes and quantities are approximate until it is calibrated.", 9, color=(0.7, 0.35, 0.05))
        rep.y += 12

    independent = {f for f in range(iar.config.num_floors) if iar.has_own_layout(f)}
    for floor in range(iar.config.num_floors):
        if floor and floor not in independent:
            continue
        repeats = [f + 1 for f in range(floor + 1, iar.config.num_floors) if f not in independent] if floor == 0 else []
        title = f"Floor {floor + 1} plan" + (f" (same for floor{'s' if len(repeats) > 1 else ''} {', '.join(map(str, repeats))})" if repeats else "")
        rep.heading(title if iar.config.num_floors > 1 else "Floor plan", need=430)
        _draw_plan(rep, iar, floor, 400, {r["room_id"]: r["area_sqm"] for r in q["rooms"]})

    rep.heading("Room schedule")
    rep.table(
        ["Room", "Floor", "Net area (m²)", "Perimeter (m)", "Wall area (m²)"],
        [[r["name"], str(r["floor"] + 1), f"{r['area_sqm']:.2f}", f"{r['perimeter_m']:.2f}", f"{r['wall_area_sqm']:.2f}"] for r in q["rooms"]],
        [0.36, 0.1, 0.18, 0.18, 0.18],
    )
    if q["doors"] or q["windows"]:
        rep.heading("Door and window schedule")
        rep.table(
            ["Type", "Width (m)", "Height (m)", "Sill (m)", "Count"],
            [[d["type"], f"{d['width']:.2f}", f"{d['height']:.2f}", "–", str(d["count"])] for d in q["doors"]]
            + [[f"{d['type']} window", f"{d['width']:.2f}", f"{d['height']:.2f}", f"{d['sill_height']:.2f}", str(d["count"])] for d in q["windows"]],
            [0.32, 0.17, 0.17, 0.17, 0.17],
        )
    rep.heading("Quantities")
    priced = q["total_cost"] is not None
    headers = ["Item", "Quantity", "Unit"] + ([f"Rate ({currency})", f"Cost ({currency})"] if priced else [])
    rows = []
    for i in q["items"]:
        row = [i["label"], f"{i['quantity']:,.2f}" if i["unit"] != "pcs" else f"{i['quantity']:.0f}", i["unit"]]
        if priced:
            row += [f"{i['rate']:,.2f}" if i["rate"] else "–", f"{i['cost']:,.2f}" if i["cost"] is not None else "–"]
        rows.append(row)
    if priced:
        rows.append(["Total (priced items only)", "", "", "", f"{q['total_cost']:,.2f}"])
    rep.table(headers, rows, [0.4, 0.15, 0.09, 0.18, 0.18] if priced else [0.6, 0.25, 0.15])
    rep.text(
        MARGIN, rep.y + 10,
        "Measured from the generated model. Heights are configured assumptions. Check on site before ordering.", 8, color=MUTED,
    )
    for n, page in enumerate(rep.doc, 1):
        rep.page = page
        rep.text(PAGE_W / 2, PAGE_H - 24, f"ArchiVision   ·   {n} / {len(rep.doc)}", 8, color=MUTED, align="center")
    rep.doc.set_metadata({"title": project_name, "creator": "ArchiVision"})
    # Embed only the glyphs used, otherwise the Unicode font adds several MB
    rep.doc.subset_fonts()
    rep.doc.save(str(out_path), garbage=4, deflate=True)
    rep.doc.close()
    return out_path
