from typing import Dict, List, Literal, Optional, Tuple
from pydantic import BaseModel, Field, model_validator

ValueSource = Literal["detected", "user", "estimated"]
Units = Literal["meters", "centimeters", "feet"]
RoomType = Literal[
    "living_room",
    "bedroom",
    "kitchen",
    "bathroom",
    "dining",
    "hallway",
    "office",
    "balcony",
    "garage",
    "other",
]


class ScaleInfo(BaseModel):
    pixels_per_meter: float = Field(default=100.0, gt=0)
    calibrated: bool = False
    source: ValueSource = "estimated"
    reference_points_px: Optional[List[Tuple[float, float]]] = None
    reference_distance: Optional[float] = None


class ArchitecturalConfig(BaseModel):
    units: Units = "meters"
    wall_height: float = Field(default=3.0, gt=0.5, le=12.0)
    wall_thickness: float = Field(default=0.2, gt=0.03, le=1.5)
    floor_thickness: float = Field(default=0.2, gt=0.05, le=1.0)
    ceiling_height: float = Field(default=2.8, gt=0.5, le=12.0)
    door_height: float = Field(default=2.1, gt=0.5, le=5.0)
    window_height: float = Field(default=1.2, gt=0.2, le=4.0)
    window_sill_height: float = Field(default=0.9, ge=0.0, le=3.0)
    num_floors: int = Field(default=1, ge=1, le=10)
    # Wall heights of storeys that differ from `wall_height`, by floor index
    floor_wall_heights: Dict[int, float] = Field(default_factory=dict)
    railing_height: float = Field(default=1.0, ge=0.5, le=2.0)
    roof_type: Literal["flat", "gable", "hip"] = "flat"
    roof_pitch_deg: float = Field(default=30.0, ge=5.0, le=60.0)
    source: ValueSource = "estimated"

    @model_validator(mode="after")
    def _check_vertical_consistency(self) -> "ArchitecturalConfig":
        if self.ceiling_height > self.wall_height:
            raise ValueError("Ceiling height cannot exceed wall height.")
        if self.door_height > self.wall_height - 0.05:
            raise ValueError("Door height must be lower than the wall height.")
        if self.window_sill_height + self.window_height > self.wall_height - 0.05:
            raise ValueError("Window sill height plus window height must fit below the wall height.")
        needed = max(self.door_height, self.window_sill_height + self.window_height) + 0.05
        for floor, height in self.floor_wall_heights.items():
            if not 0 <= floor <= 9 or not 1.8 <= height <= 12.0:
                raise ValueError("Storey heights must be between 1.8 m and 12 m.")
            if height < needed:
                raise ValueError(f"The walls of floor {floor + 1} are too low for the doors and windows.")
        return self

    def storey_wall_height(self, floor: int) -> float:
        return self.floor_wall_heights.get(floor, self.wall_height)

    def storey_ceiling(self, floor: int) -> float:
        """Ceiling height of a storey; the space above the ceiling is the same on every floor."""
        height = self.storey_wall_height(floor)
        return max(0.6 * height, height - (self.wall_height - self.ceiling_height))

    def storey_base(self, floor: int) -> float:
        """Level of a storey's floor above the ground floor."""
        return sum(self.storey_wall_height(f) + self.floor_thickness for f in range(floor))


class WallSegment(BaseModel):
    id: str
    start: Tuple[float, float]
    end: Tuple[float, float]
    thickness: float = Field(default=0.2, gt=0.02, le=2.0)
    height: float = Field(default=3.0, gt=0.5, le=12.0)
    floor: int = Field(default=0, ge=0)
    is_exterior: bool = False
    # A railing or a low wall (parapet) closes off a balcony or terrace without reaching the ceiling
    kind: Literal["wall", "railing", "low_wall"] = "wall"
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    source: ValueSource = "detected"
    flagged: bool = False
    flag_reason: Optional[str] = None


class DoorElement(BaseModel):
    id: str
    wall_id: str
    position_ratio: float = Field(default=0.5, ge=0.02, le=0.98)
    width: float = Field(default=0.9, gt=0.3, le=7.0)
    height: float = Field(default=2.1, gt=0.5, le=5.0)
    swing_direction: Literal[
        "left_in", "left_out", "right_in", "right_out", "sliding", "double"
    ] = "left_in"
    style: Literal["standard", "modern_flush", "paneled", "glass", "double", "garage", "opening"] = "standard"
    floor: int = Field(default=0, ge=0)
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    source: ValueSource = "detected"
    flagged: bool = False


class WindowElement(BaseModel):
    id: str
    wall_id: str
    position_ratio: float = Field(default=0.5, ge=0.02, le=0.98)
    width: float = Field(default=1.2, gt=0.2, le=6.0)
    height: float = Field(default=1.2, gt=0.2, le=4.0)
    sill_height: float = Field(default=0.9, ge=0.0, le=3.0)
    style: Literal["casement", "sliding", "fixed", "bay", "picture"] = "casement"
    floor: int = Field(default=0, ge=0)
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    source: ValueSource = "detected"
    flagged: bool = False


class RoomPolygon(BaseModel):
    id: str
    name: str
    room_type: RoomType = "other"
    polygon: List[Tuple[float, float]]
    area_sqm: float = Field(default=0.0, ge=0.0)
    floor: int = Field(default=0, ge=0)
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    source: ValueSource = "detected"
    flagged: bool = False


class StaircaseElement(BaseModel):
    id: str
    polygon: List[Tuple[float, float]]
    floor: int = Field(default=0, ge=0)
    direction: Literal["north", "south", "east", "west"] = "north"
    steps: int = Field(default=14, ge=2, le=40)
    shape: Literal["straight", "l_shaped", "u_shaped", "spiral"] = "straight"
    # Which way someone turns on the way up (not for straight stairs)
    turn: Literal["left", "right"] = "right"
    confidence: float = Field(default=0.6, ge=0.0, le=1.0)
    source: ValueSource = "detected"


class ColumnElement(BaseModel):
    id: str
    position: Tuple[float, float]
    size: float = Field(default=0.3, ge=0.08, le=2.0)  # diameter or side length
    shape: Literal["round", "square"] = "square"
    floor: int = Field(default=0, ge=0)
    source: ValueSource = "user"


class DimensionAnnotation(BaseModel):
    id: str
    text: str
    value_meters: Optional[float] = None
    position: Tuple[float, float]
    bbox: Optional[List[float]] = None
    floor: int = Field(default=0, ge=0)


class FloorPlan(BaseModel):
    """The drawing of an upper floor. The ground floor's drawing is described by IARModel itself."""
    floor: int = Field(ge=1, le=9)
    scale: ScaleInfo = Field(default_factory=ScaleInfo)
    image_size: Tuple[int, int] = (1000, 1000)
    # Where the drawing's top-left corner lies in the ground floor's frame, in metres
    offset: Tuple[float, float] = (0.0, 0.0)
    offset_source: ValueSource = "estimated"


class IARModel(BaseModel):
    version: str = "1.0"
    units: Units = "meters"
    wall_height: float = 3.0
    scale: ScaleInfo = Field(default_factory=ScaleInfo)
    config: ArchitecturalConfig = Field(default_factory=ArchitecturalConfig)
    image_size: Tuple[int, int] = (1000, 1000)
    bounds_meters: Tuple[float, float, float, float] = (0.0, 0.0, 10.0, 10.0)
    rooms: List[RoomPolygon] = Field(default_factory=list)
    walls: List[WallSegment] = Field(default_factory=list)
    doors: List[DoorElement] = Field(default_factory=list)
    windows: List[WindowElement] = Field(default_factory=list)
    staircases: List[StaircaseElement] = Field(default_factory=list)
    columns: List[ColumnElement] = Field(default_factory=list)
    dimensions: List[DimensionAnnotation] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    floor_plans: List[FloorPlan] = Field(default_factory=list)

    def floor_plan(self, floor: int) -> Optional[FloorPlan]:
        return next((p for p in self.floor_plans if p.floor == floor), None)

    def has_own_layout(self, floor: int) -> bool:
        """False for upper floors that repeat the ground floor."""
        return (
            floor == 0
            or self.floor_plan(floor) is not None
            or any(e.floor == floor for e in (*self.walls, *self.rooms))
        )

    def storey(self, kind: str, floor: int) -> list:
        """The elements of one kind on a floor, repeated ones included."""
        source = floor if self.has_own_layout(floor) else 0
        return [e for e in getattr(self, kind) if e.floor == source]
