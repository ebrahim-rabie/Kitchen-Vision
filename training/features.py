from pathlib import Path

from worker.pipeline.frame_types import BBox

FEATURE_DIM = 40


def load_image(path: Path) -> object:
    import cv2

    image = cv2.imread(str(path))
    if image is None:
        raise ValueError(f"Cannot read image: {path}")
    return image


def extract_features(image: object, bbox: BBox) -> list[float]:
    import cv2
    import numpy as np

    array = np.asarray(image)
    if array.ndim != 3 or array.shape[2] != 3:
        raise ValueError("Expected a three-channel image")
    height, width = array.shape[:2]
    x1, y1, x2, y2 = bbox
    left = max(0, min(width - 1, int(x1)))
    top = max(0, min(height - 1, int(y1)))
    right = max(left + 1, min(width, int(x2)))
    bottom = max(top + 1, min(height, int(y2)))
    crop = array[top:bottom, left:right]
    if crop.size == 0:
        raise ValueError("Empty crop")
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    hue = cv2.calcHist([hsv], [0], None, [24], [0, 180]).ravel()
    saturation = cv2.calcHist([hsv], [1], None, [8], [0, 256]).ravel()
    value = cv2.calcHist([hsv], [2], None, [8], [0, 256]).ravel()
    histogram = np.concatenate([hue, saturation, value]).astype(float)
    total = histogram.sum()
    if total <= 0:
        raise ValueError("Empty histogram")
    return [float(item) for item in histogram / total]
