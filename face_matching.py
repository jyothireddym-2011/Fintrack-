"""FaceNet: turn an aligned face into a vector, and compare vectors.

Vectors are unit length, so the dot product is the cosine similarity. They are stored as float32 bytes
(borrowers.embedding). torch / facenet_pytorch load the first time a face is embedded.
"""
import os
import threading

from .image_preprocessing import to_facenet_input

THRESHOLD = float(os.environ.get("FACE_THRESHOLD", "0.70"))   # cosine similarity; tune on your own photos
_lock, _model = threading.Lock(), None


def load_model():
    from facenet_pytorch import InceptionResnetV1
    return InceptionResnetV1(pretrained="vggface2").eval()


def embed(face):
    """Aligned BGR face (160x160) -> unit-length 512-number vector as float32 bytes."""
    import numpy as np
    import torch
    global _model
    tensor = torch.from_numpy(to_facenet_input(face)).unsqueeze(0)
    with _lock:
        if _model is None:
            _model = load_model()
        with torch.no_grad():
            vector = _model(tensor)[0].numpy()
    return (vector / np.linalg.norm(vector)).astype(np.float32).tobytes()


def similarity(a: bytes, b: bytes):
    import numpy as np
    return float(np.dot(np.frombuffer(a, np.float32), np.frombuffer(b, np.float32)))


def best_match(embedding: bytes, rows):
    """rows: (borrower_id, embedding_bytes). -> (borrower_id, score) of the best match above the threshold, else (None, best_score)."""
    best_id, best = None, -1.0
    for bid, blob in rows:
        if blob:
            sc = similarity(embedding, blob)
            if sc > best:
                best_id, best = bid, sc
    return (best_id if best >= THRESHOLD else None), best
