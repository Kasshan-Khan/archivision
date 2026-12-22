from dataclasses import dataclass, field
from typing import List, Optional, Tuple
import numpy as np


@dataclass
class VectorText:
    text: str
    position_px: Tuple[float, float]
    bbox_px: Optional[List[float]] = None


@dataclass
class VectorArc:
    center_px: Tuple[float, float]
    radius_px: float
    start_angle_deg: float
    end_angle_deg: float
    layer: str = ""


@dataclass
class VectorLine:
    start_px: Tuple[float, float]
    end_px: Tuple[float, float]
    layer: str = ""
    stroke_width: float = 1.0


@dataclass
class ProcessedPlan:
    image_bgr: np.ndarray
    gray: np.ndarray
    binary: np.ndarray          # Clean dark-ink mask (all drawing strokes, no watermark/banner)
    wall_mask: np.ndarray       # Isolated structural thick-wall mask
    thin_mask: np.ndarray       # Thin strokes mask (doors, windows, fixtures, text)
    width: int
    height: int
    source_format: str          # "image", "pdf_vector", "pdf_raster", "dxf"
    wall_style: str = "solid"   # How the drawing shows walls: solid, hollow, tinted or none
    glazing: List[Tuple[float, float, float, float]] = field(default_factory=list)  # Window frames drawn as part of a wall
    opening_labels: List[Tuple[float, float]] = field(default_factory=list)  # Where the drawing says "opening"
    line_segments: List[Tuple[float, float, float, float]] = field(default_factory=list)
    vector_lines: List[VectorLine] = field(default_factory=list)
    vector_arcs: List[VectorArc] = field(default_factory=list)
    vector_texts: List[VectorText] = field(default_factory=list)
    detected_pixels_per_meter: Optional[float] = None
    scale_source: str = "estimated"
    skew_angle_deg: float = 0.0
    perspective_corrected: bool = False
    warnings: List[str] = field(default_factory=list)
