"""Showing a design to other people: saved options, their comparison and read-only links."""
from typing import Tuple

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.api.routes import BUSY_STATUSES, _require_idle, _require_project, _scene_for
from app.geometry.furniture import recentre_furniture
from app.geometry.quantities import compute_quantities
from app.geometry.reconstructor import reconstruct_3d_scene
from app.schemas.iar import IARModel
from app.schemas.project import ModelCustomization, TitleBlock
from app.services import storage

router = APIRouter(prefix="/api", tags=["presentation"])


class OptionCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)


def _require_plan(project_id: str) -> IARModel:
    _require_project(project_id)
    iar = storage.get_iar(project_id)
    if iar is None:
        raise HTTPException(status_code=400, detail="Run floor plan analysis first.")
    return iar


@router.get("/projects/{project_id}/options")
def list_options(project_id: str):
    _require_project(project_id)
    return {"options": storage.list_design_options(project_id)}


@router.post("/projects/{project_id}/options")
def save_option(project_id: str, payload: OptionCreate):
    """Keep the saved plan, styling and furniture under a name."""
    iar = _require_plan(project_id)
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Give the option a name.")
    if len(storage.list_design_options(project_id)) >= storage.MAX_OPTIONS:
        raise HTTPException(status_code=409, detail=f"A project holds up to {storage.MAX_OPTIONS} options. Delete one first.")
    return storage.save_design_option(project_id, name, iar, storage.get_customization(project_id))


@router.delete("/projects/{project_id}/options/{option_id}")
def delete_option(project_id: str, option_id: str):
    _require_project(project_id)
    if not storage.delete_design_option(project_id, option_id):
        raise HTTPException(status_code=404, detail="That option no longer exists.")
    return {"deleted": option_id}


@router.post("/projects/{project_id}/options/{option_id}/apply")
def apply_option(project_id: str, option_id: str):
    """Continue working from an option. The current plan is kept as an earlier version."""
    meta = _require_idle(project_id)
    found = storage.get_design_option(project_id, option_id)
    if found is None:
        raise HTTPException(status_code=404, detail="That option no longer exists.")
    name, iar, custom = found
    storage.snapshot_iar(project_id, f"Before using option “{name}”", iar)
    storage.save_iar(project_id, iar)
    storage.save_customization(project_id, custom)
    if meta.status == "ready":
        storage.update_project_status(
            project_id, "analyzed", 100, "Design option applied. Regenerate the 3D model to see it."
        )
    return {"iar": iar, "customization": custom}


def _design(project_id: str, option_id: str) -> Tuple[str, IARModel, ModelCustomization, dict]:
    """The current design, a saved option or an earlier plan version, with its 3D model."""
    if option_id == "current":
        iar = _require_plan(project_id)
        return "Current design", iar, storage.get_customization(project_id), _scene_for(project_id, iar)
    found = storage.get_design_option(project_id, option_id)
    if found:
        name, iar, custom = found
    else:
        old = storage.get_version(project_id, option_id)
        if old is None:
            raise HTTPException(status_code=404, detail="That design no longer exists.")
        name, iar, custom = "Earlier version", old, storage.get_customization(project_id)
        rooms = {r.id for r in iar.rooms}
        custom.furniture = [i for i in custom.furniture if i.room_id in rooms]
    scene = reconstruct_3d_scene(iar)
    return name, iar, recentre_furniture(custom, *scene["center_offset"]), scene


@router.get("/projects/{project_id}/options/{option_id}/model")
def get_option_model(project_id: str, option_id: str):
    """Everything needed to show one design next to another."""
    _require_project(project_id)
    name, iar, custom, scene = _design(project_id, option_id)
    report = compute_quantities(iar, scene, custom.cost_rates)
    built = [r for r in iar.rooms if r.floor < iar.config.num_floors]
    return {
        "id": option_id,
        "name": name,
        "scene": scene,
        "customization": custom,
        "units": iar.config.units,
        "floors": iar.config.num_floors,
        "rooms": [{"name": r.name, "room_type": r.room_type, "area_sqm": r.area_sqm, "floor": r.floor} for r in built],
        "quantities": {**report, "currency": custom.currency},
    }


@router.get("/projects/{project_id}/share")
def get_share_link(project_id: str):
    _require_project(project_id)
    return {"share": storage.get_share(project_id)}


@router.post("/projects/{project_id}/share")
def create_share_link(project_id: str):
    meta = _require_project(project_id)
    if meta.status in BUSY_STATUSES or storage.get_model_3d(project_id) is None:
        raise HTTPException(status_code=409, detail="Generate the 3D model before sharing it.")
    return {"share": storage.create_share(project_id)}


@router.delete("/projects/{project_id}/share")
def delete_share_link(project_id: str):
    _require_project(project_id)
    storage.delete_share(project_id)
    return {"share": None}


@router.get("/shared/{token}")
def get_shared_model(token: str):
    """What a visitor sees: the model and its rooms, without costs, client details, files or the project's id."""
    project_id = storage.find_shared_project(token)
    meta = storage.get_project_meta(project_id) if project_id else None
    if meta is None or project_id is None:
        raise HTTPException(status_code=404, detail="This link is no longer active.")
    scene = storage.get_model_3d(project_id)
    iar = storage.get_iar(project_id)
    if scene is None or iar is None:
        raise HTTPException(status_code=409, detail="The model is being updated. Try again in a few minutes.")
    custom = storage.get_customization(project_id).model_copy(
        update={"cost_rates": {}, "currency": "USD", "check_limits": {}, "title_block": TitleBlock()}
    )
    return {
        "name": meta.name,
        "updated_at": meta.updated_at,
        "scene": scene,
        "customization": custom,
        "units": iar.config.units,
        "scale_source": iar.scale.source,
    }
