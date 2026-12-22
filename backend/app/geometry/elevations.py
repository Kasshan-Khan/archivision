"""
Elevations of the 3D model as line drawings.

Every flat face of the model that is turned towards the viewer becomes an outline on the drawing
plane with its distance from the viewer. What a nearer face covers is cut away, exactly, so the
result is made of clean lines that print at any size.
"""
import math
from dataclasses import dataclass
from typing import Any, Dict, List, Tuple

import numpy as np
from shapely import set_precision
from shapely.geometry import Polygon, box
from shapely.ops import unary_union
from shapely.strtree import STRtree

from app.geometry.mesh import polygons

# Side of the drawing one looks at: direction to the right of the picture, direction towards the viewer (x, z)
SIDES = {
    "front": ((1.0, 0.0), (0.0, 1.0)),
    "right": ((0.0, -1.0), (1.0, 0.0)),
    "back": ((-1.0, 0.0), (0.0, -1.0)),
    "left": ((0.0, 1.0), (-1.0, 0.0)),
}
GAP = 0.004  # faces closer together than this count as one


@dataclass
class Face:
    kind: str
    shape: Any
    # Distance towards the viewer at (u, v) is a·u + b·v + c
    a: float
    b: float
    c: float

    def near(self, u: float, v: float) -> float:
        return self.a * u + self.b * v + self.c


def _flat_faces(kind: str, vertices: Any, indices: Any, right: np.ndarray, towards: np.ndarray) -> List[Face]:
    """The faces of a mesh that look at the viewer, one per plane."""
    v = np.asarray(vertices, dtype=float).reshape(-1, 3)
    tri = v[np.asarray(indices, dtype=int).reshape(-1, 3)]
    normal = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    size = np.linalg.norm(normal, axis=1)
    keep = size > 1e-9
    tri, normal = tri[keep], normal[keep] / size[keep][:, None]
    seen = normal @ towards > 0.02
    tri, normal = tri[seen], normal[seen]
    groups: Dict[Tuple[float, ...], List[int]] = {}
    for k, (n, t) in enumerate(zip(normal, tri)):
        groups.setdefault((*np.round(n, 2), round(float(n @ t.mean(axis=0)), 2)), []).append(k)
    out = []
    for members in groups.values():
        n = normal[members].mean(axis=0)
        point = tri[members].reshape(-1, 3).mean(axis=0)
        parts = [Polygon([(p @ right, p[1]) for p in t]) for t in tri[members]]
        shape = unary_union([set_precision(p, 0.0005) for p in parts if p.area > 1e-7])
        if shape.is_empty:
            continue
        # n·p = n·point, with p = u·right + v·up + w·towards
        w = float(n @ towards)
        out.append(Face(kind, shape, -float(n @ right) / w, -float(n[1]) / w, float(n @ point) / w))
    return out


def _opening_faces(kind: str, item: Dict[str, Any], right: np.ndarray, towards: np.ndarray) -> List[Face]:
    """A door or window as frame and panels on the middle plane of its wall."""
    width, height, _ = item["size"]
    x, y, z = item["position"]
    along = np.array([math.cos(item["rotation_y"]), 0.0, -math.sin(item["rotation_y"])])
    normal = np.array([-along[2], 0.0, along[0]])
    if normal @ towards < 0:
        normal = -normal
    if normal @ towards < 0.02:
        return []
    side = float(along @ right)
    centre = np.array([x, y, z])
    w = float(normal @ towards)
    plane = (-float(normal @ right) / w, 0.0, float(normal @ centre) / w)
    u0 = float(centre @ right)

    def rect(s0: float, s1: float, v0: float, v1: float) -> Polygon:
        a, b = sorted((u0 + s0 * side, u0 + s1 * side))
        return box(a, y + v0, b, y + v1)

    w2, h2, f = width / 2, height / 2, 0.06
    whole = rect(-w2, w2, -h2, h2)
    if kind == "door" and item["style"] == "opening":
        return []
    if kind == "door" and item["style"] == "garage":
        rows = max(3, round(height / 0.5))
        panels = [rect(-w2, w2, -h2 + height * k / rows, -h2 + height * (k + 1) / rows) for k in range(rows)]
        return [Face("door", p, *plane) for p in panels]
    if kind == "door":
        double = item["swing_direction"] in ("double", "sliding")
        panels = [rect(-w2 + f, 0, -h2, h2 - f), rect(0, w2 - f, -h2, h2 - f)] if double else [rect(-w2 + f, w2 - f, -h2, h2 - f)]
        panel_kind = "glass" if item["style"] == "glass" else "door"
    else:
        single = item["style"] in ("fixed", "picture")
        m = 0.03
        panels = [rect(-w2 + f, w2 - f, -h2 + f, h2 - f)] if single else [
            rect(-w2 + f, -m, -h2 + f, h2 - f), rect(m, w2 - f, -h2 + f, h2 - f)
        ]
        panel_kind = "glass"
    frame = whole.difference(unary_union(panels))
    return [Face("frame", frame, *plane), *(Face(panel_kind, p, *plane) for p in panels)]


def _railing_faces(item: Dict[str, Any], height: float, base: float, right: np.ndarray, towards: np.ndarray) -> List[Face]:
    """Rails and bars of a level railing; a railing seen from its end is left out."""
    out = []
    for x1, z1, x2, z2 in item["segments"]:
        a, b = np.array([x1, 0, z1], dtype=float), np.array([x2, 0, z2], dtype=float)
        length = float(np.linalg.norm(b - a))
        if length < 0.05:
            continue
        along = (b - a) / length
        normal = np.array([-along[2], 0.0, along[0]])
        if normal @ towards < 0:
            normal = -normal
        w, side = float(normal @ towards), float(along @ right)
        if w < 0.1:
            continue
        u0 = float(a @ right)

        def rect(s0: float, s1: float, v0: float, v1: float) -> Polygon:
            p, q = sorted((u0 + s0 * side, u0 + s1 * side))
            return box(p, base + v0, q, base + v1)

        bars = max(1, round(length / 0.12))
        parts = [rect(0, length, height - 0.05, height), rect(0, length, 0.08, 0.11)]
        parts += [rect(s - 0.008, s + 0.008, 0.0, height) for s in np.linspace(0.02, length - 0.02, bars + 1)]
        out.append(Face("railing", unary_union(parts), -float(normal @ right) / w, 0.0, float(normal @ a) / w))
    return out


def elevation(scene: Dict[str, Any], side: str, railing_height: float = 1.0) -> List[Tuple[str, Any]]:
    """
    The visible parts of the house from one side as (kind, polygon) in metres: u to the right and v
    up from the ground floor. Kinds: wall, slab, roof, door, glass, frame, railing, column.
    """
    (rx, rz), (tx, tz) = SIDES[side]
    right, towards = np.array([rx, 0.0, rz]), np.array([tx, 0.0, tz])
    bases = {s["floor"]: s["base"] for s in scene["storeys"]}
    faces: List[Face] = []

    def add(kind: str, meshes: List[Dict[str, Any]]) -> None:
        # Pieces of one storey's wall lie in the same plane and are drawn as one
        vertices: List[float] = []
        indices: List[int] = []
        for m in meshes:
            if m.get("vertices"):
                shift = len(vertices) // 3
                vertices += m["vertices"]
                indices += [i + shift for i in m["indices"]]
        if indices:
            faces.extend(_flat_faces(kind, vertices, indices, right, towards))

    for floor in bases:
        add("wall", [w for w in scene["walls"] if w["floor"] == floor])
    for slab in [scene["slab"], *scene["storey_slabs"]]:
        add("slab", [slab])
    for roof in [scene["roof"], *scene["lower_roofs"]]:
        add("roof", [roof])
    for column in scene["columns"]:
        x, z = column["position"]
        u, half, front = x * rx + z * rz, column["size"] / 2, x * tx + z * tz + column["size"] / 2
        faces.append(Face("column", box(u - half, column["y_base"], u + half, column["y_base"] + column["height"]), 0.0, 0.0, front))
    for item in scene["doors"]:
        faces += _opening_faces("door", item, right, towards)
    for item in scene["windows"]:
        faces += _opening_faces("window", item, right, towards)
    for item in scene["railings"]:
        faces += _railing_faces(item, railing_height, bases.get(item["floor"], 0.0), right, towards)

    tree = STRtree([f.shape for f in faces])
    out: List[Tuple[str, Any]] = []
    for i, face in enumerate(faces):
        visible = face.shape
        hidden = []
        for j in tree.query(face.shape):
            other = faces[j]
            if j == i:
                continue
            common = face.shape.intersection(other.shape)
            if common.area < 1e-6:
                continue
            u0, v0, u1, v1 = common.bounds
            corners = [(u, v) for u in (u0, u1) for v in (v0, v1)]
            ahead = [other.near(u, v) - face.near(u, v) for u, v in corners]
            if max(ahead) <= GAP:
                continue
            if min(ahead) < -GAP:
                # The two planes cross here; only the part where the other one is nearer hides anything
                common = common.intersection(_half_plane(other, face, (u0, v0, u1, v1)))
            hidden.append(common)
        if hidden:
            visible = visible.difference(unary_union(hidden))
        out += [(face.kind, p) for p in polygons(visible) if p.area > 0.0004 and p.buffer(-0.002).area > 0]
    return out


def _half_plane(near: Face, far: Face, bounds: Tuple[float, float, float, float]) -> Polygon:
    """Where `near` lies in front of `far`, within a rectangle."""
    a, b, c = near.a - far.a, near.b - far.b, near.c - far.c
    u0, v0, u1, v1 = bounds
    ring = [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]
    out = []
    for p, q in zip(ring, ring[1:] + ring[:1]):
        dp, dq = a * p[0] + b * p[1] + c, a * q[0] + b * q[1] + c
        if dp >= 0:
            out.append(p)
        if (dp >= 0) != (dq >= 0):
            t = dp / (dp - dq)
            out.append((p[0] + t * (q[0] - p[0]), p[1] + t * (q[1] - p[1])))
    return Polygon(out) if len(out) >= 3 else Polygon()
