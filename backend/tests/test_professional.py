"""IFC file, drawing sheets, elevations and design checks."""
import json
import math
import re

import fitz
import numpy as np
import pytest
from fastapi.testclient import TestClient
from shapely.geometry import Polygon
from shapely.ops import unary_union

from app.geometry.design_checks import LIMITS, run_checks
from app.geometry.drawing_sheets import PAPERS, export_sheets, facade_stops, format_length, opening_marks
from app.geometry.elevations import SIDES, elevation
from app.geometry.furniture import generate_room_furniture
from app.geometry.ifc_export import export_ifc
from app.geometry.quantities import compute_quantities
from app.geometry.reconstructor import reconstruct_3d_scene
from app.main import app
from app.schemas.iar import DoorElement
from app.schemas.project import ModelCustomization, TitleBlock
from tests.test_buildings import STAIRS, house

client = TestClient(app)

# --- IFC: read back with a small parser that shares nothing with the writer ------------------

# How many attributes IFC4 defines for the entities in use
ATTRIBUTES = {
    "IFCPERSON": 8, "IFCORGANIZATION": 5, "IFCPERSONANDORGANIZATION": 3, "IFCAPPLICATION": 4, "IFCOWNERHISTORY": 8,
    "IFCSIUNIT": 4, "IFCUNITASSIGNMENT": 1, "IFCGEOMETRICREPRESENTATIONCONTEXT": 6, "IFCGEOMETRICREPRESENTATIONSUBCONTEXT": 10,
    "IFCPROJECT": 9, "IFCSITE": 14, "IFCBUILDING": 12, "IFCBUILDINGSTOREY": 10, "IFCSPACE": 11,
    "IFCWALL": 9, "IFCSLAB": 9, "IFCROOF": 9, "IFCSTAIR": 9, "IFCRAILING": 9, "IFCCOLUMN": 9, "IFCOPENINGELEMENT": 9,
    "IFCDOOR": 13, "IFCWINDOW": 13, "IFCFURNITURE": 9, "IFCSANITARYTERMINAL": 9, "IFCLIGHTFIXTURE": 9,
    "IFCRELAGGREGATES": 6, "IFCRELCONTAINEDINSPATIALSTRUCTURE": 6, "IFCRELVOIDSELEMENT": 6, "IFCRELFILLSELEMENT": 6,
    "IFCRELDEFINESBYPROPERTIES": 6, "IFCPROPERTYSET": 5, "IFCPROPERTYSINGLEVALUE": 4, "IFCELEMENTQUANTITY": 6,
    "IFCQUANTITYLENGTH": 5, "IFCQUANTITYAREA": 5, "IFCQUANTITYVOLUME": 5,
    "IFCLOCALPLACEMENT": 2, "IFCAXIS2PLACEMENT3D": 3, "IFCAXIS2PLACEMENT2D": 2, "IFCCARTESIANPOINT": 1, "IFCDIRECTION": 1,
    "IFCPOLYLINE": 1, "IFCARBITRARYCLOSEDPROFILEDEF": 3, "IFCARBITRARYPROFILEDEFWITHVOIDS": 4, "IFCRECTANGLEPROFILEDEF": 5,
    "IFCCIRCLEPROFILEDEF": 4, "IFCEXTRUDEDAREASOLID": 4, "IFCTRIANGULATEDFACESET": 5, "IFCCARTESIANPOINTLIST3D": 1,
    "IFCSHAPEREPRESENTATION": 4, "IFCPRODUCTDEFINITIONSHAPE": 3, "IFCREPRESENTATIONMAP": 2, "IFCMAPPEDITEM": 2,
    "IFCCARTESIANTRANSFORMATIONOPERATOR3D": 5, "IFCSTYLEDITEM": 3, "IFCSURFACESTYLE": 3, "IFCSURFACESTYLERENDERING": 9,
    "IFCCOLOURRGB": 4,
}
TOKEN = re.compile(r"'(?:[^']|'')*'|#\d+|\.[A-Z0-9_]+\.|[-+]?\d+\.?\d*(?:E[-+]?\d+)?|IFC[A-Z0-9]+|[$*(),]")


class R(int):
    pass


def _parse(text):
    """Arguments of a line as nested lists; references become R(n)."""
    tokens = TOKEN.findall(text)
    assert "".join(tokens) == text, "unexpected characters"
    pos = 0

    def group():
        nonlocal pos
        out = []
        while True:
            t = tokens[pos]
            pos += 1
            if t == ")":
                return out
            if t == ",":
                continue
            if t == "(":
                out.append(group())
            elif t.startswith("IFC"):
                pos += 1
                out.append((t, *group()))
            elif t[0] == "#":
                out.append(R(t[1:]))
            elif t[0] == "'":
                out.append(t[1:-1].replace("''", "'"))
            elif t in "$*" or t[0] == ".":
                out.append(None if t == "$" else t.strip("."))
            else:
                out.append(float(t))

    assert tokens[0] == "("
    pos = 1
    return group()


@pytest.fixture(scope="module")
def ifc(tmp_path_factory):
    iar = house()
    scene = reconstruct_3d_scene(iar)
    custom = ModelCustomization(furniture=generate_room_furniture(iar, *scene["center_offset"]))
    path = tmp_path_factory.mktemp("ifc") / "house.ifc"
    export_ifc("Müller's घर", iar, scene, custom, path, "project-1")
    text = path.read_text(encoding="ascii")
    lines = {}
    for number, kind, rest in re.findall(r"^#(\d+)=(IFC[A-Z0-9]+)(\(.*\));$", text, re.M):
        lines[int(number)] = (kind, _parse(rest))
    return iar, scene, custom, text, lines


def _refs(value):
    if isinstance(value, R):
        yield value
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from _refs(v)


def _of(lines, kind):
    return {n: args for n, (k, args) in lines.items() if k == kind}


def test_ifc_is_well_formed(ifc):
    _, _, _, text, lines = ifc
    assert text.startswith("ISO-10303-21;\nHEADER;") and text.endswith("END-ISO-10303-21;\n")
    assert "FILE_SCHEMA(('IFC4'));" in text
    data = text[text.index("DATA;\n") + 6:text.rindex("ENDSEC;")]
    assert len(data.splitlines()) == len(lines)
    for number, (kind, args) in lines.items():
        assert len(args) == ATTRIBUTES[kind], f"#{number} {kind}"
        for ref in _refs(args):
            assert ref in lines and ref < number, f"#{number} {kind} refers to #{ref}"
    ids = [a[0] for k, a in lines.values() if isinstance(a[0], str) and len(a[0]) == 22 and k != "IFCPROPERTYSINGLEVALUE"]
    assert len(ids) == len(set(ids)) > 100
    assert all(re.fullmatch(r"[0-3][0-9A-Za-z_$]{21}", i) for i in ids)
    project = next(iter(_of(lines, "IFCPROJECT").values()))
    name = re.sub(r"\\X2\\([0-9A-F]+)\\X0\\", lambda m: bytes.fromhex(m[1]).decode("utf-16-be"), project[2])
    assert name == "Müller's घर"


def test_ifc_elements_are_connected(ifc):
    iar, _, custom, _, lines = ifc
    contained = [r for a in _of(lines, "IFCRELCONTAINEDINSPATIALSTRUCTURE").values() for r in a[4]]
    assert len(contained) == len(set(contained))
    products = ("IFCWALL", "IFCSLAB", "IFCROOF", "IFCSTAIR", "IFCRAILING", "IFCCOLUMN", "IFCDOOR", "IFCWINDOW",
                "IFCFURNITURE", "IFCSANITARYTERMINAL", "IFCLIGHTFIXTURE")
    built = [n for n, (k, _) in lines.items() if k in products]
    assert sorted(contained) == sorted(built)
    assert len(_of(lines, "IFCDOOR")) == len(iar.doors) and len(_of(lines, "IFCWINDOW")) == len(iar.windows)
    assert len(_of(lines, "IFCSPACE")) == len(iar.rooms)
    assert len([n for n, (k, _) in lines.items() if k in products[8:]]) == len(custom.furniture)

    # wall -> opening -> door, on the right wall
    walls = {n: a[7] for n, a in _of(lines, "IFCWALL").items()}
    voids = {a[5]: walls[a[4]] for a in _of(lines, "IFCRELVOIDSELEMENT").values()}
    fills = {lines[a[5]][1][7]: voids[a[4]] for a in _of(lines, "IFCRELFILLSELEMENT").values()}
    assert fills == {op.id: op.wall_id for op in [*iar.doors, *iar.windows]}


def _placement(lines, ref):
    """World matrix of an IfcLocalPlacement."""
    parent, axes = lines[ref][1]
    origin, _, x = lines[axes][1]
    m = np.eye(4)
    m[:3, 3] = lines[origin][1][0]
    if x is not None:
        d = np.array(lines[x][1][0])
        m[:3, 0], m[:3, 1] = d, np.cross([0, 0, 1], d)
    return m if parent is None else _placement(lines, parent) @ m


def _ring(lines, ref):
    return [tuple(lines[p][1][0]) for p in lines[ref][1][0]]


def _outline(lines, profile):
    kind, args = lines[profile]
    if kind == "IFCRECTANGLEPROFILEDEF":
        w, h = args[3] / 2, args[4] / 2
        return Polygon([(-w, -h), (w, -h), (w, h), (-w, h)])
    if kind == "IFCCIRCLEPROFILEDEF":
        a = np.linspace(0, 2 * math.pi, 65)
        return Polygon(np.column_stack([np.cos(a), np.sin(a)]) * args[3])
    return Polygon(_ring(lines, args[2]), [_ring(lines, r) for r in (args[3] if len(args) > 3 else [])])


def _solids(lines, product):
    """(outline in the element's axes, bottom, height) of every extrusion of an element."""
    for rep in lines[lines[product][1][6]][1][2]:
        for item in lines[rep][1][3]:
            if lines[item][0] == "IFCEXTRUDEDAREASOLID":
                profile, at, _, depth = lines[item][1]
                shift = lines[lines[at][1][0]][1][0]
                yield _outline(lines, profile), shift, depth


def test_ifc_geometry_matches_the_model(ifc):
    iar, scene, _, _, lines = ifc
    q = {i["key"]: i["quantity"] for i in compute_quantities(iar, scene)["items"]}
    solid = 0.0
    for n in _of(lines, "IFCWALL"):
        for outline, _, depth in _solids(lines, n):
            assert outline.is_valid and outline.exterior.is_ccw
            solid += outline.area * depth
    holes = 0.0
    for d in scene["doors"] + scene["windows"]:
        holes += d["size"][0] * d["size"][1] * (d["size"][2] - (0.04 if d in scene["doors"] else 0.03))
    assert solid - holes == pytest.approx(q["masonry"], rel=0.005)

    slabs = sum(o.area * depth for n in _of(lines, "IFCSLAB") for o, _, depth in _solids(lines, n))
    assert slabs == pytest.approx(q["slab_concrete"], rel=0.005)
    rooms = {a[2]: sum(o.area for o, _, _ in _solids(lines, n)) for n, a in _of(lines, "IFCSPACE").items()}
    for r in compute_quantities(iar, scene)["rooms"]:
        assert rooms[r["room_id"]] == pytest.approx(r["area_sqm"], abs=0.02)

    # Every door and window sits in the hole that was cut for it, at the height it has in the model
    cx, cz = scene["center_offset"]
    for built in scene["doors"] + scene["windows"]:
        tag = built["id"].rsplit("_f", 1)[0]
        n, args = next((n, a) for n, (k, a) in lines.items() if k in ("IFCDOOR", "IFCWINDOW") and a[7] == tag)
        width, height, _ = built["size"]
        assert (args[8], args[9]) == pytest.approx((height, width), abs=1e-3)
        centre = _placement(lines, args[5]) @ [width / 2, 0, height / 2, 1]
        x, y, z = built["position"]
        assert centre[:3] == pytest.approx([x, -z, y], abs=1e-3)


@pytest.mark.parametrize("swing", ["left_in", "left_out", "right_in", "right_out"])
def test_ifc_doors_open_the_same_way_as_on_the_plan(swing, tmp_path):
    from app.geometry.plan_symbols import door_leaves

    iar = house()
    iar.doors[0] = DoorElement(id="D1", wall_id="mid", width=0.9, swing_direction=swing)
    scene = reconstruct_3d_scene(iar)
    text = export_ifc("x", iar, scene, ModelCustomization(), tmp_path / "x.ifc").read_text(encoding="ascii")
    lines = {int(n): (k, _parse(r)) for n, k, r in re.findall(r"^#(\d+)=(IFC[A-Z0-9]+)(\(.*\));$", text, re.M)}
    door = next(a for a in _of(lines, "IFCDOOR").values() if a[7] == "D1")
    m = _placement(lines, door[5])
    # IFC: the leaf opens towards the door's +y axis, with the hinges on the left (x = 0) or right (x = width)
    left = {"SINGLE_SWING_LEFT": True, "SINGLE_SWING_RIGHT": False}[door[11]]
    hinge = m @ [0 if left else 0.9, 0, 0, 1]
    opened = m @ [0 if left else 0.9, 0.9, 0, 1]
    cx, cz = scene["center_offset"]
    want_hinge, want_opened, _ = door_leaves(next(w for w in iar.walls if w.id == "mid"), iar.doors[0])[0]
    assert hinge[:2] == pytest.approx([want_hinge[0] - cx, -(want_hinge[1] - cz)], abs=1e-3)
    assert opened[:2] == pytest.approx([want_opened[0] - cx, -(want_opened[1] - cz)], abs=1e-3)


# --- elevations and sheets --------------------------------------------------------------------


@pytest.mark.parametrize("side", SIDES)
def test_elevations_show_what_is_visible_once(side):
    iar = house()
    scene = reconstruct_3d_scene(iar)
    parts = elevation(scene, side)
    shapes = [p for _, p in parts]
    whole = unary_union(shapes)
    # Visible parts do not cover each other
    assert sum(p.area for p in shapes) == pytest.approx(whole.area, rel=0.002)
    low, high = whole.bounds[1], whole.bounds[3]
    assert low == pytest.approx(-0.2, abs=0.01) and high == pytest.approx(scene["roof"]["peak_y"], abs=0.15)
    glass = sum(p.area for kind, p in parts if kind == "glass")
    # The only window is at the top of the plan, so it shows on the back only
    assert (glass > 1.0) is (side == "back")
    garage = [p for kind, p in parts if kind == "door" and p.bounds[3] < 2.2]
    assert bool(garage) is (side == "front")


def test_dimension_chains_add_up():
    iar = house()
    full, main = facade_stops(iar, 0, "bottom")
    assert main == pytest.approx([-0.1, 10.1, 14.1])
    assert full == pytest.approx([-0.1, 10.1, 10.5, 13.5, 14.1])
    full, main = facade_stops(iar, 0, "top")
    assert full == pytest.approx([-0.1, 1.75, 3.25, 10.1, 14.1])
    assert facade_stops(iar, 0, "right")[0] == pytest.approx([-0.1, 0.9, 7.1, 8.1])


def test_lengths_in_the_chosen_units():
    assert format_length(3.6, "meters") == "3.60"
    assert format_length(3.6, "centimeters") == "360"
    assert format_length(0.3048 * 11 + 0.0254 * 9.5, "feet") == "11'-9½\""
    assert format_length(0.3048 * 7 + 0.0127, "feet") == "7'-0½\""
    assert format_length(0.3048 * 6 - 0.001, "feet") == "6'-0\""


@pytest.mark.parametrize("paper", PAPERS)
def test_sheets_are_complete_and_to_scale(paper, tmp_path):
    iar = house()
    scene = reconstruct_3d_scene(iar)
    q = compute_quantities(iar, scene)
    path = export_sheets("Test house", iar, scene, q, TitleBlock(client="A. Client", number="P7"), tmp_path / "s.pdf", paper)
    doc = fitz.open(path)
    text = [" ".join(page.get_text().split()) for page in doc]
    assert [t for t in ("Floor 1 plan", "Floor 2 plan", "Elevations", "Schedules")] == [
        next(t for t in ("Floor 1 plan", "Floor 2 plan", "Elevations", "Schedules") if t in page) for page in text
    ]
    for page, words in zip(doc, text):
        assert (page.rect.width / 72 * 25.4, page.rect.height / 72 * 25.4) == pytest.approx(PAPERS[paper], abs=0.2)
        assert "A. Client" in words and "SCALE ESTIMATED" in words and "P7-0" in words
        # Nothing runs off the sheet
        for x0, y0, x1, y1, *_ in page.get_text("words"):
            assert x0 > 0 and y0 > 0 and x1 < page.rect.width and y1 < page.rect.height
    assert "14.20" in text[0] and "10.20" in text[0] and "4.84 × 7.80" in text[0]
    # The outside of the walls on paper has the size that the stated scale promises
    scale = int(re.search(r"1:(\d+)", text[0])[1])
    walls = [d["rect"] for d in doc[0].get_drawings() if d.get("fill") and max(d["fill"]) < 0.35 and d["rect"].width > 100]
    assert max(r.width for r in walls) / 72 * 25.4 == pytest.approx(14200 / scale, abs=0.6)


def test_marks_group_equal_doors_and_windows():
    marks, doors, windows = opening_marks(house())
    assert marks[(0, "D1")] == marks[(1, "D3")] == "D1" and marks[(0, "D2")] == "D2"
    assert [len(d[-1]) for d in doors] == [2, 1] and len(windows) == 1


# --- checks -----------------------------------------------------------------------------------


def _result(report, key, subject=None):
    return next(r for r in report["results"] if r["key"] == key and (subject is None or subject in r["subject"]))


def test_checks_measure_what_a_hand_calculation_gives():
    report = run_checks(house())
    assert _result(report, "living_area")["value"] == pytest.approx(4.84 * 7.8, abs=0.01)
    assert _result(report, "hallway_width")["value"] == pytest.approx(4.84, abs=0.02)
    share = _result(report, "window_share", "living")
    assert share["value"] == pytest.approx(100 * 1.8 / 37.752, abs=0.01) and not share["ok"]
    assert _result(report, "stair_riser")["value"] == pytest.approx(3.2 / 17, abs=0.001)
    assert _result(report, "stair_going")["value"] == pytest.approx(0.244, abs=0.002)
    assert _result(report, "door_width")["value"] == 0.9
    assert report["failed"] + report["passed"] == len(report["results"])
    assert "estimated" in report["notes"][0]


def test_limits_can_be_changed():
    loose = run_checks(house(), {"window_share": 4.0, "stair_going": 0.2, "unknown": 5, "door_width": float("nan")})
    assert _result(loose, "window_share", "living")["ok"] and _result(loose, "stair_going")["ok"]
    assert next(row for row in loose["limits"] if row["key"] == "door_width")["value"] == LIMITS["door_width"][3]


def test_missing_doors_and_stairs_are_reported():
    iar = house()
    iar.doors, iar.staircases = [d for d in iar.doors if d.id == "D3"], []
    notes = " ".join(r["note"] for r in run_checks(iar)["results"] if r["key"] is None)
    assert "No door leads outside" in notes and "No stairs lead from floor 1 to floor 2" in notes


@pytest.mark.parametrize("shape,going", [("straight", 4 / 17), ("spiral", 0.9 * 2 / 3 * 2 * math.pi / 14)])
def test_step_depth_of_other_stairs(shape, going):
    from app.geometry.stairs import STEPS_PER_TURN

    if shape == "spiral":
        going = 0.9 * 2 / 3 * 2 * math.pi / STEPS_PER_TURN
    assert shape in STAIRS
    assert _result(run_checks(house(shape)), "stair_going")["value"] == pytest.approx(going, abs=0.002)


def test_export_and_checks_over_the_api():
    pid = client.post("/api/projects", json={"name": "Professional"}).json()["id"]
    try:
        assert client.get(f"/api/projects/{pid}/checks").status_code == 400
        client.post(f"/api/architecture/{pid}/update", json={"iar": json.loads(house().model_dump_json())})
        for query, kind, name in (
            ("format=ifc", "application/x-step", "Professional.ifc"),
            ("format=sheets&paper=A2", "application/pdf", "Professional_drawings_A2.pdf"),
        ):
            res = client.get(f"/api/export/{pid}?{query}")
            assert res.status_code == 200 and res.headers["content-type"].startswith(kind)
            assert name in res.headers["content-disposition"]
        assert client.get(f"/api/export/{pid}?format=sheets&paper=A9").status_code == 422

        client.post(f"/api/generate-3d/{pid}")
        custom = client.get(f"/api/model/{pid}").json()["customization"]
        custom.update(check_limits={"window_share": 4}, title_block={"client": "Secret Client"})
        client.post(f"/api/architecture/{pid}/update", json={"customization": custom})
        assert _result(client.get(f"/api/projects/{pid}/checks").json(), "window_share", "living")["ok"]
        # The client's name is on the drawings, not in the public link
        token = client.post(f"/api/projects/{pid}/share").json()["share"]["token"]
        assert "Secret Client" not in client.get(f"/api/shared/{token}").text
    finally:
        client.delete(f"/api/projects/{pid}")
