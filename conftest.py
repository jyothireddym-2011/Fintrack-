"""Shared fixtures for the Fintrack test-suite.

Run everything from the project root:   python -m pytest
Nothing here needs the network, SMTP, torch or the YuNet model: e-mail is captured and face matching is faked.
"""
import base64
import struct
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app import create_app  # noqa: E402
from backend.services import face_service  # noqa: E402

CSRF = {"X-Requested-With": "fintrack"}
AGREEMENT = "data:text/plain;base64," + base64.b64encode(b"agreement").decode()
OUTBOX = []                                   # (e-mail, otp) captured instead of sending mail


def photo(tag=b"jpegbytes"):
    """A tiny 'JPEG' data URL. The bytes are the tag, so tests can decide what the fake face looks like."""
    return "data:image/jpeg;base64," + base64.b64encode(tag).decode()


def fake_embed(data_url):
    """Stand-in for YuNet + FaceNet: the 'face' is decided by the first byte of the photo."""
    seed = base64.b64decode(data_url.split(",")[1])
    if seed == b"noface":
        raise face_service.FaceError("No face detected. Try again.")
    vec = [1.0 if i == (seed[0] % 4) else 0.0 for i in range(4)]
    return struct.pack("4f", *vec)


def make_app(tmp_path, **overrides):
    cfg = {"DB_PATH": str(tmp_path / "test.db"), "INSTANCE": tmp_path, "SECRET_KEY": "test-secret",
           "FACE_MODE": "0", "MAIL_ASYNC": False, "COOKIE_SECURE": False, "RATE_LIMIT_SCALE": 1.0}
    cfg.update(overrides)
    return create_app(cfg)


class Api:
    """Small helper around Flask's test client."""

    def __init__(self, app):
        self.app = app
        self.client = app.test_client()

    def post(self, url, data=None, client=None):
        return (client or self.client).post("/api" + url, json=data if data is not None else {}, headers=CSRF)

    def signup(self, email="a@x.org", phone="9876543210", first="Asha", password="Passw0rd!", client=None):
        return self.post("/signup", {"first": first, "last": "Rao", "email": email, "phone": phone, "password": password}, client)

    def login(self, email="a@x.org", password="Passw0rd!", client=None):
        return self.post("/login", {"email": email, "password": password}, client)

    def user(self, email, phone, first):
        """A new, logged-in browser session for a fresh account."""
        c = self.app.test_client()
        assert self.signup(email, phone, first, client=c).status_code == 201
        assert self.login(email, client=c).status_code == 200
        return c

    def loan(self, client, **kw):
        body = dict(name="Ravi Kumar", email="r@y.com", aadhaar="123456789012", mobile="9000000001", password="Loanpass1",
                    status="Middle class", occupation="employee", age=35, income=4500000, amount=100000,
                    agreementName="a.txt", agreementData=AGREEMENT, photo=photo())
        body.update(kw)
        return self.post("/lendings", body, client)


@pytest.fixture
def app(tmp_path, monkeypatch):
    OUTBOX.clear()
    monkeypatch.setattr("backend.services.password_reset_service.send_otp",
                        lambda cfg, to, first, code, minutes: OUTBOX.append((to, code)))
    return make_app(tmp_path)


@pytest.fixture
def api(app):
    return Api(app)


@pytest.fixture
def outbox():
    return OUTBOX


@pytest.fixture
def lender_a(api):
    return api.user("a@x.org", "9876543210", "Asha")


@pytest.fixture
def lender_b(api):
    return api.user("b@x.org", "9123456780", "Bala")
