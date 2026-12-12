"""Turn raw image bytes into what the models expect: a decoded picture, an aligned 160x160 face, a FaceNet input."""
import cv2
import numpy as np

from . import ImageError

FACE_SIZE = 160                                   # FaceNet input size


def decode_image(data):
    """JPEG / PNG bytes -> BGR picture (numpy array)."""
    frame = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if frame is None:
        raise ImageError("That image could not be read. Try another one.")
    return frame


def align_face(frame, face):
    """Rotate so the eyes are level, cut a square around the face and resize it to 160x160.

    face: one row from YuNet = x, y, width, height, right-eye x, y, left-eye x, y, ...
    """
    h, w = frame.shape[:2]
    x, y, bw, bh = face[:4]
    eye_a, eye_b = face[4:6], face[6:8]           # right eye, left eye
    dx, dy = eye_b - eye_a
    angle = float(np.degrees(np.arctan2(dy, dx)))
    centre = (float(x + bw / 2), float(y + bh / 2))
    rotation = cv2.getRotationMatrix2D(centre, angle, 1.0)
    aligned = cv2.warpAffine(frame, rotation, (w, h))

    side = int(max(bw, bh) * 1.1)
    crop = cv2.getRectSubPix(aligned, (side, side), centre)
    return cv2.resize(crop, (FACE_SIZE, FACE_SIZE))


def to_facenet_input(face):
    """Aligned BGR face -> float32 array (3, 160, 160), RGB scaled to about -1..1 (what FaceNet was trained on)."""
    rgb = cv2.cvtColor(face, cv2.COLOR_BGR2RGB).astype(np.float32)
    rgb = (rgb - 127.5) / 128.0
    return np.ascontiguousarray(rgb.transpose(2, 0, 1))
