"""
Turn the wall mask into centre lines, measured directly from the mask.

Horizontal and vertical walls are the stretches of the mask that are longer than the walls are
thick. What remains is traced as angled walls. Everything here is in pixels.
"""
import math
from typing import List, Tuple

import cv2
import numpy as np

Piece = Tuple[float, float, float, float, float]  # x1, y1, x2, y2, thickness
Span = Tuple[float, float, float, float]


def _thickness(mask: np.ndarray) -> Tuple[float, float]:
    """Typical and largest usual wall thickness."""
    padded = cv2.copyMakeBorder(mask, 1, 1, 1, 1, cv2.BORDER_CONSTANT, value=0)
    dist = cv2.distanceTransform(padded, cv2.DIST_L2, 5)
    ridge = dist[(dist > 1) & (dist >= cv2.dilate(dist, np.ones((3, 3), np.uint8)) - 1e-3)]
    if len(ridge) == 0:
        return 0.0, 0.0
    return 2 * float(np.percentile(ridge, 50)) - 1, 2 * float(np.percentile(ridge, 90)) - 1


def _runs(flags: np.ndarray) -> List[Tuple[int, int]]:
    edges = np.flatnonzero(np.diff(np.concatenate(([0], flags.astype(np.int8), [0]))))
    return list(zip(edges[::2].tolist(), edges[1::2].tolist()))


def _has_second_line(ink: np.ndarray, y: float, x0: int, x1: int, thick: float, typical: float) -> bool:
    """Whether another line runs beside this one within the thickness of a wall."""
    top = int(round(y))
    for side in (-1, 1):
        near, far = thick / 2 + 2, 1.15 * typical
        rows = [top + side * int(k) for k in np.arange(math.ceil(near), math.floor(far) + 1)]
        rows = [r for r in rows if 0 <= r < ink.shape[0]]
        if rows and max((ink[r, x0:x1] > 0).mean() for r in rows) >= 0.75:
            return True
    return False


def _trace_axis(mask: np.ndarray, ink: np.ndarray, length: int, typical: float) -> Tuple[List[Piece], List[Span], np.ndarray]:
    """Horizontal walls of the mask, the glazed stretches in them, and the pixels they cover."""
    lines = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((1, length), np.uint8))
    n, labels, stats, _ = cv2.connectedComponentsWithStats(lines, connectivity=8)
    pieces: List[Piece] = []
    glazing: List[Span] = []
    used = np.zeros_like(mask)
    for i in range(1, n):
        x, y, w, h, area = (int(v) for v in stats[i])
        if w < length or area < 2 * length:
            continue
        part = labels[y:y + h, x:x + w] == i
        count = part.sum(axis=0).astype(float)
        rows = np.arange(h)[:, None]
        centre = (part * rows).sum(axis=0) / np.maximum(count, 1)
        first, last = part.argmax(axis=0), h - 1 - part[::-1].argmax(axis=0)
        extent = last - first + 1
        solid = np.sort(count)[::-1][min(4, w - 1)]
        full = count >= 0.6 * solid
        if not full.any():
            continue
        mid = float(np.median(centre[full]))
        # A window frame drawn with bold lines sits at the wall's faces, not on its axis
        shift, share = np.abs(centre - mid) / solid, count / solid
        frame = (share <= 0.55) & (shift >= 0.18) | (share <= 0.75) & (shift >= (1 - share) / 2 + 0.12)
        frame |= count < 0.65 * extent
        frame &= extent <= 1.6 * solid
        level = np.abs(centre - mid) <= max(3.0, 0.4 * solid)
        wall = (level & ~frame) | frame
        for a, b in _runs(wall):
            if b - a < length:
                continue
            body = np.arange(a, b)[full[a:b] & ~frame[a:b]]
            if len(body) < 3:
                continue
            # Angled walls also leave long rows of pixels, but their centre moves along
            if len(body) >= 8:
                slope = abs(np.polyfit(body, centre[body], 1)[0])
                if slope > 0.05 and slope * (body[-1] - body[0]) > 0.5 * solid:
                    continue
            thick = float(np.median(count[body]))
            axis = float(np.median(centre[body])) + y + 0.5
            if thick <= 0.55 * typical and b - a >= 2.2 * typical and _has_second_line(ink, axis, x + a, x + b, thick, typical):
                # Nothing but the frame: the glazing runs from one crossing wall to the next
                glazing.append((x + a, axis, x + b, axis))
                thick = typical
            pieces.append((x + a, axis, x + b, axis, thick))
            for g0, g1 in _runs(frame[a:b]):
                if g1 - g0 >= 2.2 * typical:
                    glazing.append((x + a + g0, axis, x + a + g1, axis))
            cols = np.zeros(w, bool)
            cols[a:b] = True
            used[y:y + h, x:x + w][part & cols] = 255
    return pieces, glazing, used


def _trace_angled(mask: np.ndarray, typical: float) -> List[Piece]:
    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    out: List[Piece] = []
    for i in range(1, n):
        x, y, w, h, area = (int(v) for v in stats[i])
        if area < 2.0 * typical * typical or max(w, h) < 2 * typical:
            continue
        pts = cv2.findNonZero((labels[y:y + h, x:x + w] == i).astype(np.uint8)).reshape(-1, 2).astype(float)
        c = pts.mean(axis=0)
        _, _, vt = np.linalg.svd(pts - c, full_matrices=False)
        u = vt[0]
        t, s = (pts - c) @ u, (pts - c) @ vt[1]
        length, width = np.ptp(t) + 1, np.percentile(s, 97) - np.percentile(s, 3) + 1
        if length < 2.0 * width or width > 2.2 * typical or area < 0.6 * length * width:
            continue
        a, b = c + u * t.min(), c + u * t.max()
        out.append((a[0] + x + 0.5, a[1] + y + 0.5, b[0] + x + 0.5, b[1] + y + 0.5, float(area / length)))
    return out


def _meet(p: Span, q: Span) -> Tuple[float, float] | None:
    x1, y1, x2, y2 = p
    x3, y3, x4, y4 = q
    den = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(den) < 1e-6 * max(1.0, math.hypot(x2 - x1, y2 - y1) * math.hypot(x4 - x3, y4 - y3)):
        return None
    t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / den
    return x1 + t * (x2 - x1), y1 + t * (y2 - y1)


def _join(pieces: List[Piece]) -> List[Piece]:
    """
    Pieces run to the far face of the wall they meet. Move each end onto that wall's centre line,
    so corners and T-junctions share one exact point.
    """
    walls = [list(p) for p in pieces]
    for i, w in enumerate(walls):
        ends = [(w[0], w[1]), (w[2], w[3])]
        length = max(1e-6, math.hypot(w[2] - w[0], w[3] - w[1]))
        u = ((w[2] - w[0]) / length, (w[3] - w[1]) / length)
        for e in (0, 1):
            best = None
            for j, q in enumerate(pieces):
                if i == j:
                    continue
                ql = max(1e-6, math.hypot(q[2] - q[0], q[3] - q[1]))
                v = ((q[2] - q[0]) / ql, (q[3] - q[1]) / ql)
                sin = abs(u[0] * v[1] - u[1] * v[0])
                if sin < 0.25:
                    continue
                p = _meet(tuple(pieces[i][:4]), tuple(q[:4]))
                if p is None:
                    continue
                along = (p[0] - q[0]) * v[0] + (p[1] - q[1]) * v[1]
                if not -(0.75 * w[4] + 4) / sin <= along <= ql + (0.75 * w[4] + 4) / sin:
                    continue
                d = math.hypot(p[0] - ends[e][0], p[1] - ends[e][1])
                if d <= (0.5 * q[4] + 0.35 * w[4] + 4) / sin and d < 0.6 * length and (best is None or d < best[0]):
                    best = (d, p)
            if best:
                w[2 * e], w[2 * e + 1] = best[1]
    return [tuple(w) for w in walls if math.hypot(w[2] - w[0], w[3] - w[1]) >= 4]  # type: ignore[misc]


def trace_walls(mask: np.ndarray, ink: np.ndarray) -> Tuple[List[Piece], List[Span]]:
    """
    Centre lines of all walls, and the stretches of them that are window frames. `ink` is
    everything drawn, the thin lines included.
    """
    typical, thickest = _thickness(mask)
    if typical <= 0:
        return [], []
    length = int(round(max(8.0, 1.35 * max(typical, min(thickest, 2.5 * typical)) + 2)))
    across, glaze_h, used_h = _trace_axis(mask, ink, length, typical)
    down, glaze_v, used_v = _trace_axis(np.ascontiguousarray(mask.T), np.ascontiguousarray(ink.T), length, typical)
    down = [(y1, x1, y2, x2, t) for x1, y1, x2, y2, t in down]
    glaze_v = [(y1, x1, y2, x2) for x1, y1, x2, y2 in glaze_v]
    used = cv2.bitwise_or(used_h, used_v.T)
    rest = cv2.bitwise_and(mask, cv2.bitwise_not(cv2.dilate(used, np.ones((3, 3), np.uint8))))
    k = max(3, int(0.45 * typical))
    rest = cv2.morphologyEx(rest, cv2.MORPH_OPEN, np.ones((k, k), np.uint8))
    pieces = across + down + _trace_angled(rest, typical)

    # A lone bold line in a room is furniture; a window frame reaches the walls beside it
    def touches(p: Piece) -> bool:
        reach = 1.2 * typical + 4
        for q in pieces:
            if q is p:
                continue
            L2 = max(1e-6, (q[2] - q[0]) ** 2 + (q[3] - q[1]) ** 2)
            for x, y in ((p[0], p[1]), (p[2], p[3])):
                t = min(1.0, max(0.0, ((x - q[0]) * (q[2] - q[0]) + (y - q[1]) * (q[3] - q[1])) / L2))
                if math.hypot(x - q[0] - t * (q[2] - q[0]), y - q[1] - t * (q[3] - q[1])) <= reach:
                    return True
        return False

    frames = set(glaze_h + glaze_v)
    pieces = [p for p in pieces if tuple(p[:4]) not in frames or touches(p)]
    return _join(pieces), glaze_h + glaze_v
