"""
Generate realistic sample architectural floor plans (PNG, Vector PDF, DXF)
for testing ArchiVision's multi-format ingestion and 3D reconstruction pipeline.
"""
from pathlib import Path
import cv2
import ezdxf
import fitz
import numpy as np

SAMPLES_DIR = Path(__file__).resolve().parent


def generate_png_2bhk():
    # 1200 x 900 crisp architectural floor plan (100 px = 1m -> 12m x 9m)
    w, h = 1200, 900
    img = np.full((h, w, 3), 255, dtype=np.uint8)

    def draw_double_wall(x1, y1, x2, y2, thick=16):
        ht = thick // 2
        if abs(y2 - y1) < 2:  # horizontal
            cv2.rectangle(img, (min(x1, x2), y1 - ht), (max(x1, x2), y1 + ht), (20, 20, 25), -1)
        else:  # vertical
            cv2.rectangle(img, (x1 - ht, min(y1, y2)), (x1 + ht, max(y1, y2)), (20, 20, 25), -1)

    # Outer perimeter: (100,100) to (1100,800) => 10m x 7m
    draw_double_wall(100, 100, 1100, 100, 18)
    draw_double_wall(1100, 100, 1100, 800, 18)
    draw_double_wall(100, 800, 1100, 800, 18)
    draw_double_wall(100, 100, 100, 800, 18)

    # Interior partitions
    draw_double_wall(550, 100, 550, 800, 14)   # Center vertical
    draw_double_wall(100, 480, 550, 480, 14)   # Left horizontal (Living / Kitchen)
    draw_double_wall(550, 450, 1100, 450, 14)  # Right horizontal (Bed 1 / Bed 2 + Bath)
    draw_double_wall(850, 450, 850, 800, 14)   # Bathroom partition

    # Cut door openings (white gaps)
    # Living -> Kitchen
    cv2.rectangle(img, (300, 470), (390, 490), (255, 255, 255), -1)
    # Living -> Bed 1
    cv2.rectangle(img, (540, 240), (560, 330), (255, 255, 255), -1)
    # Living -> Bed 2
    cv2.rectangle(img, (540, 560), (560, 650), (255, 255, 255), -1)
    # Bed 2 -> Bath
    cv2.rectangle(img, (840, 560), (860, 640), (255, 255, 255), -1)

    # Labels & Dimensions
    font = cv2.FONT_HERSHEY_SIMPLEX
    cv2.putText(img, "Living Room", (230, 290), font, 0.9, (30, 30, 35), 2, cv2.LINE_AA)
    cv2.putText(img, "4.5m x 3.8m", (245, 330), font, 0.6, (90, 90, 100), 1, cv2.LINE_AA)

    cv2.putText(img, "Kitchen", (260, 640), font, 0.9, (30, 30, 35), 2, cv2.LINE_AA)
    cv2.putText(img, "Master Bedroom", (700, 270), font, 0.9, (30, 30, 35), 2, cv2.LINE_AA)
    cv2.putText(img, "Bedroom 2", (620, 620), font, 0.85, (30, 30, 35), 2, cv2.LINE_AA)
    cv2.putText(img, "Bathroom", (905, 620), font, 0.8, (30, 30, 35), 2, cv2.LINE_AA)

    cv2.putText(img, "10.0m", (560, 65), font, 0.7, (60, 60, 70), 2, cv2.LINE_AA)
    cv2.putText(img, "7.0m", (25, 450), font, 0.7, (60, 60, 70), 2, cv2.LINE_AA)

    out = SAMPLES_DIR / "sample_2bhk_apartment.png"
    cv2.imwrite(str(out), img)
    print(f"Generated {out}")


def generate_pdf_villa():
    doc = fitz.open()
    page = doc.new_page(width=842, height=595)  # A4 Landscape
    shape = page.new_shape()

    # Outer walls (points)
    # 120..720 (600pt = 12m -> 50pt/m), 90..490 (400pt = 8m)
    walls = [
        ((120, 90), (720, 90)),
        ((720, 90), (720, 490)),
        ((720, 490), (120, 490)),
        ((120, 490), (120, 90)),
        # Interior walls
        ((420, 90), (420, 490)),
        ((120, 310), (420, 310)),
        ((420, 290), (720, 290)),
        ((580, 290), (580, 490)),
    ]
    for p1, p2 in walls:
        shape.draw_line(fitz.Point(*p1), fitz.Point(*p2))
    shape.finish(color=(0.1, 0.1, 0.12), width=6)
    shape.commit()

    labels = [
        ("Living Room", (220, 200)),
        ("Dining & Kitchen", (200, 400)),
        ("Master Bedroom", (520, 190)),
        ("Study Office", (460, 390)),
        ("Bathroom", (615, 390)),
        ("12.0m", (400, 70)),
        ("8.0m", (70, 295)),
    ]
    for text, pos in labels:
        page.insert_text(fitz.Point(*pos), text, fontsize=13, color=(0.15, 0.15, 0.2))

    out = SAMPLES_DIR / "sample_modern_villa.pdf"
    doc.save(str(out))
    doc.close()
    print(f"Generated {out}")


def generate_dxf_studio():
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 6  # Meters
    msp = doc.modelspace()

    for lname, color in [("WALLS", 7), ("DOORS", 3), ("WINDOWS", 4), ("TEXT", 2)]:
        if lname not in doc.layers:
            doc.layers.add(lname, color=color)

    # 9m x 6m studio
    wall_coords = [
        ((0, 0), (9, 0)),
        ((9, 0), (9, 6)),
        ((9, 6), (0, 6)),
        ((0, 6), (0, 0)),
        # Partitions
        ((5.5, 0), (5.5, 6)),
        ((5.5, 2.5), (9, 2.5)),
    ]
    for p1, p2 in wall_coords:
        msp.add_line(p1, p2, dxfattribs={"layer": "WALLS"})

    # Doors (90-degree swing arcs)
    msp.add_arc(center=(5.5, 4.2), radius=0.9, start_angle=90, end_angle=180, dxfattribs={"layer": "DOORS"})
    msp.add_arc(center=(7.0, 2.5), radius=0.8, start_angle=0, end_angle=90, dxfattribs={"layer": "DOORS"})
    msp.add_arc(center=(2.0, 0.0), radius=1.0, start_angle=0, end_angle=90, dxfattribs={"layer": "DOORS"})

    # Windows
    msp.add_line((1.5, 6.0), (3.5, 6.0), dxfattribs={"layer": "WINDOWS"})
    msp.add_line((6.5, 6.0), (8.0, 6.0), dxfattribs={"layer": "WINDOWS"})

    # Room labels
    msp.add_text("Living & Studio", dxfattribs={"layer": "TEXT", "height": 0.3, "insert": (1.8, 3.0)})
    msp.add_text("Kitchen", dxfattribs={"layer": "TEXT", "height": 0.3, "insert": (6.7, 4.2)})
    msp.add_text("Bathroom", dxfattribs={"layer": "TEXT", "height": 0.3, "insert": (6.6, 1.2)})

    out = SAMPLES_DIR / "sample_studio_office.dxf"
    doc.saveas(str(out))
    print(f"Generated {out}")


def generate_l_shaped_house_png():
    """L-shaped residential floor plan with swing arcs, exterior windows, and labels."""
    w, h = 1200, 1000
    img = np.full((h, w, 3), 255, dtype=np.uint8)

    def wall(x1, y1, x2, y2, t=14):
        cv2.line(img, (x1, y1), (x2, y2), (20, 20, 22), t)

    # Outer L-shape perimeter
    wall(150, 120, 1050, 120, 16)
    wall(1050, 120, 1050, 520, 16)
    wall(1050, 520, 620, 520, 16)
    wall(620, 520, 620, 880, 16)
    wall(620, 880, 150, 880, 16)
    wall(150, 880, 150, 120, 16)

    # Interior walls
    wall(620, 120, 620, 520, 12)   # Separates right wing (Bedroom/Bath) from L-Living
    wall(840, 120, 840, 520, 12)   # Bath / Bedroom
    wall(150, 520, 420, 520, 12)   # Kitchen top partial wall (creates L-shaped living/dining)

    # Windows (white wall break + 2 parallel glazing lines)
    def add_window(x1, y1, x2, y2):
        cv2.line(img, (x1, y1), (x2, y2), (255, 255, 255), 20)
        if abs(y2 - y1) < 3:
            cv2.line(img, (x1, y1 - 3), (x2, y2 - 3), (30, 30, 35), 2)
            cv2.line(img, (x1, y1 + 3), (x2, y2 + 3), (30, 30, 35), 2)
        else:
            cv2.line(img, (x1 - 3, y1), (x2 - 3, y2), (30, 30, 35), 2)
            cv2.line(img, (x1 + 3, y1), (x2 + 3, y2), (30, 30, 35), 2)

    add_window(280, 120, 460, 120)
    add_window(900, 120, 1000, 120)
    add_window(280, 880, 460, 880)

    # Doors (white break + swing arc)
    def add_door(hx, hy, radius, sa, ea, horiz=True):
        if horiz:
            cv2.rectangle(img, (hx, hy - 12), (hx + radius, hy + 12), (255, 255, 255), -1)
        else:
            cv2.rectangle(img, (hx - 12, hy), (hx + 12, hy + radius), (255, 255, 255), -1)
        cv2.ellipse(img, (hx, hy), (radius, radius), 0, sa, ea, (40, 40, 45), 2, cv2.LINE_AA)

    add_door(620, 260, 65, 0, 90, horiz=False)
    add_door(840, 260, 60, 0, 90, horiz=False)
    add_door(480, 880, 70, 180, 270, horiz=True)

    font = cv2.FONT_HERSHEY_SIMPLEX
    cv2.putText(img, "Living Room", (300, 340), font, 0.9, (25, 25, 30), 2, cv2.LINE_AA)
    cv2.putText(img, "Kitchen", (240, 710), font, 0.85, (25, 25, 30), 2, cv2.LINE_AA)
    cv2.putText(img, "Bedroom", (670, 320), font, 0.8, (25, 25, 30), 2, cv2.LINE_AA)
    cv2.putText(img, "Bathroom", (880, 320), font, 0.75, (25, 25, 30), 2, cv2.LINE_AA)

    out = SAMPLES_DIR / "sample_l_shaped_house.png"
    cv2.imwrite(str(out), img)
    print(f"Generated {out}")


def generate_irregular_angled_home_png():
    """Irregular chamfered/diagonal-wall house with multiple rooms, doors, windows & dimensions."""
    w, h = 1200, 1000
    img = np.full((h, w, 3), 255, dtype=np.uint8)

    def wall(x1, y1, x2, y2, t=14):
        cv2.line(img, (x1, y1), (x2, y2), (20, 20, 22), t)

    # Outer polygon with 45-degree chamfered corner
    wall(160, 160, 820, 160, 16)
    wall(820, 160, 1040, 380, 16)   # 45-deg diagonal wall
    wall(1040, 380, 1040, 840, 16)
    wall(1040, 840, 160, 840, 16)
    wall(160, 840, 160, 160, 16)

    # Interior partitions
    wall(580, 160, 580, 840, 12)
    wall(160, 500, 580, 500, 12)
    wall(580, 540, 1040, 540, 12)

    # Windows
    for x1, y1, x2, y2 in [(280, 160, 440, 160), (740, 840, 900, 840)]:
        cv2.line(img, (x1, y1), (x2, y2), (255, 255, 255), 20)
        cv2.line(img, (x1, y1 - 3), (x2, y2 - 3), (30, 30, 35), 2)
        cv2.line(img, (x1, y1 + 3), (x2, y2 + 3), (30, 30, 35), 2)

    # Doors
    cv2.rectangle(img, (570, 280), (590, 355), (255, 255, 255), -1)
    cv2.ellipse(img, (580, 280), (65, 65), 0, 0, 90, (40, 40, 45), 2)
    cv2.rectangle(img, (320, 490), (395, 510), (255, 255, 255), -1)
    cv2.ellipse(img, (320, 500), (65, 65), 0, 270, 360, (40, 40, 45), 2)
    cv2.rectangle(img, (750, 530), (820, 550), (255, 255, 255), -1)
    cv2.ellipse(img, (750, 540), (65, 65), 0, 270, 360, (40, 40, 45), 2)

    font = cv2.FONT_HERSHEY_SIMPLEX
    cv2.putText(img, "Living Room", (260, 320), font, 0.85, (25, 25, 30), 2, cv2.LINE_AA)
    cv2.putText(img, "4.5m x 3.6m", (270, 355), font, 0.55, (70, 70, 80), 1, cv2.LINE_AA)
    cv2.putText(img, "Kitchen", (290, 680), font, 0.85, (25, 25, 30), 2, cv2.LINE_AA)
    cv2.putText(img, "Bedroom", (700, 390), font, 0.85, (25, 25, 30), 2, cv2.LINE_AA)
    cv2.putText(img, "Office", (740, 700), font, 0.85, (25, 25, 30), 2, cv2.LINE_AA)

    out = SAMPLES_DIR / "sample_irregular_angled_home.png"
    cv2.imwrite(str(out), img)
    print(f"Generated {out}")


def generate_two_storey_house():
    """
    One house on two separate sheets. The upper floor covers the left 6 m of the 10 x 8 m
    ground floor and is drawn at another scale and position, as on real drawing sets.
    """
    def sheet(name, size, ppm, origin, walls, doors, windows, labels):
        img = np.full((size[1], size[0], 3), 255, dtype=np.uint8)

        def px(x, y):
            return int(round(origin[0] + x * ppm)), int(round(origin[1] + y * ppm))

        for x1, y1, x2, y2, t in walls:
            cv2.line(img, px(x1, y1), px(x2, y2), (20, 20, 22), int(round(t * ppm)))
        for x1, y1, x2, y2 in windows:
            cv2.line(img, px(x1, y1), px(x2, y2), (255, 255, 255), int(0.24 * ppm))
            for off in (-0.04, 0.04):
                a = px(x1, y1 + off) if y1 == y2 else px(x1 + off, y1)
                b = px(x2, y2 + off) if y1 == y2 else px(x2 + off, y2)
                cv2.line(img, a, b, (30, 30, 35), 2)
        # Doors: gap in the wall and a quarter-circle swing (hinge x, y, width, wall direction, start angle)
        for x, y, w, horizontal, a0 in doors:
            end = (x + w, y) if horizontal else (x, y + w)
            cv2.line(img, px(x, y), px(*end), (255, 255, 255), int(0.24 * ppm))
            r = int(w * ppm)
            cv2.ellipse(img, px(x, y), (r, r), 0, a0, a0 + 90, (40, 40, 45), 2, cv2.LINE_AA)
        # Staircase: 13 treads of 1 m, rising to the right
        for k in range(14):
            x = 2.2 + k * 0.25
            cv2.line(img, px(x, 6.8), px(x, 7.8), (90, 90, 95), 2)
        for text, dims, x, y in labels:
            cv2.putText(img, text, px(x, y), cv2.FONT_HERSHEY_SIMPLEX, 0.85, (25, 25, 30), 2, cv2.LINE_AA)
            if dims:
                cv2.putText(img, dims, px(x, y + 0.4), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (60, 60, 70), 1, cv2.LINE_AA)
        out = SAMPLES_DIR / name
        cv2.imwrite(str(out), img)
        print(f"Generated {out}")

    sheet(
        "sample_two_storey_ground.png", (1240, 1040), 100, (120, 120),
        walls=[(0, 0, 10, 0, 0.16), (10, 0, 10, 8, 0.16), (10, 8, 0, 8, 0.16), (0, 8, 0, 0, 0.16),
               (6, 0, 6, 8, 0.12), (0, 5, 6, 5, 0.12), (6, 4, 10, 4, 0.12)],
        doors=[(1.0, 5, 0.9, True, 0), (6, 2.0, 0.9, False, 0), (6, 5.4, 0.9, False, 0), (0.6, 8, 1.0, True, 270)],
        windows=[(2, 0, 4, 0), (7, 0, 9, 0), (10, 5, 10, 7)],
        labels=[("Living Room", "6.0m x 5.0m", 2.0, 2.4), ("Kitchen", "4.0m x 4.0m", 7.3, 1.6),
                ("Bedroom", "4.0m x 4.0m", 7.6, 5.6), ("Hall", None, 0.6, 6.4)],
    )
    sheet(
        "sample_two_storey_upper.png", (900, 1000), 90, (190, 130),
        walls=[(0, 0, 6, 0, 0.16), (6, 0, 6, 8, 0.16), (6, 8, 0, 8, 0.16), (0, 8, 0, 0, 0.16),
               (0, 5, 6, 5, 0.12), (3.4, 0, 3.4, 5, 0.12)],
        doors=[(1.0, 5, 0.9, True, 270), (4.2, 5, 0.8, True, 270)],
        windows=[(0.8, 0, 2.6, 0), (4.2, 0, 5.2, 0), (0, 5.8, 0, 7.0)],
        labels=[("Bedroom", "3.4m x 5.0m", 0.8, 2.0), ("Study", "2.6m x 5.0m", 4.0, 2.0), ("Landing", None, 2.4, 6.0)],
    )


if __name__ == "__main__":
    generate_png_2bhk()
    generate_pdf_villa()
    generate_dxf_studio()
    generate_l_shaped_house_png()
    generate_irregular_angled_home_png()
    generate_two_storey_house()
