from datetime import datetime
from typing import Dict, List, Literal, Optional
from pydantic import BaseModel, Field

from app.schemas.iar import ArchitecturalConfig, IARModel

ProjectStatus = Literal[
    "created",
    "uploaded",
    "analyzing",
    "analyzed",
    "generating_3d",
    "ready",
    "error",
]

FurnitureKind = Literal[
    "single_bed",
    "double_bed",
    "bed",
    "wardrobe",
    "nightstand",
    "desk",
    "chair",
    "sofa",
    "coffee_table",
    "tv_unit",
    "armchair",
    "bookshelf",
    "kitchen_counter",
    "stove",
    "refrigerator",
    "dining_table",
    "dining_chair",
    "toilet",
    "washbasin",
    "shower",
    "bathtub",
    "ceiling_light",
    "ceiling_fan",
    "plant",
    "rug",
]


class FurnitureItem(BaseModel):
    id: str
    room_id: str
    kind: FurnitureKind
    position: List[float]  # [x, y, z] in meters (Three.js: x, z on floor, y up)
    rotation_y: float = 0.0
    dimensions: List[float] = Field(default_factory=lambda: [1.0, 0.8, 1.0])  # [w, h, d]


FloorMaterial = Literal["hardwood", "tile", "marble", "carpet", "concrete"]


class RoomFinish(BaseModel):
    """Finishes of one room. Anything left out follows the finishes of the whole house."""
    floor_material: Optional[FloorMaterial] = None
    floor_color: Optional[str] = None
    wall_color: Optional[str] = None
    ceiling_color: Optional[str] = None


class TitleBlock(BaseModel):
    """What the user wants to see in the title block of the drawing sheets."""
    client: str = Field(default="", max_length=80)
    address: str = Field(default="", max_length=120)
    drawn_by: str = Field(default="", max_length=60)
    number: str = Field(default="", max_length=30)
    revision: str = Field(default="", max_length=12)


class ModelCustomization(BaseModel):
    wall_color: str = "#f1efe9"
    exterior_wall_color: str = "#dcd7cd"
    wall_material: Literal["plaster", "brick", "concrete", "wood_panel"] = "plaster"
    floor_material: FloorMaterial = "hardwood"
    floor_color: str = "#b88b5a"
    ceiling_color: str = "#fafafa"
    roof_color: str = "#5b6472"
    door_style: Literal["standard", "modern_flush", "paneled", "glass", "double"] = "standard"
    door_color: str = "#6b4c35"
    window_style: Literal["casement", "sliding", "fixed", "bay", "picture"] = "casement"
    window_frame_color: str = "#2b2f36"
    lighting_preset: Literal["daylight", "warm_evening", "studio"] = "daylight"
    room_finishes: Dict[str, RoomFinish] = Field(default_factory=dict)
    furniture: List[FurnitureItem] = Field(default_factory=list)
    # Plan-space point (metres) that furniture positions are relative to. The 3D
    # scene is centred on the plan's bounding box; when edits move that centre,
    # furniture is shifted by the difference so it stays in the same rooms.
    furniture_origin: Optional[List[float]] = None
    # Unit rates entered by the user for the cost estimate (see geometry/quantities.py)
    cost_rates: Dict[str, float] = Field(default_factory=dict)
    currency: str = Field(default="USD", max_length=8)
    # Limits of the design checks that differ from the starting values (see geometry/design_checks.py)
    check_limits: Dict[str, float] = Field(default_factory=dict)
    title_block: TitleBlock = Field(default_factory=TitleBlock)


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: Optional[str] = None


class ProjectRename(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class ProjectMetadata(BaseModel):
    id: str
    name: str
    description: Optional[str] = None
    status: ProjectStatus = "created"
    progress: int = 0
    status_message: str = "Project created"
    error_message: Optional[str] = None
    source_filename: Optional[str] = None
    source_type: Optional[Literal["image", "pdf", "dxf", "dwg"]] = None
    preview_url: Optional[str] = None
    thumbnail_url: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    room_count: int = 0
    wall_count: int = 0


class FloorSource(BaseModel):
    """An uploaded drawing and the floor it belongs to."""
    floor: int
    filename: str
    source_type: Literal["image", "pdf", "dxf", "dwg"]
    page_index: int = 0
    page_count: int = 1
    preview_url: Optional[str] = None
    analyzed: bool = False
    error: Optional[str] = None


class ProjectDetail(ProjectMetadata):
    floors: List[FloorSource] = Field(default_factory=list)
    iar: Optional[IARModel] = None
    customization: ModelCustomization = Field(default_factory=ModelCustomization)


class ArchitectureUpdateRequest(BaseModel):
    iar: Optional[IARModel] = None
    config: Optional[ArchitecturalConfig] = None
    customization: Optional[ModelCustomization] = None
    scale_calibration: Optional[Dict] = None
