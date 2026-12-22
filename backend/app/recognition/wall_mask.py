"""
Find the walls of a drawing as one solid mask, however the drawing shows them.

- solid:  walls are thick dark strokes
- hollow: walls are two parallel lines, empty, hatched or tinted in between
- tinted: walls are mid-tone areas without an outline

The rest of the recognition only has to deal with solid walls.
"""
import math
from typing import List, Tuple

import cv2
import numpy as np


def _components(mask: np.ndarray, connectivity: int = 8):
    return cv2.connectedComponentsWithStats(mask, connectivity=connectivity)


def _extent(mask: np.ndarray) -> Tuple[int, int, int, int]:
    ys, xs = np.nonzero(mask)
    if len(xs) == 0:
        return 0, 0, 0, 0
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def _wall_stroke_width(ink: np.ndarray) -> int:
    """
    The narrowest stroke that still counts as a wall. Drawings use one or two pens for furniture,
    text and dimensions and much wider strokes for walls, so the stroke widths fall in two groups.
    A blurred scan widens both, which is why a fixed limit does not work.
    """
    dist = cv2.distanceTransform(ink, cv2.DIST_L2, 5)
    ridge = (dist > 0) & (dist >= cv2.dilate(dist, np.ones((3, 3), np.uint8)) - 1e-3)
    widths = np.clip(np.round(2 * dist[ridge]), 1, 40).astype(int)
    if len(widths) < 200:
        return 4
    hist = np.bincount(widths, minlength=42).astype(float)
    smooth = np.convolve(hist, [0.25, 0.5, 0.25], mode="same")
    pen = 1 + int(np.argmax(smooth[1:8]))
    # Ink area by stroke width: walls dominate the area, thin lines dominate the length
    area = hist * np.arange(42)
    total = area.sum()
    for k in range(pen + 1, 14):
        if smooth[k] <= 0.12 * smooth[pen] and area[k:].sum() >= 0.3 * total:
            return max(4, k)
    return 4


def solid_walls(ink: np.ndarray) -> np.ndarray:
    """Strokes wide enough to be walls, without specks and page rules."""
    h, w = ink.shape[:2]
    k = _wall_stroke_width(ink)
    thick = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((k, k), np.uint8))
    if np.count_nonzero(thick) < 0.004 * h * w:
        thick = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    thick = cv2.morphologyEx(thick, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))

    n, labels, stats, _ = _components(thick)
    keep = np.zeros(n, bool)
    for i in range(1, n):
        area, bw, bh = (int(stats[i, c]) for c in (cv2.CC_STAT_AREA, cv2.CC_STAT_WIDTH, cv2.CC_STAT_HEIGHT))
        if area < 90 or max(bw, bh) < 18:
            continue
        if (bw > 0.65 * w and bh <= 5) or (bh > 0.65 * h and bw <= 5):
            continue
        keep[i] = True
    return np.where(keep[labels], 255, 0).astype(np.uint8)


def _drop_side_by_side(cells: List[dict]) -> None:
    """Panes of a window and treads of a stair are narrow cells lying side by side; walls are not."""
    rects = [c for c in cells if c["fill"] >= 0.72 and c["long"] >= 2.2 * c["short"]]
    for i, a in enumerate(rects):
        ux, uy = math.cos(a["angle"]), math.sin(a["angle"])
        for b in rects[i + 1:]:
            turn = abs((a["angle"] - b["angle"] + math.pi / 2) % math.pi - math.pi / 2)
            if turn > 0.12 or min(a["long"], b["long"]) < 0.8 * max(a["long"], b["long"]):
                continue
            dx, dy = b["cx"] - a["cx"], b["cy"] - a["cy"]
            along, across = abs(dx * ux + dy * uy), abs(-dx * uy + dy * ux)
            if along <= 0.15 * a["long"] + 3 and across <= (a["short"] + b["short"]) / 2 + 9:
                a["side_by_side"] = b["side_by_side"] = True


def hollow_walls(ink: np.ndarray) -> np.ndarray:
    """
    Fill the space between the two faces of outlined walls. Every such space is a narrow region
    enclosed by ink; hatching cuts it into many small ones, which join up again when filled.
    """
    empty = np.zeros_like(ink)
    x0, y0, x1, y1 = _extent(ink)
    span = max(x1 - x0, y1 - y0)
    if span < 100:
        return empty
    max_radius = min(30.0, max(6.0, 0.02 * span))

    paper = cv2.bitwise_not(ink)
    n, labels, stats, centres = _components(paper, 4)
    dist = cv2.distanceTransform(paper, cv2.DIST_L2, 5)
    radius = np.zeros(n, np.float32)
    np.maximum.at(radius, labels.ravel(), dist.ravel())

    role = np.zeros(n, np.uint8)  # 1 = space inside a wall
    cells: List[dict] = []
    for i in range(1, n):
        area = int(stats[i, cv2.CC_STAT_AREA])
        r = float(radius[i])
        if area < 6 or r > max_radius:
            continue
        length = area / max(2 * r, 1.0)
        if r <= 8 and area <= 1500 and length < 5 * r:
            role[i] = 1  # possibly a hatch cell; lone ones disappear below
            continue
        if length < 1.9 * 2 * r:
            continue  # chairs, basins, letters
        bx, by, bw, bh = (int(v) for v in stats[i, :4])
        cell = (labels[by:by + bh, bx:bx + bw] == i).astype(np.uint8)
        if max(bw, bh) <= 0.2 * span and _has_hole(cell):
            continue  # a bath or basin in its surround
        pts = cv2.findNonZero(cell)
        (cx, cy), (rw, rh), ang = cv2.minAreaRect(pts)
        rw, rh = rw + 1, rh + 1
        if rw < rh:
            rw, rh, ang = rh, rw, ang + 90
        slant = abs((ang + 45) % 90 - 45)
        if r <= 8 and rw <= 3 * max_radius and slant > 12:
            role[i] = 1  # space between diagonal hatch lines
            continue
        cells.append({
            "id": i, "area": area, "width": 2 * r, "cx": cx + bx, "cy": cy + by, "long": rw, "short": rh, "angle": math.radians(ang),
            "fill": area / max(rw * rh, 1), "side_by_side": False,
        })
        role[i] = 1
    _drop_side_by_side(cells)
    spaces = sorted((c["width"], c["area"]) for c in cells if not c["side_by_side"])
    # Counters and wardrobes are narrow too, but deeper than the walls of the same house are thick
    usual, seen = 0.0, 0
    for width, area in spaces:
        seen += area
        if seen >= 0.5 * sum(a for _, a in spaces):
            usual = width
            break
    for c in cells:
        if c["side_by_side"] or c["width"] > 1.7 * usual:
            role[c["id"]] = 0

    inside = np.where(role[labels] == 1, 255, 0).astype(np.uint8)
    if not inside.any():
        return empty
    pen = _pen_width(ink)
    faces = cv2.bitwise_and(ink, cv2.dilate(inside, np.ones((2 * pen + 1, 2 * pen + 1), np.uint8)))
    filled = cv2.morphologyEx(cv2.bitwise_or(inside, faces), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    opened = cv2.morphologyEx(filled, cv2.MORPH_OPEN, np.ones((pen + 4, pen + 4), np.uint8))
    return _structural_pieces(opened, span)


def _has_hole(cell: np.ndarray) -> bool:
    _, tree = cv2.findContours(cell, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    return tree is not None and any(node[3] >= 0 for node in tree[0])


def _pen_width(ink: np.ndarray) -> int:
    dist = cv2.distanceTransform(ink, cv2.DIST_L2, 5)
    ridge = (dist > 0) & (dist >= cv2.dilate(dist, np.ones((3, 3), np.uint8)) - 1e-3)
    widths = np.clip(np.round(2 * dist[ridge]), 1, 12).astype(int)
    return int(np.argmax(np.bincount(widths, minlength=13)[1:9])) + 1 if len(widths) else 2


def _facing_run(piece: np.ndarray, near_edge: int, axis: int, at: float) -> Tuple[int, int] | None:
    """The stretch of a piece's end face nearest to position `at` (piece-local coordinates)."""
    line = piece[:, near_edge] if axis == 0 else piece[near_edge, :]
    idx = np.nonzero(line)[0]
    if len(idx) == 0:
        return None
    runs = np.split(idx, np.nonzero(np.diff(idx) > 2)[0] + 1)
    best = min(runs, key=lambda q: abs((q[0] + q[-1]) / 2 - at))
    return int(best[0]), int(best[-1]) + 1


def _structural_pieces(mask: np.ndarray, span: int) -> np.ndarray:
    """
    Openings cut walls into pieces. Keep the main pieces and every piece whose end lines up with
    the end of a kept one across an opening. Furniture has no such partner.
    """
    n, labels, stats, _ = _components(mask)
    pieces = {}
    for i in range(1, n):
        x, y, w, h, area = (int(v) for v in stats[i])
        if area >= 60 and max(w, h) >= 12:
            pieces[i] = (x, y, w, h, labels[y:y + h, x:x + w] == i)
    if not pieces:
        return np.zeros_like(mask)

    def size(i):
        return max(pieces[i][2], pieces[i][3])

    def lines_up(i, j) -> bool:
        ax, ay, aw, ah, am = pieces[i]
        bx, by, bw, bh, bm = pieces[j]
        for axis, (a0, al, b0, bl, ac, bc) in enumerate(((ax, aw, bx, bw, ay, by), (ay, ah, by, bh, ax, bx))):
            if a0 + al <= b0:
                gap, ea, eb = b0 - a0 - al, al - 2, 1
            elif b0 + bl <= a0:
                gap, ea, eb = a0 - b0 - bl, 1, bl - 2
            else:
                continue
            if gap > 0.32 * span or min(al, bl) < 4:
                continue
            # Compare every end stretch of one with the other's
            line = am[:, ea] if axis == 0 else am[ea, :]
            idx = np.nonzero(line)[0]
            if len(idx) == 0:
                continue
            for q in np.split(idx, np.nonzero(np.diff(idx) > 2)[0] + 1):
                lo, hi = int(q[0]) + ac, int(q[-1]) + 1 + ac
                other = _facing_run(bm, eb, axis, (lo + hi) / 2 - bc)
                if other is None:
                    continue
                lo2, hi2 = other[0] + bc, other[1] + bc
                wide, narrow = max(hi - lo, hi2 - lo2), min(hi - lo, hi2 - lo2)
                if abs((lo + hi) - (lo2 + hi2)) / 2 <= 5 and wide <= 1.6 * narrow + 3 and wide <= 0.06 * span:
                    return True
        return False

    keep = {i for i in pieces if size(i) >= 0.3 * span} or {max(pieces, key=size)}
    todo = list(keep)
    while todo:
        j = todo.pop()
        for i in pieces:
            if i not in keep and lines_up(i, j):
                keep.add(i)
                todo.append(i)
    chosen = np.zeros(n, bool)
    chosen[list(keep)] = True
    return np.where(chosen[labels], 255, 0).astype(np.uint8)


def tinted_walls(gray: np.ndarray) -> np.ndarray:
    """Mid-tone walls without an outline. Coloured rooms are too wide, watermarks not straight."""
    paper = int(np.argmax(np.bincount(gray.ravel(), minlength=256)[128:])) + 128
    tone = np.where(gray < paper - 24, 255, 0).astype(np.uint8)
    tone = cv2.morphologyEx(tone, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    x0, y0, x1, y1 = _extent(tone)
    span = max(x1 - x0, y1 - y0)
    if span < 100:
        return np.zeros_like(tone)
    size = int(min(60, max(13, 0.044 * span))) | 1
    wide = cv2.morphologyEx(tone, cv2.MORPH_OPEN, np.ones((size, size), np.uint8))
    tone[cv2.dilate(wide, np.ones((5, 5), np.uint8)) > 0] = 0
    tone = _structural_pieces(cv2.morphologyEx(tone, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8)), span)
    # Walls have long straight edges; letters of a watermark do not
    straight = total = 0.0
    contours, _ = cv2.findContours(tone, cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
    for c in contours:
        poly = cv2.approxPolyDP(c, 2.0, True).reshape(-1, 2).astype(float)
        edges = np.linalg.norm(np.roll(poly, -1, axis=0) - poly, axis=1)
        total += edges.sum()
        straight += edges[edges >= 0.03 * span].sum()
    return tone if total and straight >= 0.7 * total else np.zeros_like(tone)


def find_walls(gray: np.ndarray, ink: np.ndarray) -> Tuple[np.ndarray, str]:
    """The wall mask and how the walls are drawn: solid, hollow, tinted or none."""
    solid = solid_walls(ink)
    hollow = hollow_walls(ink)
    n_solid, n_hollow = np.count_nonzero(solid), np.count_nonzero(hollow)

    def spread(mask) -> float:
        a, b, c, d = _extent(mask)
        return math.sqrt(max(0, c - a) * max(0, d - b))

    if n_hollow >= 0.004 * ink.size and n_hollow >= 0.6 * n_solid and spread(hollow) >= 0.6 * spread(solid):
        # Some plans outline the outer walls and draw partitions solid: keep strokes of wall width
        dist = cv2.distanceTransform(hollow, cv2.DIST_L2, 5)
        ridge = dist[(dist > 1.5) & (dist >= cv2.dilate(dist, np.ones((3, 3), np.uint8)) - 1e-3)]
        k = max(5, int(1.1 * np.percentile(ridge, 20))) if len(ridge) else 6
        bold = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((k, k), np.uint8))
        return cv2.bitwise_or(hollow, solid_pieces(bold)), "hollow"
    dist = cv2.distanceTransform(solid, cv2.DIST_L2, 5)
    widest = 2 * float(np.percentile(dist[dist > 0], 98)) if n_solid else 0.0
    if n_solid < 0.004 * ink.size or widest <= 1.5 * _pen_width(ink) + 2:
        # The strokes taken for walls are no wider than the furniture's
        tinted = tinted_walls(gray)
        if np.count_nonzero(tinted) >= max(0.004 * ink.size, 1.2 * n_solid):
            return tinted, "tinted"
    return solid, "solid" if n_solid else "none"


def solid_pieces(mask: np.ndarray) -> np.ndarray:
    n, labels, stats, _ = _components(mask)
    keep = np.zeros(n, bool)
    for i in range(1, n):
        keep[i] = stats[i, cv2.CC_STAT_AREA] >= 90 and max(stats[i, 2], stats[i, 3]) >= 18
    return np.where(keep[labels], 255, 0).astype(np.uint8)
