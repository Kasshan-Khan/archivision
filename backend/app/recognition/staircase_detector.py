import math
from typing import List, Tuple
from app.processors.base import ProcessedPlan
from app.schemas.iar import StaircaseElement


def detect_staircases(
    plan: ProcessedPlan, pixels_per_meter: float
) -> List[StaircaseElement]:
    """
    Detect staircases by finding clusters of 5 or more short, parallel, evenly-spaced line segments.
    """
    segs = plan.line_segments
    if len(segs) < 5:
        return []

    # Filter candidate step treads (0.6m to 1.8m long, horizontal or vertical)
    h_steps: List[Tuple[float, float, float]] = []  # (y, x1, x2)
    v_steps: List[Tuple[float, float, float]] = []  # (x, y1, y2)

    for x1, y1, x2, y2 in segs:
        length_m = math.hypot(x2 - x1, y2 - y1) / pixels_per_meter
        if not (0.6 <= length_m <= 2.0):
            continue
        if abs(y2 - y1) <= 4.0:
            h_steps.append((0.5 * (y1 + y2), min(x1, x2), max(x1, x2)))
        elif abs(x2 - x1) <= 4.0:
            v_steps.append((0.5 * (x1 + x2), min(y1, y2), max(y1, y2)))

    stairs: List[StaircaseElement] = []

    def _merge_edges(items: List[Tuple[float, float, float]]) -> List[Tuple[float, float, float]]:
        """A drawn tread yields a line for each of its two edges; combine them into one."""
        merged: List[Tuple[float, float, float]] = []
        for pos, a, b in sorted(items):
            for k, (mp, ma, mb) in enumerate(merged):
                close = (pos - mp) / pixels_per_meter <= 0.08
                if close and min(b, mb) - max(a, ma) > 0.7 * max(b - a, mb - ma):
                    merged[k] = (0.5 * (mp + pos), min(a, ma), max(b, mb))
                    break
            else:
                merged.append((pos, a, b))
        return sorted(merged)

    def _cluster_steps(raw: List[Tuple[float, float, float]], horizontal: bool):
        items = _merge_edges(raw)
        used = [False] * len(items)
        for i, first in enumerate(items):
            if used[i]:
                continue
            # Follow treads of the same width at a regular spacing, passing over unrelated lines
            chain = [i]
            pitch = None
            for j in range(i + 1, len(items)):
                prev, cur = items[chain[-1]], items[j]
                spacing_m = (cur[0] - prev[0]) / pixels_per_meter
                if spacing_m > 0.45:
                    break
                same_width = min(prev[2], cur[2]) - max(prev[1], cur[1]) > 0.8 * max(prev[2] - prev[1], cur[2] - cur[1])
                regular = pitch is None or abs(spacing_m - pitch) <= 0.2 * pitch
                if not used[j] and spacing_m >= 0.15 and same_width and regular:
                    pitch = pitch or spacing_m
                    chain.append(j)
            if len(chain) < 5:
                continue
            cluster = [items[k] for k in chain]
            for k in chain:
                used[k] = True
            p_min = cluster[0][0] / pixels_per_meter
            p_max = cluster[-1][0] / pixels_per_meter
            s_min = min(c[1] for c in cluster) / pixels_per_meter
            s_max = max(c[2] for c in cluster) / pixels_per_meter
            if horizontal:
                poly = [(s_min, p_min), (s_max, p_min), (s_max, p_max), (s_min, p_max)]
            else:
                poly = [(p_min, s_min), (p_max, s_min), (p_max, s_max), (p_min, s_max)]
            stairs.append(
                StaircaseElement(
                    id=f"stair_{len(stairs) + 1}",
                    polygon=[(round(x, 3), round(y, 3)) for x, y in poly],
                    floor=0,
                    # Which end is the bottom cannot be read from the treads; it can be changed in the editor
                    direction="north" if horizontal else "east",
                    steps=min(40, len(cluster) - 1),
                    confidence=0.72,
                    source="detected",
                )
            )

    _cluster_steps(h_steps, horizontal=True)
    _cluster_steps(v_steps, horizontal=False)
    return stairs
