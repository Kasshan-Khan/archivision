"""
Export the reconstructed scene (plus customization and furniture) to GLB, GLTF or OBJ.

The exported scene keeps a stable hierarchy and named materials so it can be edited
in Blender / Unity / Unreal:

    archivision_model
      structure/  foundation_slab, walls, roof
      openings/   door leaves + frames, window glass + frames
      rooms/      floor and ceiling surfaces, named after their rooms
      furniture/  one node per furniture part
"""
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np
import trimesh
from trimesh.exchange.gltf import export_glb, export_gltf
from trimesh.transformations import rotation_matrix, translation_matrix
from trimesh.visual.material import PBRMaterial

from app.geometry.furniture_assets import build_furniture_parts
from app.geometry.mesh import linear_color
from app.schemas.project import ModelCustomization

FLOOR_ROUGHNESS = {"hardwood": 0.5, "tile": 0.3, "marble": 0.15, "carpet": 0.97, "concrete": 0.85}
RGBA = Tuple[int, int, int, int]

GROUPS = ("structure", "openings", "rooms", "furniture")


def _hex_to_rgba(hex_str: str, alpha: int = 255) -> RGBA:
    h = hex_str.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6:
        return (220, 220, 220, alpha)
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), alpha)


class _MaterialLibrary:
    """Named PBR materials shared between meshes (one glTF material per name)."""

    def __init__(self) -> None:
        self._cache: Dict[str, PBRMaterial] = {}

    def get(self, name: str, rgba: RGBA, roughness: float = 0.8, metallic: float = 0.0) -> PBRMaterial:
        key = f"{name}:{rgba}"
        if key not in self._cache:
            self._cache[key] = PBRMaterial(
                name=name,
                baseColorFactor=linear_color(rgba),
                roughnessFactor=roughness,
                metallicFactor=metallic,
                alphaMode="BLEND" if rgba[3] < 255 else "OPAQUE",
                doubleSided=True,
            )
        return self._cache[key]


def _apply_material(mesh: trimesh.Trimesh, material: PBRMaterial) -> trimesh.Trimesh:
    mesh.visual = trimesh.visual.TextureVisuals(material=material)
    return mesh


def _transformed_box(size: List[float], position: List[float], rotation_y: float = 0.0) -> trimesh.Trimesh:
    mesh = trimesh.creation.box(extents=size)
    if abs(rotation_y) > 1e-6:
        mesh.apply_transform(rotation_matrix(rotation_y, [0, 1, 0]))
    mesh.apply_transform(translation_matrix(position))
    return mesh


def _local_box(size: List[float], local_offset: List[float], position: List[float], rotation_y: float) -> trimesh.Trimesh:
    """Box offset in the opening's local frame (x along the wall), then placed in world space."""
    mesh = trimesh.creation.box(extents=size)
    mesh.apply_transform(translation_matrix(local_offset))
    if abs(rotation_y) > 1e-6:
        mesh.apply_transform(rotation_matrix(rotation_y, [0, 1, 0]))
    mesh.apply_transform(translation_matrix(position))
    return mesh


def _mesh_from_indexed(vertices: List[float], indices: List[int]) -> trimesh.Trimesh:
    verts = np.asarray(vertices, dtype=np.float64).reshape(-1, 3)
    faces = np.asarray(indices, dtype=np.int64).reshape(-1, 3)
    return trimesh.Trimesh(vertices=verts, faces=faces, process=False)


def _surface_mesh(vertices_2d: List[List[float]], indices: List[int], y: float, flip: bool) -> trimesh.Trimesh:
    verts = np.array([[p[0], y, p[1]] for p in vertices_2d], dtype=np.float64)
    faces = np.asarray(indices, dtype=np.int64).reshape(-1, 3)
    if flip:
        faces = faces[:, ::-1]
    return trimesh.Trimesh(vertices=verts, faces=faces, process=False)


def build_trimesh_scene(scene_data: Dict[str, Any], custom: ModelCustomization) -> trimesh.Scene:
    scene = trimesh.Scene()
    root = "archivision_model"
    scene.graph.update(frame_from=scene.graph.base_frame, frame_to=root)
    for g in GROUPS:
        scene.graph.update(frame_from=root, frame_to=g)

    mats = _MaterialLibrary()
    wall_rough = {"plaster": 0.85, "brick": 0.92, "concrete": 0.88, "wood_panel": 0.55}.get(custom.wall_material, 0.85)

    m_ext = mats.get(f"wall_exterior_{custom.wall_material}", _hex_to_rgba(custom.exterior_wall_color), wall_rough)
    m_int = mats.get(f"wall_interior_{custom.wall_material}", _hex_to_rgba(custom.wall_color), wall_rough)
    m_railing = mats.get("railing", _hex_to_rgba(custom.window_frame_color), 0.4, 0.6)
    m_ceiling = mats.get("ceiling", _hex_to_rgba(custom.ceiling_color), 0.9)
    m_door = mats.get(f"door_{custom.door_style}", _hex_to_rgba(custom.door_color), 0.5)
    m_frame = mats.get("window_frame", _hex_to_rgba(custom.window_frame_color), 0.4, 0.3)
    m_glass = mats.get("glass", (170, 215, 240, 90), 0.05, 0.1)
    m_slab = mats.get("foundation_concrete", (140, 140, 145, 255), 0.9)
    m_roof = mats.get("roof", _hex_to_rgba(custom.roof_color), 0.75)

    def add(mesh: trimesh.Trimesh, material: PBRMaterial, name: str, group: str) -> None:
        _apply_material(mesh, material)
        scene.add_geometry(mesh, node_name=name, geom_name=name, parent_node_name=group)

    # Structure ---------------------------------------------------------------
    slab = scene_data.get("slab")
    if slab:
        if "vertices" in slab:
            add(_mesh_from_indexed(slab["vertices"], slab["indices"]), m_slab, "foundation_slab", "structure")
        else:
            add(_transformed_box(slab["size"], slab["position"]), m_slab, "foundation_slab", "structure")

    for w in scene_data.get("walls", []):
        mat = m_ext if w.get("is_exterior") else m_int
        if "vertices" in w and "indices" in w:
            mesh = _mesh_from_indexed(w["vertices"], w["indices"])
        else:
            mesh = _transformed_box(w["size"], w["position"], w.get("rotation_y", 0.0))
        add(mesh, mat, w["id"], "structure")

    roof = scene_data.get("roof")
    if roof and "vertices" in roof:
        add(_mesh_from_indexed(roof["vertices"], roof["indices"]), m_roof, "roof", "structure")

        if roof.get("gables"):
            add(_mesh_from_indexed(roof["gables"]["vertices"], roof["gables"]["indices"]), m_ext, "roof_gables", "structure")

    for low in scene_data.get("lower_roofs", []):
        add(_mesh_from_indexed(low["vertices"], low["indices"]), m_slab if low.get("terrace") else m_roof, low["id"], "structure")
        if low.get("gables"):
            add(_mesh_from_indexed(low["gables"]["vertices"], low["gables"]["indices"]), m_ext, f"{low['id']}_gables", "structure")

    for col in scene_data.get("columns", []):
        add(_mesh_from_indexed(col["vertices"], col["indices"]), m_ext, col["id"], "structure")

    for rail in scene_data.get("railings", []):
        add(_mesh_from_indexed(rail["vertices"], rail["indices"]), m_railing, rail["id"], "structure")

    for deck in scene_data.get("storey_slabs", []):
        add(_mesh_from_indexed(deck["vertices"], deck["indices"]), m_slab, deck["id"], "structure")

    for st in scene_data.get("staircases", []):
        if st.get("vertices"):
            add(_mesh_from_indexed(st["vertices"], st["indices"]), m_slab, st["id"], "structure")

    # Openings ----------------------------------------------------------------
    for d in scene_data.get("doors", []):
        w, h, t = d["size"]
        pos, rot = d["position"], d.get("rotation_y", 0.0)
        if d.get("style") == "opening":
            continue
        add(_local_box([w * 0.92, h * 0.97, 0.045], [0, -h * 0.015, 0], pos, rot), m_door, f"{d['id']}_leaf", "openings")
        for side in (-1, 1):
            add(_local_box([0.05, h, t], [side * (w * 0.5 - 0.025), 0, 0], pos, rot), m_door, f"{d['id']}_jamb_{'l' if side < 0 else 'r'}", "openings")
        add(_local_box([w, 0.05, t], [0, h * 0.5 - 0.025, 0], pos, rot), m_door, f"{d['id']}_head", "openings")

    for win in scene_data.get("windows", []):
        w, h, t = win["size"]
        pos, rot = win["position"], win.get("rotation_y", 0.0)
        add(_local_box([w * 0.96, h * 0.92, 0.02], [0, 0, 0], pos, rot), m_glass, f"{win['id']}_glass", "openings")
        add(_local_box([w, 0.06, t], [0, -h * 0.5 + 0.03, 0], pos, rot), m_frame, f"{win['id']}_frame_bottom", "openings")
        add(_local_box([w, 0.06, t], [0, h * 0.5 - 0.03, 0], pos, rot), m_frame, f"{win['id']}_frame_top", "openings")
        for side in (-1, 1):
            add(_local_box([0.05, h, t], [side * (w * 0.5 - 0.025), 0, 0], pos, rot), m_frame, f"{win['id']}_frame_{'l' if side < 0 else 'r'}", "openings")

    # Rooms -------------------------------------------------------------------
    for fl in scene_data.get("floors", []):
        v2d, idx = fl.get("vertices_2d", []), fl.get("indices", [])
        if len(v2d) >= 3 and len(idx) >= 3:
            safe = "".join(c if c.isalnum() else "_" for c in str(fl.get("name", fl["id"])))
            finish = custom.room_finishes.get(fl["room_id"])
            material = (finish and finish.floor_material) or custom.floor_material
            colour = (finish and finish.floor_color) or custom.floor_color
            m_floor = mats.get(f"floor_{material}", _hex_to_rgba(colour), FLOOR_ROUGHNESS.get(material, 0.6))
            add(_surface_mesh(v2d, idx, fl.get("y", 0.015), flip=False), m_floor, f"floor_{safe}_{fl['id']}", "rooms")
    for face in scene_data.get("wall_faces", []):
        finish = custom.room_finishes.get(face["room_id"])
        if finish and finish.wall_color:
            m_paint = mats.get("wall_paint", _hex_to_rgba(finish.wall_color), wall_rough)
            add(_mesh_from_indexed(face["vertices"], face["indices"]), m_paint, face["id"], "rooms")
    for ce in scene_data.get("ceilings", []):
        v2d, idx = ce.get("vertices_2d", []), ce.get("indices", [])
        if len(v2d) >= 3 and len(idx) >= 3:
            finish = custom.room_finishes.get(ce["room_id"])
            m_top = mats.get("ceiling", _hex_to_rgba(finish.ceiling_color), 0.9) if finish and finish.ceiling_color else m_ceiling
            add(_surface_mesh(v2d, idx, ce.get("y", 2.8), flip=True), m_top, ce["id"], "rooms")

    # Furniture (keeps each asset part's own colours) --------------------------
    # Furniture heights are relative to the storey its room is on
    storey = scene_data.get("wall_height", 0.0) + scene_data.get("floor_thickness", 0.0)
    bases = {s["floor"]: s["base"] for s in scene_data.get("storeys", [])}
    room_floor: Dict[str, int] = {}
    for fl in scene_data.get("floors", []):
        room_floor[fl["room_id"]] = min(fl["floor"], room_floor.get(fl["room_id"], fl["floor"]))
    for item in custom.furniture:
        level = room_floor.get(item.room_id, 0)
        base = bases.get(level, level * storey)
        placed = [item.position[0], item.position[1] + base, item.position[2]]
        for p_idx, part in enumerate(build_furniture_parts(item.kind)):
            m = part.copy()
            if abs(item.rotation_y) > 1e-6:
                m.apply_transform(rotation_matrix(item.rotation_y, [0, 1, 0]))
            m.apply_transform(translation_matrix(placed))
            name = f"{item.id}_{item.kind}_p{p_idx}"
            scene.add_geometry(m, node_name=name, geom_name=name, parent_node_name="furniture")

    return scene


def export_model_file(
    scene_data: Dict[str, Any],
    custom: ModelCustomization,
    out_path: Path,
    fmt: str,
) -> Path:
    fmt_lower = fmt.lower()
    if fmt_lower not in ("glb", "gltf", "obj"):
        raise ValueError(f"Unsupported export format: {fmt}")
    scene = build_trimesh_scene(scene_data, custom)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    if fmt_lower == "glb":
        out_path.write_bytes(export_glb(scene))
    elif fmt_lower == "gltf":
        # Embed buffers as data URIs so the single .gltf file is self-contained
        files = export_gltf(scene, embed_buffers=True)
        out_path.write_bytes(files["model.gltf"])
    else:
        # OBJ has no hierarchy; materials are written inline only when an .mtl is
        # requested, so export geometry with vertex groups per object name.
        data = scene.export(file_type="obj", include_texture=False)
        out_path.write_text(data if isinstance(data, str) else data.decode("utf-8"), encoding="utf-8")
    return out_path
