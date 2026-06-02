from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

import cv2
import numpy as np

from .config import ReIDConfig

try:
    import torch
except ImportError:  # pragma: no cover - optional dependency
    torch = None

try:
    from torchreid.utils import FeatureExtractor
except ImportError:  # pragma: no cover - optional dependency
    FeatureExtractor = None


@dataclass
class ReIDResult:
    embedding: np.ndarray
    used_fallback: bool


class ReIDModel:
    def __init__(self, config: ReIDConfig) -> None:
        self.config = config
        self.net: Optional[cv2.dnn.Net] = None
        self.extractor: Optional[FeatureExtractor] = None
        self.input_size = (int(config.input_size[0]), int(config.input_size[1]))
        self.backend = (config.backend or "opencv").lower()
        if not config.enabled:
            return
        if self.backend == "torchreid":
            self._init_torchreid()
            return
        self._init_opencv()

    def _init_opencv(self) -> None:
        try:
            self.net = cv2.dnn.readNetFromTensorflow(self.config.model_path)
        except cv2.error:
            self.net = None
            self.config = self.config.model_copy(update={"fallback_hist": True})

    def _init_torchreid(self) -> None:
        if FeatureExtractor is None or torch is None:
            self.config = self.config.model_copy(update={"fallback_hist": True})
            return
        device = _resolve_torch_device(self.config.device)
        weights = _resolve_weights(self.config.weights)
        try:
            self.extractor = FeatureExtractor(
                model_name=self.config.model_name,
                model_path=weights,
                device=device,
            )
        except Exception:  # pragma: no cover - torchreid runtime errors
            self.extractor = None
            self.config = self.config.model_copy(update={"fallback_hist": True})

    def extract(self, frame: np.ndarray, bbox: Tuple[float, float, float, float]) -> Optional[ReIDResult]:
        if not self.config.enabled:
            return None
        crop = self._crop(frame, bbox)
        if crop is None:
            return None
        if self.backend == "torchreid" and self.extractor is not None:
            embedding = self._forward_torchreid(crop)
            if embedding is not None:
                return ReIDResult(embedding=embedding, used_fallback=False)
        if self.net is not None:
            try:
                embedding = self._forward_net(crop)
                return ReIDResult(embedding=embedding, used_fallback=False)
            except cv2.error:
                self.net = None
        if self.config.fallback_hist:
            embedding = self._histogram_embedding(crop)
            return ReIDResult(embedding=embedding, used_fallback=True)
        return None

    def _forward_torchreid(self, crop: np.ndarray) -> Optional[np.ndarray]:
        if self.extractor is None:
            return None
        rgb = cv2.cvtColor(crop, cv2.COLOR_BGR2RGB)
        features = self.extractor(rgb)
        embedding = _features_to_embedding(features)
        if embedding is None:
            return None
        return _l2_normalize(embedding.astype("float32"))

    def _crop(
        self, frame: np.ndarray, bbox: Tuple[float, float, float, float]
    ) -> Optional[np.ndarray]:
        x1, y1, x2, y2 = bbox
        h, w = frame.shape[:2]
        x1i = max(0, min(int(x1), w - 1))
        y1i = max(0, min(int(y1), h - 1))
        x2i = max(0, min(int(x2), w - 1))
        y2i = max(0, min(int(y2), h - 1))
        if x2i <= x1i or y2i <= y1i:
            return None
        return frame[y1i:y2i, x1i:x2i]

    def _forward_net(self, crop: np.ndarray) -> np.ndarray:
        resized = cv2.resize(crop, self.input_size)
        blob = cv2.dnn.blobFromImage(resized, scalefactor=1.0 / 255.0)
        self.net.setInput(blob)
        output = self.net.forward()
        embedding = output.flatten().astype("float32")
        return _l2_normalize(embedding)

    def _histogram_embedding(self, crop: np.ndarray) -> np.ndarray:
        hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
        hist = cv2.calcHist([hsv], [0, 1, 2], None, [8, 8, 8], [0, 180, 0, 256, 0, 256])
        hist = cv2.normalize(hist, hist).flatten().astype("float32")
        return _l2_normalize(hist)


def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    if denom <= 1e-12:
        return -1.0
    return float(np.dot(a, b) / denom)


def _l2_normalize(vec: np.ndarray) -> np.ndarray:
    norm = float(np.linalg.norm(vec))
    if norm <= 1e-12:
        return vec
    return vec / norm


def _resolve_torch_device(device: str) -> str:
    if torch is None:
        return "cpu"
    value = (device or "cpu").lower()
    if value == "auto":
        return "cuda:0" if torch.cuda.is_available() else "cpu"
    if value.startswith("cuda") and not torch.cuda.is_available():
        return "cpu"
    return value


def _resolve_weights(weights: Optional[str]) -> Optional[str]:
    if weights is None:
        return None
    value = weights.strip()
    if not value or value.lower() in {"none", "null"}:
        return None
    return value


def _features_to_embedding(features: object) -> Optional[np.ndarray]:
    if features is None:
        return None
    if torch is not None and isinstance(features, torch.Tensor):
        array = features.detach().cpu().numpy()
    else:
        array = np.asarray(features)
    if array.size == 0:
        return None
    if array.ndim > 1:
        array = array[0]
    return array.astype("float32")
