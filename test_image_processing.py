"""Run:  python -m unittest backend.tests.test_image_processing -v

Validation, storage and matching run with the standard library + numpy. The OpenCV tests are skipped if cv2 is not installed.
YuNet / FaceNet themselves are not run here (they need the model files and torch).
"""
import base64, io, tempfile, unittest
from pathlib import Path
from unittest import mock

from backend.tests.test_api import H, JPEG, JPEG_BYTES, JPEG_MAGIC, Base, photo      # importing it also points photo storage at a temp folder
from image_processing import FaceError, ImageError, face_matching, image_upload, image_validation

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"pngbytes"


def data_url(kind, raw):
    return f"data:image/{kind};base64," + base64.b64encode(raw).decode()


class Validation(unittest.TestCase):
    def test_good_jpeg_and_png(self):
        self.assertEqual(image_validation.validate(JPEG), ("jpeg", JPEG_BYTES))
        self.assertEqual(image_validation.validate(data_url("png", PNG_BYTES)), ("png", PNG_BYTES))

    def test_form_can_allow_jpeg_only(self):
        msg = image_validation.error_message(data_url("png", PNG_BYTES), allowed=("jpeg",))
        self.assertEqual(msg, "The borrower image must be a JPEG under 1 MB.")
        self.assertIsNone(image_validation.error_message(JPEG, allowed=("jpeg",)))

    def test_bad_uploads_are_refused(self):
        too_big = "data:image/jpeg;base64," + "A" * image_validation.MAX_DATA_URL_CHARS
        for bad in (None, 12, "", "hello", "data:image/gif;base64,AAAA", "data:image/jpeg;base64,@@@", "data:image/jpeg;base64,AAA", too_big):
            self.assertIsNotNone(image_validation.error_message(bad), repr(bad)[:40])

    def test_content_must_match_the_declared_type(self):
        msg = image_validation.error_message(data_url("jpeg", b"this is just text"))
        self.assertIn("not a real JPEG", msg)
        self.assertIn("not a real PNG", image_validation.error_message(data_url("png", JPEG_BYTES)))


class Storage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name) / "nested" / "photos"                 # created on first save

    def test_save_load_delete(self):
        ref = image_upload.save(image_upload.receive(JPEG), self.dir)
        self.assertRegex(ref, r"^[0-9a-f]{32}\.jpg$")
        self.assertEqual(image_upload.load(ref, self.dir), (JPEG_BYTES, "image/jpeg"))
        self.assertEqual([p.name for p in self.dir.iterdir()], [ref])         # no .part file left behind
        image_upload.delete(ref, self.dir)
        self.assertIsNone(image_upload.load(ref, self.dir))
        image_upload.delete(ref, self.dir)                                   # deleting twice is fine

    def test_png_keeps_its_type_and_names_are_unique(self):
        a = image_upload.save(image_upload.receive(data_url("png", PNG_BYTES)), self.dir)
        b = image_upload.save(image_upload.receive(data_url("png", PNG_BYTES)), self.dir)
        self.assertNotEqual(a, b)
        self.assertEqual(image_upload.load(a, self.dir)[1], "image/png")

    def test_old_rows_with_a_data_url_still_load(self):
        self.assertEqual(image_upload.load(JPEG, self.dir), (JPEG_BYTES, "image/jpeg"))
        image_upload.delete(JPEG, self.dir)                                  # nothing to remove, no error

    def test_names_that_are_not_ours_are_never_opened(self):
        (self.dir.parent / "secret.jpg").parent.mkdir(parents=True, exist_ok=True)
        (self.dir.parent / "secret.jpg").write_bytes(b"x")
        for ref in (None, "", "../secret.jpg", "secret.jpg", "/etc/passwd", "a" * 32 + ".exe"):
            self.assertIsNone(image_upload.load(ref, self.dir), ref)

    def test_receive_raises_image_error(self):
        with self.assertRaises(ImageError):
            image_upload.receive("nope")


class FaceAvailability(unittest.TestCase):
    def test_modes(self):
        self.assertFalse(image_upload.available("0"))
        with mock.patch.object(image_upload.importlib, "import_module", side_effect=ImportError("no torch")):
            self.assertFalse(image_upload.available("auto"))
            with self.assertRaisesRegex(RuntimeError, "FACE_MODE=1"):
                image_upload.available("1")


class Matching(unittest.TestCase):
    def vec(self, *v):
        import numpy as np
        a = np.array(v, np.float32)
        return (a / np.linalg.norm(a)).tobytes()

    def test_best_match_above_threshold(self):
        rows = [("far", self.vec(0, 1, 0)), ("near", self.vec(1, 0.1, 0)), ("empty", None)]
        with mock.patch.object(face_matching, "THRESHOLD", 0.7):
            bid, score = face_matching.best_match(self.vec(1, 0, 0), rows)
        self.assertEqual(bid, "near"); self.assertGreater(score, 0.9)

    def test_nothing_close_enough(self):
        with mock.patch.object(face_matching, "THRESHOLD", 0.7):
            self.assertEqual(face_matching.best_match(self.vec(1, 0, 0), [("x", self.vec(0, 1, 0))])[0], None)
            self.assertEqual(face_matching.best_match(self.vec(1, 0, 0), []), (None, -1.0))


try:
    import cv2, numpy as np
except ImportError:
    cv2 = None


@unittest.skipIf(cv2 is None, "OpenCV not installed")
class OpenCvSteps(unittest.TestCase):
    def jpeg_bytes(self, w=200, h=160):
        from PIL import Image
        buf = io.BytesIO(); Image.new("RGB", (w, h), (120, 60, 30)).save(buf, "JPEG"); return buf.getvalue()

    def test_decode(self):
        from image_processing import image_preprocessing as pre
        self.assertEqual(pre.decode_image(self.jpeg_bytes()).shape, (160, 200, 3))
        with self.assertRaises(ImageError):
            pre.decode_image(b"not an image")

    def test_align_and_facenet_input(self):
        from image_processing import image_preprocessing as pre
        frame = pre.decode_image(self.jpeg_bytes())
        face_row = np.array([50, 40, 80, 80, 70, 70, 110, 72, 90, 90, 75, 110, 105, 110, 0.99], np.float32)
        crop = pre.align_face(frame, face_row)
        self.assertEqual(crop.shape, (160, 160, 3))
        x = pre.to_facenet_input(crop)
        self.assertEqual((x.shape, x.dtype), ((3, 160, 160), np.float32))
        self.assertTrue(-1.01 <= x.min() and x.max() <= 1.01)

    def test_detection_rules(self):
        from image_processing import face_detection as fd
        frame = np.zeros((100, 100, 3), np.uint8)
        one, two = np.zeros(15, np.float32), np.zeros(15, np.float32)
        for faces, expect in ((None, "No face"), (np.array([one, two]), "More than one"), (np.array([one]), None)):
            fake = mock.MagicMock(); fake.FaceDetectorYN.create.return_value.detect.return_value = (None, faces)
            with mock.patch.object(fd, "cv2", fake), mock.patch.object(fd, "model_exists", lambda: True):
                if expect:
                    with self.assertRaisesRegex(FaceError, expect):
                        fd.detect(frame)
                else:
                    self.assertEqual(len(fd.detect(frame)), 15)

    def test_missing_model_file(self):
        from image_processing import face_detection as fd
        with mock.patch.object(fd, "model_exists", lambda: False), self.assertRaises(FileNotFoundError):
            fd.detect(np.zeros((10, 10, 3), np.uint8))


class PhotoThroughTheApi(Base):
    def db(self):
        from backend.database import connect
        return connect(self.app.config["DB_PATH"])

    def files(self):
        return sorted(p.name for p in Path(self.app.config["IMAGE_STORAGE_DIR"]).glob("*.jpg"))

    def test_photo_is_saved_as_a_file_and_the_database_keeps_only_its_name(self):
        a = self.user("a@x.org", "9876543210", "Asha")
        before = set(self.files())
        self.assertEqual(self.loan(a).status_code, 201)
        new = set(self.files()) - before
        self.assertEqual(len(new), 1)
        stored = self.db().execute("SELECT photo FROM borrowers").fetchone()[0]
        self.assertEqual(stored, next(iter(new)))
        item = a.get("/api/lendings").json["items"][0]
        self.assertEqual(a.get(item["photoUrl"]).data, JPEG_BYTES)

    def test_photo_file_is_removed_with_the_last_loan(self):
        a = self.user("a@x.org", "9876543210", "Asha")
        before = set(self.files())
        self.loan(a)
        r = self.post("/lendings/remove", dict(name="Ravi Kumar", aadhaar="123456789012", mobile="9000000001", password="Loanpass1"), a)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(set(self.files()), before)

    def test_a_second_lender_does_not_save_a_second_copy(self):
        a, b = self.user("a@x.org", "9876543210", "Asha"), self.user("b@x.org", "9123456780", "Bala")
        before = set(self.files())
        self.loan(a); self.loan(b)
        self.assertEqual(len(set(self.files()) - before), 1)

    def test_failed_save_leaves_no_photo_file_behind(self):
        from backend.services import prediction_service
        a = self.user("a@x.org", "9876543210", "Asha")
        before = set(self.files())
        with mock.patch.object(prediction_service, "refresh_loan_risk", side_effect=RuntimeError("boom")):
            self.assertEqual(self.loan(a).status_code, 500)
        self.assertEqual(set(self.files()), before)

    def test_old_row_with_a_data_url_is_still_served(self):
        a = self.user("a@x.org", "9876543210", "Asha")
        self.loan(a)
        d = self.db(); d.execute("UPDATE borrowers SET photo = ?", (JPEG,)); d.commit()
        item = a.get("/api/lendings").json["items"][0]
        r = a.get(item["photoUrl"])
        self.assertEqual((r.status_code, r.mimetype, r.data), (200, "image/jpeg", JPEG_BYTES))

    def test_missing_photo_file_is_a_404(self):
        a = self.user("a@x.org", "9876543210", "Asha")
        self.loan(a)
        item = a.get("/api/lendings").json["items"][0]
        for f in Path(self.app.config["IMAGE_STORAGE_DIR"]).glob("*.jpg"):
            f.unlink()
        self.assertEqual(a.get(item["photoUrl"]).status_code, 404)

    def test_fake_images_are_refused(self):
        a = self.user("a@x.org", "9876543210", "Asha")
        for bad in (data_url("jpeg", b"plain text pretending to be a photo"), data_url("png", PNG_BYTES), "data:image/jpeg;base64,!!"):
            r = self.loan(a, photo=bad)
            self.assertEqual(r.status_code, 400, bad[:30])
            self.assertIn("image", r.json["message"].lower())

    def test_face_check_with_a_bad_image_is_a_400(self):
        a = self.user("a@x.org", "9876543210", "Asha")
        with mock.patch.object(image_upload, "available", lambda mode="auto": True):
            r = self.post("/borrowers/face-check", dict(photo="data:image/gif;base64,AAAA"), a)
        self.assertEqual(r.status_code, 400)
        self.assertIn("JPEG or PNG", r.json["message"])


if __name__ == "__main__":
    unittest.main()
