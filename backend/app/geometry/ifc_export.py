"""
IFC4 export (ISO 10303-21 text) for BIM programs such as Revit, ArchiCAD or BlenderBIM.

Walls, slabs, columns, doors, windows and rooms are written as real building elements with their
own profile, openings and quantities, not as loose triangles. Stairs, railings, pitched roofs and
furniture have no simple profile and are written as triangulated solids.

IFC axes: x right, y up the drawing, z up. The scene has y up and z down the drawing.
"""
import math
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np
from shapely import set_precision
from shapely.geometry import LineString, Polygon
from shapely.geometry.polygon import orient
from shapely.ops import unary_union

from app.geometry.furniture_assets import build_furniture_parts
from app.geometry.mesh import polygons
from app.geometry.plan_symbols import door_leaves
from app.geometry.quantities import compute_quantities
from app.geometry.reconstructor import open_air_rooms
from app.schemas.iar import IARModel
from app.schemas.project import ModelCustomization

NAMESPACE = uuid.UUID("5f0d1b0e-2f1c-4c55-9a57-0b1f3a2d7c11")
GUID_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_$"
STAIR_TYPES = {
    "straight": "STRAIGHT_RUN_STAIR", "l_shaped": "QUARTER_TURN_STAIR", "u_shaped": "HALF_TURN_STAIR", "spiral": "SPIRAL_STAIR",
}
# Furniture kinds that are building services or have a type of their own in IFC
FURNITURE_CLASSES = {
    "single_bed": ("IFCFURNITURE", "BED"), "double_bed": ("IFCFURNITURE", "BED"), "bed": ("IFCFURNITURE", "BED"),
    "desk": ("IFCFURNITURE", "DESK"), "chair": ("IFCFURNITURE", "CHAIR"), "dining_chair": ("IFCFURNITURE", "CHAIR"),
    "armchair": ("IFCFURNITURE", "CHAIR"), "sofa": ("IFCFURNITURE", "SOFA"), "coffee_table": ("IFCFURNITURE", "TABLE"),
    "dining_table": ("IFCFURNITURE", "TABLE"), "bookshelf": ("IFCFURNITURE", "SHELF"),
    "toilet": ("IFCSANITARYTERMINAL", "TOILETPAN"), "washbasin": ("IFCSANITARYTERMINAL", "WASHHANDBASIN"),
    "shower": ("IFCSANITARYTERMINAL", "SHOWER"), "bathtub": ("IFCSANITARYTERMINAL", "BATH"),
    "ceiling_light": ("IFCLIGHTFIXTURE", "NOTDEFINED"),
}


class Ref(int):
    """The number of another line of the file."""


class Enum(str):
    pass


class Typed(tuple):
    """A value that names its type, such as IFCLABEL('x')."""


def guid(*parts: Any) -> str:
    """A GlobalId that stays the same every time the same element is exported."""
    number = uuid.uuid5(NAMESPACE, "/".join(str(p) for p in parts)).int
    out = ""
    for _ in range(22):
        number, digit = divmod(number, 64)
        out = GUID_CHARS[digit] + out
    return out


def _text(value: str) -> str:
    out, wide = "", ""
    for ch in value:
        if 32 <= ord(ch) < 127:
            out += (f"\\X2\\{wide}\\X0\\" if wide else "") + {"'": "''", "\\": "\\\\"}.get(ch, ch)
            wide = ""
        elif ord(ch) >= 32:
            wide += ch.encode("utf-16-be").hex().upper()
    return "'" + out + (f"\\X2\\{wide}\\X0\\" if wide else "") + "'"


def _real(value: float) -> str:
    text = f"{value:.5f}".rstrip("0")
    return "0." if text in ("-0.", "0.") else text


def _value(v: Any) -> str:
    if v is None:
        return "$"
    if v is Ellipsis:
        return "*"
    if isinstance(v, Ref):
        return f"#{int(v)}"
    if isinstance(v, bool):
        return ".T." if v else ".F."
    if isinstance(v, Enum):
        return f".{v}."
    if isinstance(v, str):
        return _text(v)
    if isinstance(v, Typed):
        return f"{v[0]}({_value(v[1])})"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, (float, np.floating)):
        return _real(float(v))
    return "(" + ",".join(_value(x) for x in v) + ")"


Pt = Tuple[float, float]


class _File:
    """Collects the lines of the file, and shares those that repeat."""

    def __init__(self) -> None:
        self.lines: List[str] = []
        self._shared: Dict[str, Ref] = {}

    def add(self, kind: str, *args: Any) -> Ref:
        self.lines.append(f"{kind}({','.join(_value(a) for a in args)})")
        return Ref(len(self.lines))

    def shared(self, kind: str, *args: Any) -> Ref:
        line = f"{kind}({','.join(_value(a) for a in args)})"
        if line not in self._shared:
            self.lines.append(line)
            self._shared[line] = Ref(len(self.lines))
        return self._shared[line]

    def point(self, *xyz: float) -> Ref:
        return self.shared("IFCCARTESIANPOINT", [float(v) for v in xyz])

    def direction(self, *xyz: float) -> Ref:
        return self.shared("IFCDIRECTION", [float(v) for v in xyz])

    def axes(self, origin: Sequence[float] = (0, 0, 0), x: Optional[Sequence[float]] = None) -> Ref:
        up = self.direction(0, 0, 1) if x else None
        return self.shared("IFCAXIS2PLACEMENT3D", self.point(*origin), up, self.direction(*x) if x else None)


class _Building:
    def __init__(self, name: str, iar: IARModel, scene: Dict[str, Any], custom: ModelCustomization, key: str) -> None:
        self.f = _File()
        self.iar, self.scene, self.custom, self.key = iar, scene, custom, key
        self.cx, self.cz = scene["center_offset"]
        self.floors = scene["num_floors"]
        self.contained: Dict[int, List[Ref]] = {f: [] for f in range(self.floors)}
        self.spaces: Dict[int, List[Ref]] = {f: [] for f in range(self.floors)}
        self.net = {(r["room_id"], r["floor"]): r for r in compute_quantities(iar, scene)["rooms"]}
        f = self.f

        person = f.add("IFCPERSON", None, "ArchiVision user", None, None, None, None, None, None)
        firm = f.add("IFCORGANIZATION", None, "ArchiVision", None, None, None)
        author = f.add("IFCPERSONANDORGANIZATION", person, firm, None)
        app = f.add("IFCAPPLICATION", firm, "1.1", "ArchiVision", "ArchiVision")
        now = int(datetime.now(timezone.utc).timestamp())
        self.owner = f.add("IFCOWNERHISTORY", author, app, None, None, None, None, None, now)
        units = f.add("IFCUNITASSIGNMENT", [
            f.add("IFCSIUNIT", ..., Enum(kind), None, Enum(unit))
            for kind, unit in (
                ("LENGTHUNIT", "METRE"), ("AREAUNIT", "SQUARE_METRE"), ("VOLUMEUNIT", "CUBIC_METRE"), ("PLANEANGLEUNIT", "RADIAN"),
            )
        ])
        model = f.add("IFCGEOMETRICREPRESENTATIONCONTEXT", None, "Model", 3, 0.00001, f.axes(), None)
        self.body = f.add(
            "IFCGEOMETRICREPRESENTATIONSUBCONTEXT", "Body", "Model", ..., ..., ..., ..., model, None, Enum("MODEL_VIEW"), None
        )
        self.axis = f.add(
            "IFCGEOMETRICREPRESENTATIONSUBCONTEXT", "Axis", "Model", ..., ..., ..., ..., model, None, Enum("GRAPH_VIEW"), None
        )
        project = f.add("IFCPROJECT", self.guid("project"), self.owner, name, None, None, name, None, [model], units)
        origin = f.add("IFCLOCALPLACEMENT", None, f.axes())
        site = f.add("IFCSITE", self.guid("site"), self.owner, "Site", None, None, origin, None, None, Enum("ELEMENT"), None, None, None, None, None)
        place = f.add("IFCLOCALPLACEMENT", origin, f.axes())
        building = f.add("IFCBUILDING", self.guid("building"), self.owner, name, None, None, place, None, None, Enum("ELEMENT"), None, None, None)
        self.bases = [s["base"] for s in scene["storeys"]]
        self.places = [f.add("IFCLOCALPLACEMENT", place, f.axes((0, 0, b))) for b in self.bases]
        self.storeys = [
            f.add("IFCBUILDINGSTOREY", self.guid("storey", n), self.owner, f"Floor {n + 1}", None, None, self.places[n], None, None, Enum("ELEMENT"), b)
            for n, b in enumerate(self.bases)
        ]
        self.relate("IFCRELAGGREGATES", "project", project, [site])
        self.relate("IFCRELAGGREGATES", "site", site, [building])
        self.relate("IFCRELAGGREGATES", "building", building, self.storeys)
        self.properties(building, "building", "ArchiVision_Drawing", {
            "ScaleSource": iar.scale.source,
            "ScaleNote": "Sizes are approximate until the drawing scale is calibrated."
            if iar.scale.source == "estimated" else "Sizes follow the calibrated drawing scale.",
            "HeightsSource": iar.config.source,
        })

    # --- helpers ---------------------------------------------------------------------

    def guid(self, *parts: Any) -> str:
        return guid(self.key, *parts)

    def relate(self, kind: str, key: str, whole: Ref, parts: List[Ref]) -> None:
        if parts:
            self.f.add(kind, self.guid(kind, key), self.owner, None, None, whole, parts)

    def properties(self, element: Ref, key: str, name: str, values: Dict[str, Any]) -> None:
        def typed(v: Any) -> Typed:
            return Typed(("IFCBOOLEAN", v) if isinstance(v, bool) else ("IFCINTEGER", v) if isinstance(v, int)
                         else ("IFCREAL", v) if isinstance(v, float) else ("IFCLABEL", str(v)))

        props = [self.f.shared("IFCPROPERTYSINGLEVALUE", k, None, typed(v), None) for k, v in values.items()]
        pset = self.f.add("IFCPROPERTYSET", self.guid("pset", name, key), self.owner, name, None, props)
        self.f.add("IFCRELDEFINESBYPROPERTIES", self.guid("relpset", name, key), self.owner, None, None, [element], pset)

    def quantities(self, element: Ref, key: str, name: str, values: Dict[str, float]) -> None:
        def item(k: str, v: float) -> Ref:
            kind = "VOLUME" if "Volume" in k else "AREA" if "Area" in k else "LENGTH"
            return self.f.add(f"IFCQUANTITY{kind}", k, None, None, float(v), None)

        qto = self.f.add("IFCELEMENTQUANTITY", self.guid("qto", key), self.owner, name, None, None, [item(k, v) for k, v in values.items()])
        self.f.add("IFCRELDEFINESBYPROPERTIES", self.guid("relqto", key), self.owner, None, None, [element], qto)

    def origin_of(self, element: Any) -> Dict[str, Any]:
        """Where the program got an element from, so nobody takes a guess for a measurement."""
        return {"Source": element.source, "Confidence": round(float(getattr(element, "confidence", 1.0)), 2)}

    def style(self, name: str, colour: str, transparency: float = 0.0) -> Ref:
        h = colour.lstrip("#")
        h = "".join(c * 2 for c in h) if len(h) == 3 else h
        rgb = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)] if len(h) == 6 else [0.8, 0.8, 0.8]
        return self.rgb_style(name, rgb, transparency)

    def rgb_style(self, name: str, rgb: Sequence[float], transparency: float = 0.0) -> Ref:
        f = self.f
        shade = f.shared(
            "IFCSURFACESTYLERENDERING", f.shared("IFCCOLOURRGB", None, *[float(c) for c in rgb]), float(transparency),
            None, None, None, None, None, None, Enum("NOTDEFINED"),
        )
        return f.shared("IFCSURFACESTYLE", name, Enum("BOTH"), [shade])

    def styled(self, item: Ref, style: Optional[Ref]) -> Ref:
        if style:
            self.f.add("IFCSTYLEDITEM", item, [style], None)
        return item

    def shape(self, items: List[Ref], kind: str = "SweptSolid", axis: Optional[Tuple[Pt, Pt]] = None) -> Ref:
        reps = []
        if axis:
            line = self.f.add("IFCPOLYLINE", [self.f.point(*p) for p in axis])
            reps.append(self.f.add("IFCSHAPEREPRESENTATION", self.axis, "Axis", "Curve2D", [line]))
        reps.append(self.f.add("IFCSHAPEREPRESENTATION", self.body, "Body", kind, items))
        return self.f.add("IFCPRODUCTDEFINITIONSHAPE", None, None, reps)

    def profile(self, poly: Polygon) -> Ref:
        """An outline in scene coordinates as an IFC profile."""
        def ring(coords: Iterable[Pt]) -> Ref:
            pts = [self.f.point(x, -z) for x, z in list(coords)[:-1]]
            return self.f.add("IFCPOLYLINE", [*pts, pts[0]])

        poly = orient(poly, -1.0)  # turning the drawing's y axis round reverses the direction
        outer = ring(poly.exterior.coords)
        if poly.interiors:
            return self.f.add("IFCARBITRARYPROFILEDEFWITHVOIDS", Enum("AREA"), None, outer, [ring(i.coords) for i in poly.interiors])
        return self.f.add("IFCARBITRARYCLOSEDPROFILEDEF", Enum("AREA"), None, outer)

    def extrude(self, profile: Ref, depth: float, bottom: float = 0.0, style: Optional[Ref] = None) -> Ref:
        solid = self.f.add("IFCEXTRUDEDAREASOLID", profile, self.f.axes((0, 0, bottom)), self.f.direction(0, 0, 1), float(depth))
        return self.styled(solid, style)

    def prisms(self, geom: Any, depth: float, bottom: float = 0.0, style: Optional[Ref] = None) -> List[Ref]:
        clean = set_precision(geom, 0.0001) if not geom.is_empty else geom
        return [self.extrude(self.profile(p), depth, bottom, style) for p in polygons(clean) if p.area > 0.0005]

    def block(self, x: float, y: float, z: float, w: float, d: float, h: float, style: Optional[Ref] = None) -> Ref:
        """A box that starts at (x, y, z) in the element's own axes."""
        f = self.f
        at = f.shared("IFCAXIS2PLACEMENT2D", f.point(0, 0), None)
        section = f.shared("IFCRECTANGLEPROFILEDEF", Enum("AREA"), None, at, float(w), float(d))
        solid = f.add("IFCEXTRUDEDAREASOLID", section, f.axes((x + w / 2, y + d / 2, z)), f.direction(0, 0, 1), float(h))
        return self.styled(solid, style)

    def triangles(self, vertices: Any, indices: Any, base: float, style: Optional[Ref] = None) -> Ref:
        v = np.asarray(vertices, dtype=float).reshape(-1, 3)
        v = np.round(np.column_stack([v[:, 0], -v[:, 2], v[:, 1] - base]), 4)
        points, where = np.unique(v, axis=0, return_inverse=True)
        faces = where.reshape(-1)[np.asarray(indices, dtype=int).reshape(-1, 3)]
        faces = faces[(faces[:, 0] != faces[:, 1]) & (faces[:, 1] != faces[:, 2]) & (faces[:, 0] != faces[:, 2])] + 1
        coords = self.f.add("IFCCARTESIANPOINTLIST3D", points.tolist())
        return self.styled(self.f.add("IFCTRIANGULATEDFACESET", coords, None, None, faces.tolist(), None), style)

    def element(
        self, kind: str, key: Tuple[Any, ...], floor: int, name: str, shape: Optional[Ref], *rest: Any,
        place: Optional[Ref] = None, tag: Optional[str] = None, contain: bool = True, object_type: Optional[str] = None,
    ) -> Ref:
        ref = self.f.add(kind, self.guid(*key), self.owner, name, None, object_type, place or self.places[floor], shape, tag, *rest)
        if contain:
            self.contained[floor].append(ref)
        return ref

    # --- building elements -------------------------------------------------------------

    def centred(self, p: Pt) -> Pt:
        return p[0] - self.cx, p[1] - self.cz

    def walls(self, floor: int) -> Any:
        """Writes a storey's walls with their openings, doors and windows. Returns what walls and railings cover."""
        cfg, custom = self.iar.config, self.custom
        plaster = self.style("Inside wall", custom.wall_color)
        facade = self.style("Outside wall", custom.exterior_wall_color)
        openings: Dict[str, List[Tuple[str, Any, Dict[str, Any]]]] = {}
        for kind in ("doors", "windows"):
            built = {m["id"]: m for m in self.scene[kind] if m["floor"] == floor}
            for op in self.iar.storey(kind, floor):
                if f"{op.id}_f{floor}" in built:
                    openings.setdefault(op.wall_id, []).append((kind, op, built[f"{op.id}_f{floor}"]))

        done: Any = Polygon()
        railings: List[Any] = []
        walls = [w for w in self.iar.storey("walls", floor) if math.dist(w.start, w.end) >= 0.05]
        # Outside walls run through at corners and junctions; the others stop at them
        for w in sorted(walls, key=lambda w: (w.kind != "wall", not w.is_exterior, -w.thickness)):
            a, b = self.centred(w.start), self.centred(w.end)
            strip = LineString([a, b]).buffer(w.thickness / 2, cap_style=3, join_style=2)
            if w.kind == "railing":
                railings.append(strip)  # written with the other railings
                continue
            own = strip.difference(done)
            done = unary_union([done, strip])
            low = w.kind == "low_wall"
            height = cfg.railing_height if low else cfg.storey_wall_height(floor)
            solids = self.prisms(own, height, 0.0, facade if w.is_exterior or low else plaster)
            if not solids:
                continue
            key = ("wall", w.id, floor)
            name = f"{'Low wall' if low else 'Outside wall' if w.is_exterior else 'Inside wall'} {w.id}"
            wall = self.element(
                "IFCWALL", key, floor, name, self.shape(solids, axis=((a[0], -a[1]), (b[0], -b[1]))),
                Enum("PARAPET" if low else "STANDARD"), tag=w.id,
            )
            self.properties(wall, f"{w.id}/{floor}", "Pset_WallCommon", {"IsExternal": bool(w.is_exterior or low)})
            self.properties(wall, f"{w.id}/{floor}", "ArchiVision_Origin", self.origin_of(w))
            mine = openings.get(w.id, [])
            cut = sum(m["size"][0] * m["size"][1] for _, _, m in mine)
            length = math.dist(a, b)
            self.quantities(wall, f"{w.id}/{floor}", "Qto_WallBaseQuantities", {
                "Length": length, "Width": w.thickness, "Height": height,
                "GrossSideArea": length * height, "NetSideArea": max(0.0, length * height - cut),
                "GrossVolume": own.area * height, "NetVolume": max(0.0, own.area * height - cut * w.thickness),
            })
            for kind, op, built in mine:
                self.opening(wall, w, kind, op, built, floor)
        return unary_union([done, *railings])

    def opening(self, wall: Ref, w: Any, kind: str, op: Any, built: Dict[str, Any], floor: int) -> None:
        f = self.f
        (width, height, _), (px, py, pz) = built["size"], built["position"]
        sill = py - height / 2 - self.bases[floor]
        length = math.dist(w.start, w.end)
        x_axis = ((w.end[0] - w.start[0]) / length, -(w.end[1] - w.start[1]) / length)
        operation = "NOTDEFINED"
        if kind == "doors":
            leaves = door_leaves(w, op)
            if op.style == "garage":
                operation = "ROLLINGUP"
            elif op.swing_direction == "sliding":
                operation = "DOUBLE_DOOR_SLIDING"
            elif leaves:
                # IFC measures a door's hand looking along the direction in which it opens
                hinge, opened, closed = leaves[0]
                away = (opened[0] - hinge[0], -(opened[1] - hinge[1]))
                if away[0] * -x_axis[1] + away[1] * x_axis[0] < 0:
                    x_axis = (-x_axis[0], -x_axis[1])
                along = (closed[0] - hinge[0]) * x_axis[0] - (closed[1] - hinge[1]) * x_axis[1]
                operation = "DOUBLE_DOOR_SINGLE_SWING" if len(leaves) == 2 else "SINGLE_SWING_LEFT" if along > 0 else "SINGLE_SWING_RIGHT"
        corner = (px - x_axis[0] * width / 2, -pz - x_axis[1] * width / 2, sill)
        place = f.add("IFCLOCALPLACEMENT", self.places[floor], f.axes(corner, (*x_axis, 0)))
        t = w.thickness
        key = (kind, op.id, floor)
        hole = self.element(
            "IFCOPENINGELEMENT", ("opening", *key), floor, f"Opening {op.id}",
            self.shape([self.block(0, -t / 2 - 0.05, 0, width, t + 0.1, height)]), Enum("OPENING"), place=place, contain=False,
        )
        f.add("IFCRELVOIDSELEMENT", self.guid("voids", *key), self.owner, None, None, wall, hole)
        if kind == "doors" and op.style == "opening":
            return

        frame, depth = 0.05, min(t, 0.12)
        if kind == "doors":
            paint = self.style("Door", self.custom.door_color)
            trim = self.style("Door frame", self.custom.door_color)
            parts = [
                self.block(0, -depth / 2, 0, frame, depth, height, trim),
                self.block(width - frame, -depth / 2, 0, frame, depth, height, trim),
                self.block(frame, -depth / 2, height - frame, width - 2 * frame, depth, frame, trim),
                self.block(frame, -0.02, 0, width - 2 * frame, 0.04, height - frame, paint),
            ]
            name = "Garage door" if op.style == "garage" else "Door"
            ref = self.element(
                "IFCDOOR", key, floor, f"{name} {op.id}", self.shape(parts), float(height), float(width),
                Enum("DOOR"), Enum(operation), None, place=place, tag=op.id,
            )
            pset = "Pset_DoorCommon"
        else:
            trim = self.style("Window frame", self.custom.window_frame_color)
            glass = self.style("Glass", "#aad7f0", 0.65)
            single = op.style in ("fixed", "picture")
            parts = [
                self.block(0, -depth / 2, 0, frame, depth, height, trim),
                self.block(width - frame, -depth / 2, 0, frame, depth, height, trim),
                self.block(frame, -depth / 2, 0, width - 2 * frame, depth, frame, trim),
                self.block(frame, -depth / 2, height - frame, width - 2 * frame, depth, frame, trim),
                self.block(frame, -0.01, frame, width - 2 * frame, 0.02, height - 2 * frame, glass),
            ]
            if not single:
                parts.append(self.block(width / 2 - 0.02, -depth / 3, frame, 0.04, depth * 2 / 3, height - 2 * frame, trim))
            ref = self.element(
                "IFCWINDOW", key, floor, f"Window {op.id}", self.shape(parts), float(height), float(width),
                Enum("WINDOW"), Enum("SINGLE_PANEL" if single else "DOUBLE_PANEL_VERTICAL"), None, place=place, tag=op.id,
            )
            pset = "Pset_WindowCommon"
        f.add("IFCRELFILLSELEMENT", self.guid("fills", *key), self.owner, None, None, hole, ref)
        self.properties(ref, f"{op.id}/{floor}", pset, {"IsExternal": bool(w.is_exterior)})
        self.properties(ref, f"{op.id}/{floor}", "ArchiVision_Origin", self.origin_of(op))

    def rooms(self, floor: int, walls: Any) -> None:
        outdoor = {r.id for r in open_air_rooms(self.iar, floor)}
        for r in self.iar.storey("rooms", floor):
            if len(r.polygon) < 3:
                continue
            clear = Polygon([self.centred(p) for p in r.polygon]).buffer(0).difference(walls)
            height = self.iar.config.storey_ceiling(floor)
            solids = self.prisms(clear, height)
            if not solids:
                continue
            space = self.f.add(
                "IFCSPACE", self.guid("space", r.id, floor), self.owner, r.id, None, None, self.places[floor], self.shape(solids),
                r.name, Enum("ELEMENT"), Enum("EXTERNAL" if r.id in outdoor else "INTERNAL"), None,
            )
            self.spaces[floor].append(space)
            net = self.net.get((r.id, floor))
            if net:
                values = {"NetFloorArea": net["area_sqm"], "GrossFloorArea": net["gross_area_sqm"], "NetPerimeter": net["perimeter_m"]}
                if r.id not in outdoor:
                    values.update({"FinishCeilingHeight": height, "NetVolume": net["volume_m3"]})
                self.quantities(space, f"{r.id}/{floor}", "Qto_SpaceBaseQuantities", values)
            self.properties(space, f"{r.id}/{floor}", "ArchiVision_Origin", {"RoomType": r.room_type, **self.origin_of(r)})

    def _outline(self, mesh: Dict[str, Any]) -> Tuple[Any, float, float]:
        """The outline and levels of a horizontal slab that is stored as a mesh."""
        v = np.asarray(mesh["vertices"], dtype=float).reshape(-1, 3)
        faces = np.asarray(mesh["indices"], dtype=int).reshape(-1, 3)
        low, high = v[:, 1].min(), v[:, 1].max()
        top = [Polygon(v[f][:, [0, 2]]) for f in faces if (v[f][:, 1] > high - 1e-4).all()]
        return unary_union([set_precision(p, 0.0001) for p in top if p.area > 1e-7]), float(low), float(high)

    def slabs_and_roofs(self) -> None:
        concrete = self.style("Concrete", "#8c8c91")
        tiles = self.style("Roof", self.custom.roof_color)
        decks = [("slab", 0, "BASESLAB", "Ground slab", self.scene["slab"], concrete)]
        decks += [(s["id"], s["floor"], "FLOOR", f"Floor slab {s['floor'] + 1}", s, concrete) for s in self.scene["storey_slabs"]]
        roof = self.scene["roof"]
        pitched = []
        if roof.get("vertices"):
            top = self.floors - 1
            if roof["type"] == "flat":
                decks.append(("roof", top, "ROOF", "Roof slab", roof, tiles))
            else:
                pitched.append(("roof", top, "Roof", roof, {"gable": "GABLE_ROOF", "hip": "HIP_ROOF"}.get(roof["type"], "NOTDEFINED")))
        for r in self.scene["lower_roofs"]:
            pitched.append((r["id"], r["floor"], "Terrace" if r["terrace"] else "Lower roof", r, "FLAT_ROOF" if r["terrace"] else "NOTDEFINED"))

        for key, floor, kind, name, mesh, style in decks:
            if not mesh.get("vertices"):
                continue
            outline, low, high = self._outline(mesh)
            solids = self.prisms(outline, high - low, low - self.bases[floor], style)
            if not solids:
                continue
            slab = self.element("IFCSLAB", ("slab", key), floor, name, self.shape(solids), Enum(kind))
            self.quantities(slab, key, "Qto_SlabBaseQuantities", {
                "Width": high - low, "NetArea": outline.area, "NetVolume": outline.area * (high - low),
            })
        for key, floor, name, mesh, kind in pitched:
            body = self.triangles(mesh["vertices"], mesh["indices"], self.bases[floor], tiles)
            self.element("IFCROOF", ("roof", key), floor, name, self.shape([body], "Tessellation"), Enum(kind))

    def stairs_railings_columns(self) -> None:
        concrete = self.style("Concrete", "#8c8c91")
        metal = self.style("Railing", self.custom.window_frame_color)
        for s in self.scene["staircases"]:
            body = self.triangles(s["vertices"], s["indices"], self.bases[s["floor"]], concrete)
            stair = self.element(
                "IFCSTAIR", ("stair", s["id"]), s["floor"], f"Stairs {s['id']}", self.shape([body], "Tessellation"), Enum(STAIR_TYPES[s["shape"]])
            )
            self.properties(stair, s["id"], "Pset_StairCommon", {"NumberOfRiser": int(s["steps"])})
        for r in self.scene["railings"]:
            body = self.triangles(r["vertices"], r["indices"], self.bases[r["floor"]], metal)
            kind = "HANDRAIL" if r["kind"] == "stairs" else "GUARDRAIL"
            railing = self.element("IFCRAILING", ("railing", r["id"]), r["floor"], f"Railing ({r['kind']})", self.shape([body], "Tessellation"), Enum(kind))
            self.quantities(railing, r["id"], "Qto_RailingBaseQuantities", {"Length": r["length_m"]})
        f = self.f
        for c in self.scene["columns"]:
            x, z = c["position"]
            at = f.shared("IFCAXIS2PLACEMENT2D", f.point(0, 0), None)
            if c["shape"] == "round":
                section = f.shared("IFCCIRCLEPROFILEDEF", Enum("AREA"), None, at, c["size"] / 2)
            else:
                section = f.shared("IFCRECTANGLEPROFILEDEF", Enum("AREA"), None, at, float(c["size"]), float(c["size"]))
            solid = f.add("IFCEXTRUDEDAREASOLID", section, f.axes((x, -z, 0)), f.direction(0, 0, 1), float(c["height"]))
            self.styled(solid, concrete)
            self.element("IFCCOLUMN", ("column", c["id"]), c["floor"], f"Column {c['id']}", self.shape([solid]), Enum("COLUMN"))

    def furniture(self) -> None:
        f = self.f
        rooms: Dict[str, Tuple[int, str]] = {}
        for fl in self.scene["floors"]:
            if fl["room_id"] not in rooms or fl["floor"] < rooms[fl["room_id"]][0]:
                rooms[fl["room_id"]] = (fl["floor"], fl["name"])
        models: Dict[str, Ref] = {}
        for item in self.custom.furniture:
            if item.kind not in models:
                parts = []
                for mesh in build_furniture_parts(item.kind):
                    colour = np.asarray(mesh.visual.material.baseColorFactor, dtype=float)[:3] / 255
                    screen = np.where(colour <= 0.0031308, colour * 12.92, 1.055 * np.power(colour, 1 / 2.4) - 0.055)
                    parts.append(self.triangles(mesh.vertices, mesh.faces, 0.0, self.rgb_style(mesh.visual.material.name, screen.tolist())))
                shape = f.add("IFCSHAPEREPRESENTATION", self.body, "Body", "Tessellation", parts)
                models[item.kind] = f.add("IFCREPRESENTATIONMAP", f.axes(), shape)
            floor, room = rooms.get(item.room_id, (0, ""))
            x, y, z = item.position
            turn = item.rotation_y
            place = f.add("IFCLOCALPLACEMENT", self.places[floor], f.axes((x, -z, y), (math.cos(turn), math.sin(turn), 0)))
            same = f.shared("IFCCARTESIANTRANSFORMATIONOPERATOR3D", None, None, f.point(0, 0, 0), None, None)
            body = f.add("IFCSHAPEREPRESENTATION", self.body, "Body", "MappedRepresentation", [f.add("IFCMAPPEDITEM", models[item.kind], same)])
            label = item.kind.replace("_", " ").capitalize()
            kind, predefined = FURNITURE_CLASSES.get(item.kind, ("IFCFURNITURE", "USERDEFINED"))
            self.element(
                kind, ("furniture", item.id), floor, f"{label} in {room}" if room else label,
                f.add("IFCPRODUCTDEFINITIONSHAPE", None, None, [body]), Enum(predefined), place=place, object_type=label,
            )

    def finish(self) -> List[str]:
        for floor, storey in enumerate(self.storeys):
            self.relate("IFCRELAGGREGATES", f"spaces/{floor}", storey, self.spaces[floor])
            if self.contained[floor]:
                self.f.add(
                    "IFCRELCONTAINEDINSPATIALSTRUCTURE", self.guid("contains", floor), self.owner, None, None, self.contained[floor], storey
                )
        return self.f.lines


def export_ifc(
    name: str, iar: IARModel, scene: Dict[str, Any], custom: ModelCustomization, out_path: Path, key: str = "", furniture: bool = True
) -> Path:
    """`key` (the project's id) keeps the elements' identities the same from one export to the next."""
    building = _Building(name, iar, scene, custom, key or name)
    for floor in range(scene["num_floors"]):
        building.rooms(floor, building.walls(floor))
    building.slabs_and_roofs()
    building.stairs_railings_columns()
    if furniture:
        building.furniture()
    lines = building.finish()
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    with out_path.open("w", encoding="ascii", newline="\n") as out:
        out.write("ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION(('ViewDefinition [DesignTransferView_V1.0]'),'2;1');\n")
        out.write(f"FILE_NAME({_text(name + '.ifc')},'{stamp}',('ArchiVision user'),('ArchiVision'),'ArchiVision 1.1','ArchiVision 1.1','');\n")
        out.write("FILE_SCHEMA(('IFC4'));\nENDSEC;\nDATA;\n")
        out.writelines(f"#{n}={line};\n" for n, line in enumerate(lines, 1))
        out.write("ENDSEC;\nEND-ISO-10303-21;\n")
    return out_path
