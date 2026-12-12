"""Backend behaviour: lending rules, borrower registry, pagination, security headers, errors, health, site routes."""
from pathlib import Path
from unittest import mock

import pytest

from backend.repositories import database
from backend.services import presenters
from backend.validators import common as C, lending_validator as V
from backend.models.errors import ApiError
from tests.conftest import CSRF, make_app, photo

KEY = dict(name="Ravi Kumar", aadhaar="123456789012", mobile="9000000001")
CONTACT = dict(first="A", last="B", email="a@x.org", phone="9876543210", message="hello there, friend")


# ---------- borrower registry ------------------------------------------------------------------------------------
def test_other_lender_sees_existing_loan_with_date_time_and_lender_phone(api, lender_a, lender_b):
    assert api.loan(lender_a).status_code == 201
    r = api.post("/borrowers/check", dict(KEY, name="  ravi   KUMAR "), lender_b).json
    assert r["confirmed"]
    loan = r["loans"][0]
    assert (loan["amount"], loan["lenderName"], loan["lenderPhone"], loan["isMine"]) == ("1000.00", "Asha Rao", "9876543210", False)
    assert loan["date"].count(" ") == 2 and loan["time"].endswith("IST")
    assert r["borrower"]["mobile"] == "******0001"
    assert "123456789012" not in str(r)                       # the Aadhaar number never leaves the server


def test_check_unknown_and_mismatched_name(api, lender_a, lender_b):
    api.loan(lender_a)
    assert api.post("/borrowers/check", dict(KEY, aadhaar="999999999999"), lender_b).json == {"exists": False}
    r = api.post("/borrowers/check", dict(KEY, name="Someone Else"), lender_b).json
    assert r["exists"] and not r["confirmed"] and "loans" not in r


def test_second_lender_can_lend_but_name_must_match_and_no_duplicates(api, lender_a, lender_b):
    assert api.loan(lender_a).status_code == 201
    assert "already exists" in api.loan(lender_a).json["message"]
    assert "different name" in api.loan(lender_b, name="Fake Name").json["message"]
    assert api.loan(lender_b, amount=50000).status_code == 201
    r = api.post("/borrowers/check", KEY, lender_a).json
    assert len(r["loans"]) == 2 and r["totalDue"] == "1500.00"


def test_check_is_rate_limited(api, lender_a):
    codes = [api.post("/borrowers/check", KEY, lender_a).status_code for _ in range(41)]
    assert codes[:40] == [200] * 40 and codes[40] == 429


# ---------- create / edit / remove -------------------------------------------------------------------------------
def test_edit_confirms_owner_and_does_old_loan_minus_paying(api, lender_a, lender_b):
    api.loan(lender_a)
    r = api.post("/lendings/lookup", KEY, lender_a).json
    assert r["confirmed"] and (r["name"], r["due"], r["aadhaarLast4"]) == ("Ravi Kumar", 100000, "9012")
    assert api.post("/lendings/lookup", KEY, lender_b).json is None                          # not B's loan
    assert api.post("/lendings/lookup", dict(KEY, name="Other Person"), lender_a).json["confirmed"] is False
    c = dict(KEY, password="Loanpass1")
    assert api.post("/lendings/update", dict(c, paying=25050), lender_a).json["due"] == 74950
    assert api.post("/lendings/update", dict(c, paying=4950), lender_a).json["due"] == 70000
    assert "more than the old loan" in api.post("/lendings/update", dict(c, paying=70001), lender_a).json["message"]
    assert api.post("/lendings/update", dict(c, paying=0), lender_a).status_code == 400
    assert api.post("/lendings/update", dict(KEY, password="Wrongpass1", paying=100), lender_a).status_code == 404
    assert api.post("/lendings/update", dict(c, paying=100), lender_b).status_code == 404
    assert api.post("/lendings/update", dict(c, paying=70000), lender_a).json["due"] == 0


def test_loan_password_is_locked_after_five_wrong_guesses(api, lender_a):
    api.loan(lender_a)
    for _ in range(5):
        assert api.post("/lendings/find", dict(KEY, password="Wrongpass1"), lender_a).status_code == 404
    assert api.post("/lendings/find", dict(KEY, password="Loanpass1"), lender_a).status_code == 429
    ghost = dict(KEY, aadhaar="999999999999")                  # unknown borrower locks the same way
    for _ in range(5):
        api.post("/lendings/find", dict(ghost, password="Wrongpass1"), lender_a)
    assert api.post("/lendings/find", dict(ghost, password="Wrongpass1"), lender_a).status_code == 429


def test_remove_and_lists(api, lender_a):
    api.loan(lender_a)
    assert lender_a.get("/api/lendings").json["items"][0]["name"] == "Ravi Kumar"
    row = lender_a.get("/api/results").json["items"][0]
    assert (row["ref"], row["amount"], row["status"]) == ("FT-0001", "1000.00", "Pending")
    assert api.post("/lendings/remove", dict(KEY, password="bad-pass-1"), lender_a).status_code == 404
    assert api.post("/lendings/remove", dict(KEY, password="Loanpass1"), lender_a).status_code == 200
    assert lender_a.get("/api/lendings").json["items"] == []
    assert api.post("/borrowers/check", KEY, lender_a).json["exists"] is False


@pytest.mark.parametrize("override", [
    dict(aadhaar="123"), dict(mobile="12345"), dict(occupation="astronaut"), dict(status="Royal"), dict(amount=0),
    dict(amount=-5), dict(amount="100"), dict(age=17), dict(age=101), dict(income=-1), dict(email="bad"),
    dict(password="short"), dict(agreementData="data:text/html;base64,AAAA"), dict(photo="data:image/png;base64,AAAA"),
])
def test_new_lending_validation(api, lender_a, override):
    assert api.loan(lender_a, **override).status_code == 400


def test_agreement_filename_is_sanitised(api, lender_a):
    api.loan(lender_a, agreementName="../../evil<script>.txt")
    item = lender_a.get("/api/lendings").json["items"][0]
    assert "<" not in item["fileName"] and "/" not in item["fileName"]


# ---------- risk -------------------------------------------------------------------------------------------------
def test_risk_is_scored_on_create_and_refreshed_after_payments(api, app, lender_a):
    r = api.loan(lender_a).json
    assert r["risk"] in ("NO", "LOW", "MEDIUM", "MEDIUM_HIGH", "HIGH")
    assert r["riskVotes"]["frequency"] is None and r["faceChecked"] is False
    key = dict(KEY, password="Loanpass1")
    assert "risk" in api.post("/lendings/update", dict(key, paying=25000), lender_a).json
    db = database.connect(app.config["DB_PATH"])
    db.execute("UPDATE payments SET paid_at = '2026-01-01T00:00:00+00:00'")
    db.commit()
    db.close()
    api.post("/lendings/update", dict(key, paying=25000), lender_a)
    row = lender_a.get("/api/results").json["items"][0]
    assert row["status"] == "Part paid" and "risk:" in row["type"]


# ---------- pagination / on-demand files -------------------------------------------------------------------------
def make_loans(api, client, n):
    for i in range(n):
        r = api.loan(client, name=f"Person {i}", aadhaar=f"1000000000{i:02d}", mobile=f"90000000{i:02d}")
        assert r.status_code == 201


def test_list_is_light_and_paginated(api, lender_a):
    make_loans(api, lender_a, 5)
    r = lender_a.get("/api/lendings?page=1&per_page=2").json
    assert (len(r["items"]), r["page"], r["perPage"], r["total"], r["hasMore"]) == (2, 1, 2, 5, True)
    assert set(r["items"][0]) == {"id", "name", "fileName", "date", "photoUrl", "fileUrl"}
    assert "base64" not in str(r)
    last = lender_a.get("/api/lendings?page=3&per_page=2").json
    assert len(last["items"]) == 1 and last["hasMore"] is False
    assert lender_a.get("/api/lendings?page=9&per_page=2").json["items"] == []
    refs = [x["ref"] for p in (1, 2, 3) for x in lender_a.get(f"/api/results?page={p}&per_page=2").json["items"]]
    assert refs == [f"FT-000{i}" for i in range(1, 6)]
    for q in ("page=0", "per_page=0", "per_page=500", "page=x"):
        assert lender_a.get("/api/lendings?" + q).status_code == 400, q
    assert lender_a.get("/api/me").json["stats"] == {"active": 5, "approved": 0, "pending": 5}


def test_photo_and_agreement_are_owner_only(api, app, lender_a, lender_b):
    api.loan(lender_a)
    item = lender_a.get("/api/lendings").json["items"][0]
    ph, ag = lender_a.get(item["photoUrl"]), lender_a.get(item["fileUrl"])
    assert (ph.status_code, ph.mimetype, ph.data) == (200, "image/jpeg", b"jpegbytes")
    assert "private" in ph.headers["Cache-Control"]
    assert (ag.status_code, ag.data) == (200, b"agreement")
    assert "attachment" in ag.headers["Content-Disposition"] and "a.txt" in ag.headers["Content-Disposition"]
    assert ag.headers["Cache-Control"] == "no-store"
    assert lender_b.get(item["photoUrl"]).status_code == 404
    assert lender_b.get(item["fileUrl"]).status_code == 404
    assert lender_a.get("/api/lendings/99999/photo").status_code == 404
    assert app.test_client().get(item["photoUrl"]).status_code == 401


def test_indexes_exist(app):
    db = database.connect(app.config["DB_PATH"])
    names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}
    db.close()
    assert {"idx_loans_lender", "idx_payments_loan", "idx_sessions_exp", "idx_rate_hits"} <= names


def test_aadhaar_is_not_stored_in_clear(api, app, lender_a):
    api.loan(lender_a)
    db = database.connect(app.config["DB_PATH"])
    dump = " ".join(str(tuple(r)) for t in ("borrowers", "loans") for r in db.execute(f"SELECT * FROM {t}"))
    db.close()
    assert "123456789012" not in dump


# ---------- contact / rate limits / proxies ----------------------------------------------------------------------
def post_contact(client, **headers):
    return client.post("/api/contact", json=CONTACT, headers={**CSRF, **headers})


def test_contact_is_saved_and_rate_limited(app):
    c = app.test_client()
    assert [post_contact(c).status_code for _ in range(5)] == [201] * 5
    assert post_contact(c).status_code == 429


def test_contact_validation(app):
    r = app.test_client().post("/api/contact", json=dict(CONTACT, message="hi"), headers=CSRF)
    assert r.status_code == 400


def test_rate_limits_are_shared_between_workers(app, tmp_path):
    first, second = app.test_client(), make_app(tmp_path).test_client()
    for _ in range(3):
        post_contact(first)
    assert [post_contact(second).status_code for _ in range(2)] == [201, 201]
    assert post_contact(second).status_code == 429


def test_proxyfix_uses_forwarded_address_only_when_trusted(tmp_path):
    def client(n):
        folder = tmp_path / f"p{n}"
        folder.mkdir()
        return make_app(folder, TRUSTED_PROXIES=n).test_client()
    trusted, direct = client(1), client(0)
    for c, expected in ((trusted, 201), (direct, 429)):
        for _ in range(5):
            post_contact(c, **{"X-Forwarded-For": "1.1.1.1"})
        assert post_contact(c, **{"X-Forwarded-For": "2.2.2.2"}).status_code == expected


# ---------- health / errors / headers ----------------------------------------------------------------------------
def test_health_endpoints(app):
    c = app.test_client()
    assert c.get("/health").json == {"status": "ok"}
    assert c.get("/health/ready").json == {"status": "ok"}
    assert c.get("/health/other").status_code == 404


def test_ready_reports_503_when_database_breaks(app):
    with mock.patch("backend.routes.health_routes.get_db", side_effect=RuntimeError("db down")):
        r = app.test_client().get("/health/ready")
    assert (r.status_code, r.json) == (503, {"status": "unavailable"})


def test_errors_are_json_and_never_leak_details(app):
    c = app.test_client()
    r = c.get("/api/nothing")
    assert (r.status_code, r.json) == (404, {"message": "Not found."})
    assert c.put("/api/login", json={}, headers=CSRF).status_code == 405
    with mock.patch("backend.routes.contact_routes.contact_service.save", side_effect=RuntimeError("secret detail")):
        r = post_contact(c)
    assert (r.status_code, r.json["message"]) == (500, "Something went wrong. Please try again.")
    assert "secret" not in r.get_data(as_text=True)
    big = c.post("/api/login", data="x" * (5 * 1024 * 1024), content_type="application/json", headers=CSRF)
    assert big.status_code == 413


def test_security_headers_on_every_response(app):
    h = app.test_client().get("/health").headers
    assert "default-src 'self'" in h["Content-Security-Policy"]
    assert h["X-Frame-Options"] == "DENY" and h["X-Content-Type-Options"] == "nosniff"
    assert "Strict-Transport-Security" not in h                 # only with Secure cookies / production


def test_hsts_and_secure_cookie_in_production(tmp_path):
    prod = make_app(tmp_path, COOKIE_SECURE=True).test_client()
    assert "Strict-Transport-Security" in prod.get("/health").headers
    prod.post("/api/signup", json=dict(first="A", last="B", email="a@x.org", phone="9876543210", password="Passw0rd!"), headers=CSRF)
    r = prod.post("/api/login", json={"email": "a@x.org", "password": "Passw0rd!"}, headers=CSRF)
    assert "Secure" in r.headers["Set-Cookie"]


def test_api_responses_are_not_cached(api, lender_a):
    assert lender_a.get("/api/me").headers["Cache-Control"] == "no-store"


# ---------- static site ------------------------------------------------------------------------------------------
def site_app(tmp_path, **extra):
    root = tmp_path / "dist"
    (root / "css").mkdir(parents=True)
    for name in ("index.html", "login.html", "services.html", "css/app.abcd1234.css"):
        (root / name).write_text("x")
    (root / "login.html").write_text("<p>hello</p>" * 200)
    return make_app(tmp_path, STATIC_DIR=root, **extra)


def test_protected_pages_cannot_be_reached_by_path_tricks(tmp_path):
    c = site_app(tmp_path).test_client()
    for sneaky in ("/pages/../services.html", "/pages/%2e%2e/services.html", "/./services.html", "/Services.html", "/SERVICES.HTML"):
        r = c.get(sneaky)
        assert (r.status_code, r.headers.get("Location")) == (302, "/login.html"), sneaky


def test_logged_in_user_can_open_protected_pages(tmp_path):
    c = site_app(tmp_path).test_client()
    c.post("/api/signup", json=dict(first="A", last="B", email="a@x.org", phone="9876543210", password="Passw0rd!"), headers=CSRF)
    c.post("/api/login", json=dict(email="a@x.org", password="Passw0rd!"), headers=CSRF)
    r = c.get("/services.html")
    assert r.status_code == 200 and r.headers["Cache-Control"] == "no-store"


def test_static_caching_rules_and_404(tmp_path):
    c = site_app(tmp_path).test_client()
    assert c.get("/").status_code == 200
    assert c.get("/css/app.abcd1234.css").headers["Cache-Control"] == "public, max-age=31536000, immutable"
    assert c.get("/login.html").headers["Cache-Control"] == "no-cache"
    assert c.get("/missing.html").status_code == 404
    assert c.get("/api/anything").status_code == 404 and c.get("/healthz").status_code == 404


def test_text_responses_are_gzipped_only_when_big_enough(tmp_path):
    import gzip
    c = site_app(tmp_path).test_client()
    r = c.get("/login.html", headers={"Accept-Encoding": "gzip"})
    assert r.headers["Content-Encoding"] == "gzip" and b"hello" in gzip.decompress(r.data)
    assert "Content-Encoding" not in c.get("/index.html", headers={"Accept-Encoding": "gzip"}).headers
    assert "Content-Encoding" not in c.get("/login.html").headers


# ---------- validators / presenters ------------------------------------------------------------------------------
def test_validator_helpers():
    assert C.s("  hi  ") == "hi" and C.s(5) == "" and C.s("x" * 500, 10) == "x" * 10
    assert C.is_int(3) and not C.is_int(True) and not C.is_int(3.0)
    assert C.norm_name("  Ravi   KUMAR ") == "ravi kumar"
    with pytest.raises(ApiError):
        C.fail_first({"a": "bad"})


def test_paying_validator():
    assert V.paying({"paying": 10}) == 10
    for bad in (0, -1, "5", None, True):
        with pytest.raises(ApiError):
            V.paying({"paying": bad})


def test_presenters_format_money_dates_and_masks():
    assert presenters.rupees(100050) == "1000.50"
    assert presenters.mask("9000000001") == "******0001"
    date, time_ = presenters.when("2026-01-01T00:00:00+00:00")
    assert (date, time_) == ("01 Jan 2026", "05:30 AM IST")


def test_settings_load_env_overrides(monkeypatch, tmp_path):
    from backend import config
    monkeypatch.setenv("INSTANCE_DIR", str(tmp_path / "inst"))
    monkeypatch.setenv("PORT", "9999")
    monkeypatch.setenv("SMTP_PORT", "2525")
    monkeypatch.setenv("FACE_ENFORCE", "0")
    cfg = config.load()
    assert cfg["SMTP_PORT"] == 2525 and cfg["FACE_ENFORCE"] is False
    assert (tmp_path / "inst" / "secret.key").exists()
    assert config.load()["SECRET_KEY"] == cfg["SECRET_KEY"]      # the key is stable between restarts


def test_dotenv_file_is_read_but_real_environment_wins(monkeypatch, tmp_path):
    from backend.config import settings
    env = tmp_path / ".env"
    env.write_text('# comment\nFT_TEST_A=from-file\nFT_TEST_B="quoted value"\nFT_TEST_C=from-file\nFT_TEST_EMPTY=\nbad line\n')
    monkeypatch.setenv("FT_TEST_C", "from-environment")
    for k in ("FT_TEST_A", "FT_TEST_B", "FT_TEST_EMPTY"):
        monkeypatch.delenv(k, raising=False)
    settings.load_dotenv(env)
    import os
    assert os.environ["FT_TEST_A"] == "from-file"
    assert os.environ["FT_TEST_B"] == "quoted value"
    assert os.environ["FT_TEST_C"] == "from-environment"
    assert "FT_TEST_EMPTY" not in os.environ                      # empty values never override the defaults
    for k in ("FT_TEST_A", "FT_TEST_B"):
        os.environ.pop(k, None)


# ---------- e-mail (SMTP is mocked; nothing is sent) -------------------------------------------------------------
def test_mail_is_printed_in_development_without_smtp(capsys):
    from backend.services import mail_service
    mail_service.send_otp({"SMTP_HOST": ""}, "a@x.org", "Asha", "123456", 10)
    out = capsys.readouterr().out
    assert "123456" in out and "a@x.org" in out and "DEV MAIL" in out


@pytest.mark.parametrize("port,cls", [(587, "SMTP"), (465, "SMTP_SSL")])
def test_mail_uses_starttls_or_ssl_and_logs_in(port, cls):
    from backend.services import mail_service
    cfg = {"SMTP_HOST": "smtp.test", "SMTP_PORT": port, "SMTP_USER": "u", "SMTP_PASSWORD": "p", "SMTP_FROM": "Fintrack <f@x.org>"}
    with mock.patch.object(mail_service.smtplib, cls) as smtp_cls:
        mail_service.send_otp(cfg, "a@x.org", "Asha", "654321", 10)
    smtp = smtp_cls.return_value.__enter__.return_value
    smtp.login.assert_called_once_with("u", "p")
    assert smtp.starttls.called == (cls == "SMTP")
    sent = smtp.send_message.call_args[0][0]
    assert sent["To"] == "a@x.org" and "654321" in sent.get_content()


def test_failed_otp_email_removes_the_unusable_code(api, app, monkeypatch):
    monkeypatch.setattr("backend.services.password_reset_service.send_otp", mock.Mock(side_effect=OSError("smtp down")))
    api.signup()
    assert api.post("/forgot", {"email": "a@x.org"}).status_code == 200      # the caller still sees the same answer
    db = database.connect(app.config["DB_PATH"])
    left = db.execute("SELECT COUNT(*) FROM otps").fetchone()[0]
    db.close()
    assert left == 0
