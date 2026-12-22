import json
import re
import secrets
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional, Tuple

from app.geometry.storeys import without_floor
from app.schemas.iar import IARModel
from app.schemas.project import (
    FloorSource,
    ModelCustomization,
    ProjectDetail,
    ProjectMetadata,
    ProjectStatus,
)

BASE_DIR = Path(__file__).resolve().parent.parent.parent
DATA_DIR = BASE_DIR / "data" / "projects"
DATA_DIR.mkdir(parents=True, exist_ok=True)


def _now() -> datetime:
    return datetime.now(timezone.utc)


_PROJECT_ID_RE = re.compile(r"^[a-f0-9]{12}$")


def is_valid_project_id(project_id: str) -> bool:
    return bool(_PROJECT_ID_RE.match(project_id or ""))


def project_dir(project_id: str) -> Path:
    # Project ids are server-generated hex strings; rejecting anything else keeps
    # user-supplied ids from escaping the data directory.
    if not is_valid_project_id(project_id):
        raise ValueError(f"Invalid project id: {project_id!r}")
    return DATA_DIR / project_id


def _meta_path(project_id: str) -> Path:
    return project_dir(project_id) / "project.json"


def _iar_path(project_id: str) -> Path:
    return project_dir(project_id) / "iar.json"


def _custom_path(project_id: str) -> Path:
    return project_dir(project_id) / "customization.json"


def _model_path(project_id: str) -> Path:
    return project_dir(project_id) / "model_3d.json"


# --- Drawings, one per floor ------------------------------------------------------------

MAX_FLOORS = 10


def floor_dir(project_id: str, floor: int) -> Path:
    """Folder with a floor's source file, preview and diagnostics. The ground floor uses the project folder."""
    pdir = project_dir(project_id)
    return pdir if floor == 0 else pdir / "floors" / str(floor)


def source_file(project_id: str, floor: int = 0) -> Optional[Path]:
    # A converted DWG sits next to the original as "<name>_converted.dxf"
    files = [
        f for f in sorted((floor_dir(project_id, floor) / "source").glob("*"))
        if f.is_file() and not f.name.endswith("_converted.dxf")
    ]
    return files[0] if files else None


def preview_url(project_id: str, floor: int = 0) -> Optional[str]:
    if not (floor_dir(project_id, floor) / "preview.png").exists():
        return None
    return f"/api/projects/{project_id}/preview" + (f"?floor={floor}" if floor else "")


def get_floor_source(project_id: str, floor: int) -> Optional[FloorSource]:
    src = source_file(project_id, floor)
    if src is None:
        return None
    info = floor_dir(project_id, floor) / "floor.json"
    if info.exists():
        source = FloorSource(**json.loads(info.read_text(encoding="utf-8")))
    else:  # projects made before floors had their own drawings
        ext = src.suffix.lower().lstrip(".")
        source = FloorSource(
            floor=floor, filename=src.name, source_type=ext if ext in ("pdf", "dxf", "dwg") else "image",  # type: ignore[arg-type]
        )
    source.preview_url = preview_url(project_id, floor)
    return source


def save_floor_source(project_id: str, source: FloorSource) -> None:
    d = floor_dir(project_id, source.floor)
    d.mkdir(parents=True, exist_ok=True)
    (d / "floor.json").write_text(source.model_dump_json(indent=2), encoding="utf-8")


def list_floor_sources(project_id: str, iar: Optional[IARModel]) -> List[FloorSource]:
    found = [s for f in range(MAX_FLOORS) if (s := get_floor_source(project_id, f))]
    for s in found:
        s.analyzed = iar is not None and (s.floor == 0 or iar.floor_plan(s.floor) is not None)
    return found


def clear_floor_files(project_id: str, floor: int, keep_source: bool = False) -> None:
    d = floor_dir(project_id, floor)
    for sub in ("diagnostics",) if keep_source else ("source", "diagnostics"):
        shutil.rmtree(d / sub, ignore_errors=True)
    for name in ("preview.png",) if keep_source else ("preview.png", "floor.json"):
        (d / name).unlink(missing_ok=True)


def create_project(name: str, description: Optional[str] = None) -> ProjectDetail:
    pid = uuid.uuid4().hex[:12]
    pdir = project_dir(pid)
    pdir.mkdir(parents=True, exist_ok=True)
    now = _now()
    meta = ProjectMetadata(
        id=pid,
        name=name.strip(),
        description=description,
        status="created",
        progress=0,
        status_message="Project created. Upload a floor plan to begin.",
        created_at=now,
        updated_at=now,
    )
    _meta_path(pid).write_text(meta.model_dump_json(indent=2), encoding="utf-8")
    custom = ModelCustomization()
    _custom_path(pid).write_text(custom.model_dump_json(indent=2), encoding="utf-8")
    return ProjectDetail(**meta.model_dump(), iar=None, customization=custom)


def list_projects() -> List[ProjectMetadata]:
    projects: List[ProjectMetadata] = []
    if not DATA_DIR.exists():
        return projects
    for entry in DATA_DIR.iterdir():
        if entry.is_dir():
            mp = entry / "project.json"
            if mp.exists():
                try:
                    data = json.loads(mp.read_text(encoding="utf-8"))
                    projects.append(ProjectMetadata(**data))
                except Exception:
                    continue
    projects.sort(key=lambda p: p.updated_at, reverse=True)
    return projects


def get_project_meta(project_id: str) -> Optional[ProjectMetadata]:
    if not is_valid_project_id(project_id):
        return None
    mp = _meta_path(project_id)
    if not mp.exists():
        return None
    return ProjectMetadata(**json.loads(mp.read_text(encoding="utf-8")))


def save_project_meta(meta: ProjectMetadata) -> ProjectMetadata:
    meta.updated_at = _now()
    _meta_path(meta.id).write_text(meta.model_dump_json(indent=2), encoding="utf-8")
    return meta


def update_project_status(
    project_id: str,
    status: ProjectStatus,
    progress: int,
    message: str,
    error_message: Optional[str] = None,
) -> Optional[ProjectMetadata]:
    meta = get_project_meta(project_id)
    if not meta:
        return None
    meta.status = status
    meta.progress = progress
    meta.status_message = message
    meta.error_message = error_message
    return save_project_meta(meta)


def get_project_detail(project_id: str) -> Optional[ProjectDetail]:
    meta = get_project_meta(project_id)
    if not meta:
        return None
    iar = get_iar(project_id)
    custom = get_customization(project_id)
    return ProjectDetail(
        **meta.model_dump(), iar=iar, customization=custom, floors=list_floor_sources(project_id, iar)
    )


def get_iar(project_id: str) -> Optional[IARModel]:
    ip = _iar_path(project_id)
    if not ip.exists():
        return None
    return IARModel(**json.loads(ip.read_text(encoding="utf-8")))


def save_iar(project_id: str, iar: IARModel) -> IARModel:
    _iar_path(project_id).write_text(iar.model_dump_json(indent=2), encoding="utf-8")
    # Any architectural change makes the previously generated 3D model stale
    invalidate_model_3d(project_id)
    meta = get_project_meta(project_id)
    if meta:
        meta.room_count = len(iar.rooms)
        meta.wall_count = len(iar.walls)
        save_project_meta(meta)
    return iar


# --- Plan version history ---------------------------------------------------------------

HISTORY_LIMIT = 30
_VERSION_ID_RE = re.compile(r"^\d{8}T\d{12}$")


def _history_dir(project_id: str) -> Path:
    return project_dir(project_id) / "history"


def _same_plan(a: IARModel, b: IARModel) -> bool:
    return a.model_dump(mode="json") == b.model_dump(mode="json")


def snapshot_iar(project_id: str, label: str, replacing_with: Optional[IARModel] = None) -> Optional[str]:
    """
    Keep the current plan as a restorable version. Does nothing when there is no plan or
    when `replacing_with` is identical to it.
    """
    current = get_iar(project_id)
    if current is None or (replacing_with is not None and _same_plan(current, replacing_with)):
        return None
    hdir = _history_dir(project_id)
    hdir.mkdir(parents=True, exist_ok=True)
    existing = sorted(hdir.glob("*.json"))
    if existing:
        latest = json.loads(existing[-1].read_text(encoding="utf-8"))
        if _same_plan(IARModel(**latest["iar"]), current):
            return existing[-1].stem
    vid = _now().strftime("%Y%m%dT%H%M%S%f")
    payload = {"label": label, "created_at": _now().isoformat(), "iar": current.model_dump(mode="json")}
    (hdir / f"{vid}.json").write_text(json.dumps(payload), encoding="utf-8")
    for old in sorted(hdir.glob("*.json"))[:-HISTORY_LIMIT]:
        old.unlink()
    return vid


def list_versions(project_id: str) -> List[dict]:
    out = []
    for f in sorted(_history_dir(project_id).glob("*.json"), reverse=True):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            iar = data["iar"]
            out.append({
                "id": f.stem,
                "label": data["label"],
                "created_at": data["created_at"],
                "walls": len(iar["walls"]),
                "rooms": len(iar["rooms"]),
                "openings": len(iar["doors"]) + len(iar["windows"]),
            })
        except (ValueError, KeyError, TypeError):
            continue
    return out


def get_version(project_id: str, version_id: str) -> Optional[IARModel]:
    if not _VERSION_ID_RE.match(version_id):
        return None
    f = _history_dir(project_id) / f"{version_id}.json"
    if not f.exists():
        return None
    return IARModel(**json.loads(f.read_text(encoding="utf-8"))["iar"])


def drop_floor_from_history(project_id: str, floor: int) -> None:
    """Forget a floor whose drawing was replaced, so old versions cannot bring back a mismatch."""
    for f in _history_dir(project_id).glob("*.json"):
        data = json.loads(f.read_text(encoding="utf-8"))
        data["iar"] = without_floor(IARModel(**data["iar"]), floor).model_dump(mode="json")
        f.write_text(json.dumps(data), encoding="utf-8")


def clear_history(project_id: str) -> None:
    shutil.rmtree(_history_dir(project_id), ignore_errors=True)


# --- Design options: named copies of the plan with its styling and furniture --------------

MAX_OPTIONS = 12
_OPTION_ID_RE = re.compile(r"^opt_[a-f0-9]{8}$")


def _option_path(project_id: str, option_id: str) -> Optional[Path]:
    if not _OPTION_ID_RE.match(option_id):
        return None
    return project_dir(project_id) / "options" / f"{option_id}.json"


def save_design_option(project_id: str, name: str, iar: IARModel, custom: ModelCustomization) -> dict:
    option_id = f"opt_{uuid.uuid4().hex[:8]}"
    path = _option_path(project_id, option_id)
    assert path is not None
    path.parent.mkdir(parents=True, exist_ok=True)
    head = {"id": option_id, "name": name, "created_at": _now().isoformat()}
    path.write_text(
        json.dumps({**head, "iar": iar.model_dump(mode="json"), "customization": custom.model_dump(mode="json")}),
        encoding="utf-8",
    )
    return head


def list_design_options(project_id: str) -> List[dict]:
    out = []
    for f in (project_dir(project_id) / "options").glob("opt_*.json"):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            out.append({k: data[k] for k in ("id", "name", "created_at")})
        except (ValueError, KeyError):
            continue
    return sorted(out, key=lambda o: o["created_at"])


def get_design_option(project_id: str, option_id: str) -> Optional[Tuple[str, IARModel, ModelCustomization]]:
    path = _option_path(project_id, option_id)
    if path is None or not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    return data["name"], IARModel(**data["iar"]), ModelCustomization(**data["customization"])


def delete_design_option(project_id: str, option_id: str) -> bool:
    path = _option_path(project_id, option_id)
    if path is None or not path.exists():
        return False
    path.unlink()
    return True


# --- Read-only links ----------------------------------------------------------------------

_SHARE_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{20,64}$")


def _share_path(project_id: str) -> Path:
    return project_dir(project_id) / "share.json"


def get_share(project_id: str) -> Optional[dict]:
    path = _share_path(project_id)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def create_share(project_id: str) -> dict:
    """The project's link. There is one at a time, so withdrawing it closes every copy."""
    share = get_share(project_id)
    if share is None:
        share = {"token": secrets.token_urlsafe(18), "created_at": _now().isoformat()}
        _share_path(project_id).write_text(json.dumps(share), encoding="utf-8")
    return share


def delete_share(project_id: str) -> None:
    _share_path(project_id).unlink(missing_ok=True)


def find_shared_project(token: str) -> Optional[str]:
    if not _SHARE_TOKEN_RE.match(token):
        return None
    for path in DATA_DIR.glob("*/share.json"):
        try:
            if secrets.compare_digest(json.loads(path.read_text(encoding="utf-8"))["token"], token):
                return path.parent.name
        except (ValueError, KeyError):
            continue
    return None


def get_customization(project_id: str) -> ModelCustomization:
    cp = _custom_path(project_id)
    if not cp.exists():
        return ModelCustomization()
    return ModelCustomization(**json.loads(cp.read_text(encoding="utf-8")))


def save_customization(
    project_id: str, custom: ModelCustomization
) -> ModelCustomization:
    _custom_path(project_id).write_text(
        custom.model_dump_json(indent=2), encoding="utf-8"
    )
    return custom


def save_model_3d(project_id: str, scene_data: dict) -> Path:
    mp = _model_path(project_id)
    mp.write_text(json.dumps(scene_data), encoding="utf-8")
    return mp


def invalidate_model_3d(project_id: str) -> None:
    mp = _model_path(project_id)
    if mp.exists():
        mp.unlink()


def recover_interrupted_jobs() -> int:
    """Projects left 'analyzing'/'generating_3d' by a server restart can never finish."""
    count = 0
    for meta in list_projects():
        if meta.status in ("analyzing", "generating_3d"):
            update_project_status(
                meta.id,
                "error",
                0,
                "Processing was interrupted",
                "The server restarted while this job was running. Run it again.",
            )
            count += 1
    return count


def get_model_3d(project_id: str) -> Optional[dict]:
    mp = _model_path(project_id)
    if not mp.exists():
        return None
    return json.loads(mp.read_text(encoding="utf-8"))


def delete_project(project_id: str) -> bool:
    if not is_valid_project_id(project_id):
        return False
    pdir = project_dir(project_id)
    if not pdir.exists():
        return False
    shutil.rmtree(pdir, ignore_errors=True)
    return True
