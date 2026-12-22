from abc import ABC, abstractmethod
from typing import Optional
import numpy as np

from app.processors.base import ProcessedPlan


class ArchitecturalMLModel(ABC):
    """
    Extension point for optional PyTorch deep-learning segmentation / detection models
    (e.g., CubiCasa5k / FloorPlanCAD UNet or Mask-RCNN).
    When no trained weights are configured, the recognition pipeline uses the
    traditional OpenCV + Shapely computer-vision engine.
    """

    @abstractmethod
    def is_available(self) -> bool:
        pass

    @abstractmethod
    def predict_wall_mask(self, image_bgr: np.ndarray) -> Optional[np.ndarray]:
        pass


class NullMLModel(ArchitecturalMLModel):
    def is_available(self) -> bool:
        return False

    def predict_wall_mask(self, image_bgr: np.ndarray) -> Optional[np.ndarray]:
        return None


def get_ml_model() -> ArchitecturalMLModel:
    return NullMLModel()
