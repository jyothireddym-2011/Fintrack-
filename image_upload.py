"""Entry point for borrower photos. The backend calls this module; it calls the others.

    receive(data_url)         validate + decode an upload                       (image_validation)
    embed_data_url(data_url)  upload -> decode -> find the face -> FaceNet vector  (image_preprocessing, face_detection, face_matching)
    save / load / delete      keep the photo as a file in storage/ and read it back

Saved photos are named <32 random hex characters>.jpg|png; that name is what the database keeps (borrowers.photo).
Older rows that still hold the whole data URL in that column are read back too.
"""
import base64, importlib, os, re, secrets
from dataclasses import dataclass
from pathlib import Path

from . import ImageError
from .image_validation import FORMATS, validate

HERE = Path(__file__).resolve().parent
DEFAULT_STORAGE_DIR = Path(os.environ.get("IMAGE_STORAGE_DIR", HERE / "storage"))
_EXT = {"jpeg": "jpg", "png": "png"}
_REF = re.compile(r"^[0-9a-f]{32}\.(jpg|png)$")
_MIME_OF_EXT = {"jpg": "image/jpeg", "png": "image/png"}


@dataclass(frozen=True)
class UploadedImage:
    kind: str            # "jpeg" or "png"
    data: bytes

    @property
    def mime(self):
        return FORMATS[self.kind][1]


# ---- receive ---------------------------------------------------------------------------------------------------------

def receive(data_url, allowed=("jpeg", "png")):
    """Validate an uploaded data URL. Raises ImageError with a message for the person."""
    kind, data = validate(data_url, allowed)
    return UploadedImage(kind, data)


# ---- face pipeline ---------------------------------------------------------------------------------------------------

def available(mode="auto"):
    """Can faces be matched on this server? mode: "0" off, "auto" on when libraries + model file exist, "1" required."""
    if mode == "0":
        return False
    try:
        for lib in ("cv2", "numpy", "torch", "facenet_pytorch"):
            importlib.import_module(lib)
        from . import face_detection, face_matching            # noqa: F401
        if not face_detection.model_exists():
            raise FileNotFoundError(face_detection.YUNET_PATH)
        return True
    except Exception as e:                                       # missing library or model file
        if mode == "1":
            raise RuntimeError(f"FACE_MODE=1 but face matching cannot start: {e}")
        return False


def embed_image(image):
    """UploadedImage -> unit-length float32 vector (bytes). Raises ImageError / FaceError for problems with the photo."""
    from . import face_detection, face_matching, image_preprocessing
    frame = image_preprocessing.decode_image(image.data)
    return face_matching.embed(face_detection.detect_face(frame))


def embed_data_url(data_url):
    return embed_image(receive(data_url))


# ---- storage ---------------------------------------------------------------------------------------------------------

def _dir(storage_dir):
    return Path(storage_dir or DEFAULT_STORAGE_DIR)


def save(image, storage_dir=None):
    """Write the photo to storage/ and return its file name (what the database keeps)."""
    folder = _dir(storage_dir)
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{secrets.token_hex(16)}.{_EXT[image.kind]}"
    tmp = folder / (name + ".part")
    tmp.write_bytes(image.data)
    try:
        tmp.chmod(0o600)
    except OSError:
        pass
    os.replace(tmp, folder / name)                               # never leaves a half-written photo behind
    return name


def load(ref, storage_dir=None):
    """file name (or an old-style data URL) -> (bytes, MIME type), or None if there is no such photo."""
    if not ref:
        return None
    if ref.startswith("data:"):                                  # rows saved before photos moved to storage/
        head, _, payload = ref.partition(",")
        try:
            return base64.b64decode(payload), head[5:].split(";")[0] or "application/octet-stream"
        except ValueError:
            return None
    m = _REF.match(ref)                                          # only names this module made: no path tricks
    if not m:
        return None
    try:
        return (_dir(storage_dir) / ref).read_bytes(), _MIME_OF_EXT[m.group(1)]
    except OSError:
        return None


def delete(ref, storage_dir=None):
    """Remove a saved photo. Old-style data URLs and missing files are ignored."""
    if ref and _REF.match(ref):
        try:
            (_dir(storage_dir) / ref).unlink()
        except OSError:
            pass
