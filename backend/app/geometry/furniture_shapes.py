"""Building blocks for furniture: rounded boxes, turned parts and tubes with smooth normals, y up."""
import math
from typing import Dict, List, Sequence, Tuple

import numpy as np
import trimesh
from trimesh.visual.material import PBRMaterial

from app.geometry.mesh import linear_color

Vec = Tuple[float, float, float]

# colour, roughness, metalness
MATERIALS: Dict[str, Tuple[Tuple[int, int, int, int], float, float]] = {
    "oak": ((178, 136, 96, 255), 0.55, 0.0),
    "walnut": ((98, 68, 48, 255), 0.5, 0.0),
    "lacquer": ((236, 236, 232, 255), 0.35, 0.0),
    "linen": ((236, 233, 226, 255), 0.95, 0.0),
    "blanket": ((112, 128, 144, 255), 0.98, 0.0),
    "upholstery": ((126, 134, 140, 255), 0.95, 0.0),
    "upholstery_dark": ((92, 100, 108, 255), 0.95, 0.0),
    "accent": ((190, 122, 84, 255), 0.95, 0.0),
    "rug": ((196, 186, 170, 255), 1.0, 0.0),
    "rug_border": ((146, 132, 114, 255), 1.0, 0.0),
    "steel": ((192, 197, 203, 255), 0.3, 0.85),
    "chrome": ((222, 226, 230, 255), 0.12, 1.0),
    "black_metal": ((38, 40, 44, 255), 0.45, 0.6),
    "black_glass": ((16, 18, 22, 255), 0.08, 0.2),
    "ceramic": ((246, 247, 248, 255), 0.12, 0.0),
    "stone": ((74, 78, 84, 255), 0.3, 0.0),
    "glass": ((190, 220, 232, 80), 0.05, 0.0),
    "mirror": ((205, 214, 220, 255), 0.04, 1.0),
    "water": ((186, 218, 230, 255), 0.05, 0.0),
    "lamp": ((255, 244, 214, 255), 0.7, 0.0),
    "leaf": ((74, 116, 66, 255), 0.75, 0.0),
    "leaf_light": ((104, 146, 84, 255), 0.75, 0.0),
    "soil": ((70, 52, 40, 255), 1.0, 0.0),
    "clay": ((188, 176, 162, 255), 0.85, 0.0),
    "book_red": ((158, 74, 62, 255), 0.85, 0.0),
    "book_blue": ((66, 98, 128, 255), 0.85, 0.0),
    "book_sand": ((206, 188, 150, 255), 0.85, 0.0),
}
_material_cache: Dict[str, PBRMaterial] = {}


def _finish(vertices: np.ndarray, faces: np.ndarray, normals: np.ndarray, material: str) -> trimesh.Trimesh:
    if material not in _material_cache:
        rgba, rough, metal = MATERIALS[material]
        _material_cache[material] = PBRMaterial(
            name=f"furniture_{material}", baseColorFactor=linear_color(rgba), roughnessFactor=rough,
            metallicFactor=metal, alphaMode="BLEND" if rgba[3] < 255 else "OPAQUE", doubleSided=rgba[3] < 255,
        )
    mesh = trimesh.Trimesh(vertices=vertices, faces=faces, vertex_normals=normals, process=False)
    mesh.visual = trimesh.visual.TextureVisuals(material=_material_cache[material])
    return mesh


def smooth_normals(vertices: np.ndarray, faces: np.ndarray) -> np.ndarray:
    """Vertex normals averaged over the faces around each vertex, larger faces counting more."""
    v = np.asarray(vertices, dtype=float)
    f = np.asarray(faces)
    per_face = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    out = np.zeros_like(v)
    for corner in range(3):
        np.add.at(out, f[:, corner], per_face)
    length = np.linalg.norm(out, axis=1, keepdims=True)
    return np.where(length > 1e-12, out / np.maximum(length, 1e-12), [0.0, 1.0, 0.0])


def rounded_box(size: Vec, pos: Vec, material: str, radius: float = 0.008, steps: int = 1, turn: Vec = (0, 0, 0)) -> trimesh.Trimesh:
    """A box with rounded edges, centred on `pos`. `turn` is in degrees about x, y and z."""
    half = np.asarray(size, dtype=float) / 2
    radius = min(radius, float(half.min()) * 0.98)
    line = np.linspace(-0.5, 0.5, 2 * steps + 2)
    n = len(line)
    vertices, normals, faces = [], [], []
    for axis in range(3):
        for sign in (-1.0, 1.0):
            a, b = np.meshgrid(line, line, indexing="ij")
            p = np.empty((n * n, 3))
            p[:, axis] = sign * 0.5
            p[:, (axis + 1) % 3], p[:, (axis + 2) % 3] = a.ravel(), b.ravel()
            # The innermost points keep the face's own direction, so its middle stays flat
            nrm = (np.abs(p) - 0.5 / (2 * steps + 1)) * np.sign(p)
            nrm /= np.linalg.norm(nrm, axis=1, keepdims=True)
            base = len(vertices) * n * n
            vertices.append((half - radius) * np.sign(p) + nrm * radius)
            normals.append(nrm)
            for i in range(n - 1):
                for j in range(n - 1):
                    q = [base + i * n + j, base + (i + 1) * n + j, base + (i + 1) * n + j + 1, base + i * n + j + 1]
                    faces += [[q[0], q[1], q[2]], [q[0], q[2], q[3]]] if sign > 0 else [[q[0], q[2], q[1]], [q[0], q[3], q[2]]]
    v, nr = np.vstack(vertices), np.vstack(normals)
    if any(turn):
        m = trimesh.transformations.euler_matrix(*np.radians(turn))[:3, :3]
        v, nr = v @ m.T, nr @ m.T
    return _finish(v + np.asarray(pos, dtype=float), np.asarray(faces), nr, material)


def turned(profile: Sequence[Tuple[float, float]], pos: Vec, material: str, sections: int = 24, squash: float = 1.0) -> trimesh.Trimesh:
    """
    A solid of revolution about y from (radius, height) points, bottom to top. Corners sharper than
    40 degrees stay crisp. `squash` scales the depth, for oval parts.
    """
    pts = [(max(r, 0.0), y) for r, y in profile]
    slopes = []
    for (r0, y0), (r1, y1) in zip(pts, pts[1:]):
        length = math.hypot(r1 - r0, y1 - y0) or 1.0
        slopes.append(((y1 - y0) / length, -(r1 - r0) / length))

    def blend(i: int, j: int) -> Tuple[float, float]:
        if not 0 <= j < len(slopes) or slopes[i][0] * slopes[j][0] + slopes[i][1] * slopes[j][1] < math.cos(math.radians(40)):
            return slopes[i]
        s = (slopes[i][0] + slopes[j][0], slopes[i][1] + slopes[j][1])
        k = math.hypot(*s) or 1.0
        return s[0] / k, s[1] / k

    angles = np.linspace(0, 2 * math.pi, sections + 1)
    cos, sin = np.cos(angles), np.sin(angles)
    vertices, normals, faces = [], [], []
    for i in range(len(pts) - 1):
        base = sum(len(v) for v in vertices)
        for (r, y), (nr, ny) in ((pts[i], blend(i, i - 1)), (pts[i + 1], blend(i, i + 1))):
            vertices.append(np.column_stack([r * cos, np.full_like(cos, y), r * sin * squash]))
            nn = np.column_stack([nr * cos, np.full_like(cos, ny), nr * sin / squash])
            normals.append(nn / np.maximum(np.linalg.norm(nn, axis=1, keepdims=True), 1e-9))
        for k in range(sections):
            a, b, c, d = base + k, base + k + 1, base + sections + 1 + k, base + sections + 2 + k
            if pts[i][0] > 1e-6:
                faces.append([a, c, b])
            if pts[i + 1][0] > 1e-6:
                faces.append([b, c, d])
    return _finish(np.vstack(vertices) + np.asarray(pos, dtype=float), np.asarray(faces), np.vstack(normals), material)


def cylinder(radius: float, height: float, pos: Vec, material: str, bevel: float = 0.004, sections: int = 24) -> trimesh.Trimesh:
    """Upright, centred on `pos`, with slightly rounded rims."""
    b, h = min(bevel, radius * 0.5, height * 0.4), height / 2
    return turned([(0, -h), (radius - b, -h), (radius, -h + b), (radius, h - b), (radius - b, h), (0, h)], pos, material, sections)


def tube(points: Sequence[Vec], radius: float, material: str, sections: int = 10) -> List[trimesh.Trimesh]:
    """Round bar through the points, with ball joints at the bends."""
    out = []
    for a, b in zip(points, points[1:]):
        p, q = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
        length = float(np.linalg.norm(q - p))
        bar = turned([(0, 0), (radius, 0), (radius, length), (0, length)], (0, 0, 0), material, sections)
        normals = bar.vertex_normals.copy()
        rot = trimesh.geometry.align_vectors([0, 1, 0], (q - p) / length)[:3, :3]
        out.append(_finish(bar.vertices @ rot.T + p, bar.faces, normals @ rot.T, material))
    for p in points[1:-1]:
        arc = [(radius * math.cos(t), radius * math.sin(t)) for t in np.linspace(-math.pi / 2, math.pi / 2, 7)]
        out.append(turned(arc, tuple(p), material, sections))  # type: ignore[arg-type]
    return out


def cushion(size: Vec, pos: Vec, material: str, turn: Vec = (0, 0, 0), steps: int = 10) -> trimesh.Trimesh:
    """A soft pillow: full in the middle and pinched to a seam around the edge."""
    n = steps + 1
    line = np.sin(np.linspace(-math.pi / 2, math.pi / 2, n))
    a, b = np.meshgrid(line, line, indexing="ij")
    puff = np.sqrt(np.clip((1 - np.abs(a) ** 2.6) * (1 - np.abs(b) ** 2.6), 0, 1)) / 2
    # The sides of a stuffed cover draw in between its corners
    x, z = a * (1 - 0.05 * (1 - b * b)) / 2, b * (1 - 0.05 * (1 - a * a)) / 2
    top = np.column_stack([x.ravel(), puff.ravel(), z.ravel()]) * np.asarray(size)
    bottom = top * [1, -1, 1]
    faces = []
    for i in range(n - 1):
        for j in range(n - 1):
            q = [i * n + j, i * n + j + 1, (i + 1) * n + j + 1, (i + 1) * n + j]
            faces += [[q[0], q[1], q[2]], [q[0], q[2], q[3]]]
            faces += [[n * n + q[0], n * n + q[2], n * n + q[1]], [n * n + q[0], n * n + q[3], n * n + q[2]]]
    v = np.vstack([top, bottom])
    nr = smooth_normals(v, np.asarray(faces))
    m = trimesh.transformations.euler_matrix(*np.radians(turn))[:3, :3]
    return _finish(v @ m.T + np.asarray(pos, dtype=float), np.asarray(faces), nr @ m.T, material)


def leaf(root: Vec, heading: float, length: float, width: float, rise: float, droop: float, material: str) -> trimesh.Trimesh:
    """A pointed leaf growing from `root`, folded along its middle and bending down towards the tip."""
    steps = 6
    out, side = np.array([math.cos(heading), 0, math.sin(heading)]), np.array([-math.sin(heading), 0, math.cos(heading)])
    rows = []
    for i in range(steps + 1):
        t = i / steps
        mid = np.asarray(root) + out * length * t * math.cos(rise * (1 - t * 0.4)) + np.array([0, length * (math.sin(rise) * t - droop * t * t), 0])
        w = width / 2 * math.sin(math.pi * min(1.0, 0.08 + 0.92 * t) ** 0.8)
        rows.append([mid - side * w + [0, w * 0.35, 0], mid, mid + side * w + [0, w * 0.35, 0]])
    v = np.asarray(rows).reshape(-1, 3)
    faces = []
    for i in range(steps):
        for j in range(2):
            a, b, c, d = 3 * i + j, 3 * i + j + 1, 3 * i + j + 3, 3 * i + j + 4
            faces += [[a, b, d], [a, d, c]]
    # Both sides are modelled, so it looks right from below as well
    front = smooth_normals(v, np.asarray(faces))
    both = faces + [[a + len(v), c + len(v), b + len(v)] for a, b, c in faces]
    return _finish(np.vstack([v, v]), np.asarray(both), np.vstack([front, -front]), material)


def stretched(mesh: trimesh.Trimesh, above: float, factor: float) -> trimesh.Trimesh:
    """The mesh made taller, or lower, above the given height."""
    v, n = mesh.vertices.copy(), mesh.vertex_normals.copy()
    v[:, 1] = above + (v[:, 1] - above) * factor
    n[:, 1] /= factor
    n /= np.linalg.norm(n, axis=1, keepdims=True)
    return _finish(v, mesh.faces.copy(), n, mesh.visual.material.name.removeprefix("furniture_"))


def join(parts: Sequence[trimesh.Trimesh]) -> List[trimesh.Trimesh]:
    """One mesh per material, so a piece of furniture takes a few draw calls instead of dozens."""
    groups: Dict[str, List[trimesh.Trimesh]] = {}
    for p in parts:
        groups.setdefault(p.visual.material.name, []).append(p)
    out = []
    for name, members in groups.items():
        offsets = np.cumsum([0] + [len(m.vertices) for m in members[:-1]])
        out.append(_finish(
            np.vstack([m.vertices for m in members]),
            np.vstack([np.asarray(m.faces) + o for m, o in zip(members, offsets)]),
            np.vstack([m.vertex_normals for m in members]),
            name.removeprefix("furniture_"),
        ))
    return out


def lofted(rings: Sequence[Tuple[float, float, float]], pos: Vec, material: str, sections: int = 56) -> trimesh.Trimesh:
    """Rounded-rectangle outlines (half width, half depth, height) joined into one smooth skin."""
    t = np.linspace(0, 2 * math.pi, sections, endpoint=False)
    e = 0.42  # 1 would be an ellipse, 0 a rectangle
    ox, oz = np.sign(np.cos(t)) * np.abs(np.cos(t)) ** e, np.sign(np.sin(t)) * np.abs(np.sin(t)) ** e
    v = np.vstack([np.column_stack([a * ox, np.full(sections, y), b * oz]) for a, b, y in rings])
    faces = []
    for i in range(len(rings) - 1):
        for k in range(sections):
            a, b = i * sections + k, i * sections + (k + 1) % sections
            c, d = a + sections, b + sections
            faces += [[a, c, b], [b, c, d]]
    f = np.asarray(faces)
    return _finish(v + np.asarray(pos, dtype=float), f, smooth_normals(v, f), material)
