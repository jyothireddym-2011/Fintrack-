"""Image / face matching: data-URL handling, detection errors, embeddings, similarity and the lending + face-check flows.

The heavy models (YuNet, FaceNet/torch) are replaced by stand-ins, so these tests run anywhere OpenCV + NumPy exist.
Tests that need torch are skipped automatically when it is not installed.
"""
import base64
import struct
from types import SimpleNamespace
from unittest import mock

import pytest

cv2 = pytest.importorskip("cv2")
np = pytest.importorskip("numpy")

from backend.services import face_service  # noqa: E402
from backend.services.face import config as face_config  # noqa: E402
from tests.conftest import AGREEMENT, CSRF, fake_embed, make_app, photo  # noqa: E402


# ---------- helpers ----------------------------------------------------------------------------------------------
def image_data_url(kind="jpeg", size=(64, 48)):
    img = np.full((size[1], size[0], 3), 127, np.uint8)
    ok, buf = cv2.imencode(".jpg" if kind == "jpeg" else ".png", img)
    assert ok
    return f"data:image/{kind};base64," + base64.b64encode(buf.tobytes()).decode()


def unit(*v):
    a = np.array(v, np.float32)
    return (a / np.linalg.norm(a)).astype(np.float32).tobytes()


def libs(detect, embed_vec=(1.0, 0.0, 0.0, 0.0)):
    detector = SimpleNamespace(detect_face=detect)
    recognizer = SimpleNamespace(load_model=lambda: "model", embed=lambda model, face: np.array(embed_vec, np.float32))
    return lambda: (cv2, np, detector, recognizer)


@pytest.fixture(autouse=True)
def reset_model():
    face_service._model = None
    yield
    face_service._model = None


# ---------- data URL / decoding ----------------------------------------------------------------------------------
@pytest.mark.parametrize("url", [None, "", "not a data url", "data:text/plain;base64,AAAA", "data:image/gif;base64,AAAA",
                                 "data:image/jpeg;base64,***", "data:image/jpeg,AAAA"])
def test_only_jpeg_or_png_data_urls_are_accepted(url):
    with mock.patch.object(face_service, "_libs", libs(lambda f: f)):
        with pytest.raises(face_service.FaceError, match="JPEG or PNG"):
            face_service.embed_data_url(url)


def test_undecodable_image_is_a_friendly_error():
    junk = "data:image/jpeg;base64," + base64.b64encode(b"this is not an image").decode()
    with mock.patch.object(face_service, "_libs", libs(lambda f: f)):
        with pytest.raises(face_service.FaceError, match="could not be read"):
            face_service.embed_data_url(junk)


@pytest.mark.parametrize("kind", ["jpeg", "png"])
def test_valid_image_reaches_the_detector_as_a_bgr_array(kind):
    seen = {}

    def detect(frame):
        seen["shape"] = frame.shape
        return frame
    with mock.patch.object(face_service, "_libs", libs(detect)):
        out = face_service.embed_data_url(image_data_url(kind, (64, 48)))
    assert seen["shape"] == (48, 64, 3)
    assert isinstance(out, bytes) and len(out) == 4 * 4            # 4 float32 values from the stand-in model


@pytest.mark.parametrize("message", ["No face detected. Try again.", "More than one face. Only the borrower should be in view."])
def test_detector_exit_messages_become_face_errors(message):
    def detect(_):
        raise SystemExit(message)
    with mock.patch.object(face_service, "_libs", libs(detect)):
        with pytest.raises(face_service.FaceError, match=message.split(".")[0]):
            face_service.embed_data_url(image_data_url())


def test_silent_detector_exit_gets_a_default_message():
    def detect(_):
        raise SystemExit()
    with mock.patch.object(face_service, "_libs", libs(detect)):
        with pytest.raises(face_service.FaceError, match="No usable face"):
            face_service.embed_data_url(image_data_url())


def test_model_is_loaded_once_and_reused():
    loads = []
    detector = SimpleNamespace(detect_face=lambda f: f)
    recognizer = SimpleNamespace(load_model=lambda: loads.append(1) or "model",
                                 embed=lambda m, f: np.array([1, 0, 0, 0], np.float32))
    with mock.patch.object(face_service, "_libs", lambda: (cv2, np, detector, recognizer)):
        for _ in range(3):
            face_service.embed_data_url(image_data_url())
    assert loads == [1]


# ---------- similarity / matching --------------------------------------------------------------------------------
def test_similarity_is_cosine_for_unit_vectors():
    assert face_service.similarity(unit(1, 0, 0, 0), unit(1, 0, 0, 0)) == pytest.approx(1.0)
    assert face_service.similarity(unit(1, 0, 0, 0), unit(0, 1, 0, 0)) == pytest.approx(0.0)
    assert face_service.similarity(unit(1, 1, 0, 0), unit(1, 0, 0, 0)) == pytest.approx(0.7071, abs=1e-3)


def test_best_match_returns_closest_above_threshold():
    rows = [("far", unit(0, 1, 0, 0)), ("near", unit(1, 0.1, 0, 0)), ("none", None)]
    bid, score = face_service.best_match(unit(1, 0, 0, 0), rows)
    assert bid == "near" and score > face_config.THRESHOLD


def test_best_match_below_threshold_gives_no_id():
    bid, score = face_service.best_match(unit(1, 0, 0, 0), [("x", unit(0, 1, 0, 0))])
    assert bid is None and score == pytest.approx(0.0)


def test_best_match_with_no_rows():
    assert face_service.best_match(unit(1, 0, 0, 0), []) == (None, -1.0)


def test_threshold_default_is_070():
    assert face_config.THRESHOLD == pytest.approx(0.70)


# ---------- availability -----------------------------------------------------------------------------------------
def test_mode_zero_turns_face_matching_off():
    assert face_service.available({"FACE_MODE": "0"}) is False


def test_auto_mode_is_off_when_libraries_or_model_are_missing():
    with mock.patch.object(face_service, "_libs", side_effect=ImportError("no torch")):
        assert face_service.available({"FACE_MODE": "auto"}) is False


def test_auto_mode_is_off_when_the_yunet_file_is_missing(tmp_path):
    with mock.patch.object(face_service, "_libs", libs(lambda f: f)), \
            mock.patch.object(face_config, "YUNET_PATH", str(tmp_path / "missing.onnx")):
        assert face_service.available({"FACE_MODE": "auto"}) is False


def test_required_mode_refuses_to_start_without_models():
    with mock.patch.object(face_service, "_libs", side_effect=ImportError("no torch")):
        with pytest.raises(RuntimeError, match="FACE_MODE=1"):
            face_service.available({"FACE_MODE": "1"})


def test_available_when_libraries_and_model_exist(tmp_path):
    model = tmp_path / "yunet.onnx"
    model.write_bytes(b"x")
    with mock.patch.object(face_service, "_libs", libs(lambda f: f)), mock.patch.object(face_config, "YUNET_PATH", str(model)):
        assert face_service.available({"FACE_MODE": "auto"}) is True


# ---------- YuNet detector (OpenCV mocked) -----------------------------------------------------------------------
def detector_with(faces, tmp_path):
    from backend.services.face import detector
    model = tmp_path / "yunet.onnx"
    model.write_bytes(b"x")
    fake = SimpleNamespace(detect=lambda frame: (None, faces))
    return detector, mock.patch.object(detector, "YUNET_PATH", str(model)), mock.patch.object(detector.cv2.FaceDetectorYN, "create", return_value=fake)


def test_detector_needs_the_model_file(tmp_path):
    from backend.services.face import detector
    with mock.patch.object(detector, "YUNET_PATH", str(tmp_path / "nope.onnx")):
        with pytest.raises(SystemExit, match="YuNet model not found"):
            detector.detect_face(np.zeros((100, 100, 3), np.uint8))


def test_detector_no_face(tmp_path):
    detector, p1, p2 = detector_with(None, tmp_path)
    with p1, p2, pytest.raises(SystemExit, match="No face detected"):
        detector.detect_face(np.zeros((100, 100, 3), np.uint8))


def test_detector_two_faces(tmp_path):
    two = np.zeros((2, 15), np.float32)
    detector, p1, p2 = detector_with(two, tmp_path)
    with p1, p2, pytest.raises(SystemExit, match="More than one face"):
        detector.detect_face(np.zeros((100, 100, 3), np.uint8))


def test_detector_returns_one_aligned_160_crop(tmp_path):
    face = np.zeros((1, 15), np.float32)
    face[0, :8] = [30, 30, 40, 40, 40, 45, 60, 45]               # x, y, w, h, right eye, left eye
    detector, p1, p2 = detector_with(face, tmp_path)
    with p1, p2:
        crop = detector.detect_face(np.full((120, 120, 3), 90, np.uint8))
    assert crop.shape == (160, 160, 3)


# ---------- FaceNet recognizer (only if torch is installed) ------------------------------------------------------
def test_recognizer_embedding_is_a_unit_vector():
    pytest.importorskip("torch")
    pytest.importorskip("facenet_pytorch")
    import torch
    from backend.services.face import recognizer

    class Net:
        def __call__(self, tensor):
            assert tuple(tensor.shape) == (1, 3, 160, 160)
            return torch.ones(1, 512) * 3
    vec = recognizer.embed(Net(), np.zeros((160, 160, 3), np.uint8))
    assert vec.shape == (512,) and float(np.linalg.norm(vec)) == pytest.approx(1.0, abs=1e-5)


# ---------- the HTTP flow with face matching switched on --------------------------------------------------------
@pytest.fixture
def face_app(tmp_path, monkeypatch):
    monkeypatch.setattr("backend.services.password_reset_service.send_otp", lambda *a: None)
    monkeypatch.setattr(face_service, "available", lambda cfg: True)
    monkeypatch.setattr(face_service, "embed_data_url", fake_embed)
    return make_app(tmp_path, FACE_MODE="1", FACE_ENFORCE=True)


@pytest.fixture
def two_lenders(face_app):
    from tests.conftest import Api
    api = Api(face_app)
    return api, api.user("a@x.org", "9876543210", "Asha"), api.user("b@x.org", "9123456780", "Bala")


def lend(api, client, tag, **kw):
    return api.loan(client, photo=photo(tag), **kw)


def test_lending_records_that_the_face_was_checked(two_lenders):
    api, a, _ = two_lenders
    r = lend(api, a, b"\x00one")
    assert r.status_code == 201 and r.json["faceChecked"] is True


def test_photo_without_a_face_is_refused(two_lenders):
    api, a, _ = two_lenders
    r = lend(api, a, b"noface")
    assert r.status_code == 400 and "No face detected" in r.json["message"]


def test_same_face_under_other_details_is_refused(two_lenders):
    api, a, b = two_lenders
    assert lend(api, a, b"\x00one").status_code == 201
    r = lend(api, b, b"\x00one", name="Other Person", aadhaar="999999999999", mobile="9111111111")
    assert r.status_code == 409 and "already registered under different" in r.json["message"]


def test_different_face_for_registered_borrower_is_refused(two_lenders):
    api, a, b = two_lenders
    assert lend(api, a, b"\x00one").status_code == 201
    r = lend(api, b, b"\x01two")                                  # same Aadhaar + mobile, a different face
    assert r.status_code == 409 and "does not match" in r.json["message"]


def test_same_borrower_same_face_second_lender_is_accepted(two_lenders):
    api, a, b = two_lenders
    assert lend(api, a, b"\x00one").status_code == 201
    assert lend(api, b, b"\x00one", amount=50_000).status_code == 201


def test_face_enforcement_can_be_turned_off(tmp_path, monkeypatch):
    from tests.conftest import Api
    monkeypatch.setattr(face_service, "available", lambda cfg: True)
    monkeypatch.setattr(face_service, "embed_data_url", fake_embed)
    api = Api(make_app(tmp_path, FACE_MODE="1", FACE_ENFORCE=False))
    a, b = api.user("a@x.org", "9876543210", "Asha"), api.user("b@x.org", "9123456780", "Bala")
    assert lend(api, a, b"\x00one").status_code == 201
    assert lend(api, b, b"\x00one", name="Other Person", aadhaar="999999999999", mobile="9111111111").status_code == 201


def test_face_check_finds_an_existing_borrower(two_lenders):
    api, a, b = two_lenders
    lend(api, a, b"\x00one")
    r = api.post("/borrowers/face-check", {"photo": photo(b"\x00one"), "aadhaar": "123456789012", "mobile": "9000000001"}, b)
    body = r.json
    assert r.status_code == 200 and body["matched"] is True and body["sameAsEntered"] is True
    assert body["borrower"]["name"] == "Ravi Kumar" and "123456789012" not in str(body)


def test_face_check_flags_a_face_typed_with_other_ids(two_lenders):
    api, a, b = two_lenders
    lend(api, a, b"\x00one")
    r = api.post("/borrowers/face-check", {"photo": photo(b"\x00one"), "aadhaar": "999999999999", "mobile": "9111111111"}, b)
    assert r.json["matched"] is True and r.json["sameAsEntered"] is False


def test_face_check_unknown_face_and_no_face(two_lenders):
    api, a, b = two_lenders
    lend(api, a, b"\x00one")
    assert api.post("/borrowers/face-check", {"photo": photo(b"\x02new")}, b).json == {"matched": False}
    r = api.post("/borrowers/face-check", {"photo": photo(b"noface")}, b)
    assert r.status_code == 400


def test_face_check_needs_login_and_is_rate_limited(two_lenders, face_app):
    api, a, _ = two_lenders
    assert face_app.test_client().post("/api/borrowers/face-check", json={"photo": photo()}, headers=CSRF).status_code == 401
    codes = [api.post("/borrowers/face-check", {"photo": photo(b"\x02new")}, a).status_code for _ in range(21)]
    assert codes[:20] == [200] * 20 and codes[20] == 429


def test_face_check_when_matching_is_disabled(api, lender_a):
    a = lender_a
    r = api.post("/borrowers/face-check", {"photo": photo()}, a)
    assert r.status_code == 503 and "not enabled" in r.json["message"]


def test_lending_without_face_matching_skips_the_photo_check(api, lender_a):
    r = api.loan(lender_a, photo=photo(b"noface"))
    assert r.status_code == 201 and r.json["faceChecked"] is False


def test_embedding_is_stored_in_the_database(two_lenders, face_app):
    from backend.repositories import database
    api, a, _ = two_lenders
    lend(api, a, b"\x00one")
    db = database.connect(face_app.config["DB_PATH"])
    blob = db.execute("SELECT embedding FROM borrowers").fetchone()[0]
    db.close()
    assert blob == struct.pack("4f", 1.0, 0.0, 0.0, 0.0)
