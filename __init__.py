"""Fintrack image processing: everything that touches a borrower's photo, kept apart from the web app.

    image_upload.py          entry point: receive an upload, save / load / delete it in storage/, run the face pipeline
    image_validation.py      is this a real, small JPEG / PNG?
    image_preprocessing.py   decode, align + crop the face, normalise for FaceNet
    face_detection.py        YuNet: find the one face in the photo
    face_matching.py         FaceNet: face -> vector, compare vectors
    yunet/face_detection.onnx   the YuNet model file (download it, see yunet/README.txt)
    storage/                 saved photos (override with IMAGE_STORAGE_DIR)

The backend imports only image_upload and face_matching. cv2 / numpy / torch are imported inside the functions that need
them, so the server also runs without them (FACE_MODE=auto -> face check skipped).
"""


class ImageError(Exception):
    """A problem with the uploaded image that the person can fix (wrong type, too big, unreadable)."""


class FaceError(ImageError):
    """A problem with the face in the photo that the person can fix (no face, two faces)."""
