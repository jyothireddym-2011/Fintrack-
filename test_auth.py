"""Accounts, sessions, lockouts, CSRF and the forgot-password (OTP) flow."""
import time

import pytest

from backend.repositories import database
from backend.services import auth_service
from backend.services.password_service import borrower_key, check_pw, hash_pw, sha
from tests.conftest import CSRF


# ---------- signup -----------------------------------------------------------------------------------------------
def test_signup_creates_account(api):
    assert api.signup().status_code == 201


def test_signup_twice_says_account_exists(api):
    assert api.signup().status_code == 201
    r = api.signup()
    assert r.status_code == 409 and "already exists" in r.json["message"]
    r = api.signup(email="other@x.org")                         # same phone number
    assert r.status_code == 409 and "phone" in r.json["message"]


@pytest.mark.parametrize("field,value", [
    ("email", "not-an-email"), ("phone", "12345"), ("password", "short"), ("first", ""), ("last", "")])
def test_signup_validation(api, field, value):
    body = {"first": "Asha", "last": "Rao", "email": "a@x.org", "phone": "9876543210", "password": "Passw0rd!"}
    body[field] = value
    r = api.post("/signup", body)
    assert r.status_code == 400 and r.json["message"]


def test_signup_rejects_non_json_body(app):
    r = app.test_client().post("/api/signup", data="nope", content_type="text/plain", headers=CSRF)
    assert r.status_code == 400


def test_signup_is_rate_limited(api):
    codes = [api.signup(email=f"u{i}@x.org", phone=f"98765432{i:02d}").status_code for i in range(11)]
    assert codes == [201] * 10 + [429]


def test_passwords_are_never_stored_in_plain_text(api, app):
    api.signup()
    db = database.connect(app.config["DB_PATH"])
    row = db.execute("SELECT * FROM users").fetchone()
    db.close()
    assert "Passw0rd!" not in str(tuple(row))


# ---------- login / logout ---------------------------------------------------------------------------------------
def test_login_messages_do_not_reveal_which_emails_exist(api):
    api.signup()
    wrong, ghost = api.login(password="nope-nope"), api.login(email="ghost@x.org")
    assert (wrong.status_code, ghost.status_code) == (401, 401)
    assert wrong.json["message"] == "Incorrect email or password."
    assert wrong.json == ghost.json
    assert api.login().status_code == 200


def test_login_sets_a_secure_cookie(api):
    api.signup()
    cookie = api.login().headers["Set-Cookie"]
    assert "sid=" in cookie and "HttpOnly" in cookie and "SameSite=Strict" in cookie


def test_email_is_case_insensitive(api):
    api.signup(email="Asha@X.org")
    assert api.login(email="asha@x.ORG").status_code == 200


def test_lockout_after_five_wrong_passwords(api):
    api.signup()
    for _ in range(5):
        assert api.login(password="bad-password").status_code == 401
    assert api.login().status_code == 429                       # even the right password is refused now


def test_unknown_email_gets_locked_like_a_real_one(api):
    for _ in range(5):
        api.login(email="ghost@x.org", password="bad-password")
    assert api.login(email="ghost@x.org").status_code == 429


def test_lockout_is_shared_between_workers(api, app, tmp_path):
    from tests.conftest import make_app
    api.signup()
    other = make_app(tmp_path).test_client()                    # a second "worker" on the same database
    for _ in range(5):
        api.login(password="bad-password")
    assert api.login(client=other).status_code == 429


def test_me_returns_profile_and_stats(api, lender_a):
    me = lender_a.get("/api/me").json
    assert (me["first"], me["email"], me["phone"]) == ("Asha", "a@x.org", "9876543210")
    assert me["stats"] == {"active": 0, "approved": 0, "pending": 0}
    assert "hash" not in me and "salt" not in me


def test_logout_ends_the_session(api, lender_a):
    assert lender_a.get("/api/me").status_code == 200
    assert api.post("/logout", client=lender_a).status_code == 200
    assert lender_a.get("/api/me").status_code == 401


def test_expired_session_is_rejected_and_removed(api, app, lender_a):
    db = database.connect(app.config["DB_PATH"])
    db.execute("UPDATE sessions SET exp = ?", (time.time() - 10,))
    db.commit()
    db.close()
    assert lender_a.get("/api/me").status_code == 401


def test_forged_session_cookie_is_rejected(app):
    c = app.test_client()
    c.set_cookie("sid", "f" * 64)
    assert c.get("/api/me").status_code == 401


# ---------- CSRF / protected routes ------------------------------------------------------------------------------
def test_api_writes_need_csrf_header_and_same_origin(app):
    c = app.test_client()
    assert c.post("/api/login", json={}).status_code == 403
    r = c.post("/api/login", json={}, headers={**CSRF, "Origin": "https://evil.example"})
    assert r.status_code == 403
    r = c.post("/api/login", json={"email": "a@x.org", "password": "x"}, headers={**CSRF, "Origin": "http://localhost"})
    assert r.status_code == 401                                 # passed CSRF, failed login


def test_protected_api_needs_login(api, app):
    c = app.test_client()
    assert c.get("/api/me").status_code == 401
    assert c.get("/api/lendings").status_code == 401
    assert c.get("/api/results").status_code == 401
    assert api.post("/lendings/lookup", client=c).status_code == 401


# ---------- forgot password (OTP) --------------------------------------------------------------------------------
def test_forgot_answer_is_identical_for_real_and_unknown_emails(api, outbox):
    api.signup()
    ghost, real = api.post("/forgot", {"email": "ghost@x.org"}), api.post("/forgot", {"email": "a@x.org"})
    assert (ghost.status_code, real.status_code) == (200, 200)
    assert ghost.json == real.json
    assert [to for to, _ in outbox] == ["a@x.org"]              # only a real account gets an e-mail


def test_full_otp_reset_flow(api, outbox):
    api.signup()
    api.login()
    api.post("/forgot", {"email": "a@x.org"})
    _, code = outbox[-1]
    assert len(code) == 6 and code.isdigit()
    assert api.post("/forgot", {"email": "a@x.org"}).status_code == 429          # 60 s cooldown
    wrong = "000000" if code != "000000" else "111111"
    assert "4 attempts left" in api.post("/verify-otp", {"email": "a@x.org", "otp": wrong}).json["message"]
    assert api.post("/reset-password", {"email": "a@x.org", "resetToken": "x" * 64, "password": "Newpass99"}).status_code == 400
    token = api.post("/verify-otp", {"email": "a@x.org", "otp": code}).json["resetToken"]
    assert api.post("/reset-password", {"email": "a@x.org", "resetToken": token, "password": "short"}).status_code == 400
    assert api.post("/reset-password", {"email": "a@x.org", "resetToken": token, "password": "Newpass99"}).status_code == 200
    assert api.post("/reset-password", {"email": "a@x.org", "resetToken": token, "password": "Again1234"}).status_code == 400  # single use
    assert api.login(password="Passw0rd!").json["message"] == "Incorrect email or password."
    assert api.login(password="Newpass99").status_code == 200


def test_otp_dies_after_five_wrong_tries(api, outbox):
    api.signup()
    api.post("/forgot", {"email": "a@x.org"})
    code = outbox[-1][1]
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(5):
        r = api.post("/verify-otp", {"email": "a@x.org", "otp": wrong})
    assert "Too many wrong codes" in r.json["message"]
    assert api.post("/verify-otp", {"email": "a@x.org", "otp": code}).status_code == 400


def test_expired_otp_is_refused(api, app, outbox):
    api.signup()
    api.post("/forgot", {"email": "a@x.org"})
    code = outbox[-1][1]
    db = database.connect(app.config["DB_PATH"])
    db.execute("UPDATE otps SET exp = ?", (time.time() - 1,))
    db.commit()
    db.close()
    r = api.post("/verify-otp", {"email": "a@x.org", "otp": code})
    assert r.status_code == 400 and "expired" in r.json["message"]


def test_verify_without_asking_for_a_code(api):
    r = api.post("/verify-otp", {"email": "a@x.org", "otp": "123456"})
    assert r.status_code == 400 and "Ask for a new code" in r.json["message"]


def test_password_reset_logs_the_user_out_everywhere(api, outbox, lender_a):
    api.post("/forgot", {"email": "a@x.org"})
    token = api.post("/verify-otp", {"email": "a@x.org", "otp": outbox[-1][1]}).json["resetToken"]
    assert api.post("/reset-password", {"email": "a@x.org", "resetToken": token, "password": "Newpass99"}).status_code == 200
    assert lender_a.get("/api/me").status_code == 401


def test_forgot_is_limited_per_hour(api, app):
    api.signup()
    db = database.connect(app.config["DB_PATH"])
    # the 60 s gap is a separate limit; clear it each time so only the hourly cap is being tested
    statuses = []
    for _ in range(7):
        db.execute("DELETE FROM rate_hits WHERE key LIKE 'forgot-email-m:%'")
        db.commit()
        statuses.append(api.post("/forgot", {"email": "a@x.org"}).status_code)
    db.close()
    assert statuses[:5] == [200] * 5 and statuses[5] == 429


# ---------- password helpers -------------------------------------------------------------------------------------
def test_password_hash_roundtrip():
    salt, h = hash_pw("Secret123")
    assert check_pw("Secret123", salt, h) is True
    assert check_pw("secret123", salt, h) is False
    assert hash_pw("Secret123")[1] != h                         # a new random salt every time


def test_check_pw_for_a_missing_record_is_false():
    assert check_pw("anything", None, None) is False


def test_borrower_key_is_stable_and_keyed():
    k = borrower_key("s1", "123456789012", "9000000001")
    assert k == borrower_key("s1", "123456789012", "9000000001")
    assert k != borrower_key("s2", "123456789012", "9000000001")
    assert "123456789012" not in k


def test_sha_is_deterministic():
    assert sha("abc") == sha("abc") and sha("abc") != sha("abd")


def test_now_iso_is_utc():
    assert auth_service.now_iso().endswith("+00:00")
