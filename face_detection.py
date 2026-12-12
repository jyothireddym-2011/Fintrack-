"""YuNet: find the one face in a photo and return it aligned."""
import os
from pathlib import Path

import cv2

from . import FaceError
from .image_preprocessing import align_face

HERE = Path(__file__).resolve().parent
# Put the YuNet file here (see yunet/README.txt), or set YUNET_PATH.
YUNET_PATH = os.environ.get("YUNET_PATH", str(HERE / "yunet" / "face_detection.onnx"))
SCORE_THRESHOLD = 0.9


def model_exists():
    return os.path.exists(YUNET_PATH)


def detect(frame):
    """Return the single face YuNet finds (one row: box + landmarks). Raises FaceError for none or several."""
    if not model_exists():
        raise FileNotFoundError(f"YuNet model not found: {YUNET_PATH}")
    h, w = frame.shape[:2]
    detector = cv2.FaceDetectorYN.create(YUNET_PATH, "", (w, h), SCORE_THRESHOLD)
    _, faces = detector.detect(frame)
    if faces is None:
        raise FaceError("No face detected. Try again.")
    if len(faces) > 1:
        raise FaceError("More than one face. Only the borrower should be in view.")
    return faces[0]


def detect_face(frame):
    """Picture -> one aligned 160x160 face crop."""
    return align_face(frame, detect(frame))
