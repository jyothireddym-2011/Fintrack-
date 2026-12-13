"""Run:  python -m unittest backend.tests.test_api -v     (no extra packages needed; face matching is replaced by a stand-in)"""
import atexit, base64, os, re, shutil, tempfile, unittest
from pathlib import Path
from unittest import mock

_PHOTOS = tempfile.mkdtemp()                 # saved photos go here, not into image_processing/storage
os.environ["IMAGE_STORAGE_DIR"] = _PHOTOS
atexit.register(shutil.rmtree, _PHOTOS, True)

from backend.app import create_app
from backend.services import auth_service

REAL_SEND_OTP = auth_service.send_otp          # Base.setUp swaps send_otp for a stand-in; this one is the real function
from image_processing import FaceError, face_matching, image_upload

H = {"X-Requested-With": "fintrack"}
JPEG_MAGIC = b"\xff\xd8\xff"                  # photos are checked for the real JPEG signature
JPEG_BYTES = JPEG_MAGIC + b"jpegbytes"
JPEG = "data:image/jpeg;base64," + base64.b64encode(JPEG_BYTES).decode()
AGR = "data:text/plain;base64," + base64.b64encode(b"agreement").decode()
OUTBOX = []


def fake_embed(data_url):               # stand-in for YuNet + FaceNet: the "face" is whatever the photo bytes say
    import struct
    seed = base64.b64decode(data_url.split(",")[1])[len(JPEG_MAGIC):]
    if seed == b"noface":
        raise FaceError("No face detected. Try again.")
    v = [1.0 if i == (seed[0] % 4) else 0.0 for i in range(4)]
    return struct.pack("4f", *v)


def photo(tag):
    return "data:image/jpeg;base64," + base64.b64encode(JPEG_MAGIC + tag).decode()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = create_app({"DB_PATH": str(Path(self.tmp.name) / "t.db"), "INSTANCE": Path(self.tmp.name), "SECRET_KEY": "test", "FACE_MODE": "0", "MAIL_ASYNC": False})
        OUTBOX.clear()
        p = mock.patch("backend.services.auth_service.send_otp", lambda cfg, to, first, code, m: OUTBOX.append((to, code)))
        p.start(); self.addCleanup(p.stop); self.addCleanup(self.tmp.cleanup)
        self.c = self.app.test_client()

    def post(self, url, data=None, client=None):
        return (client or self.c).post("/api" + url, json=data or {}, headers=H)

    def signup(self, email="a@x.org", phone="9876543210", first="Asha", client=None):
        return self.post("/signup", dict(first=first, last="Rao", email=email, phone=phone, password="Passw0rd!"), client)

    def login(self, email="a@x.org", pw="Passw0rd!", client=None):
        return self.post("/login", dict(email=email, password=pw), client)

    def user(self, email, phone, first):
        c = self.app.test_client()
        self.assertEqual(self.signup(email, phone, first, c).status_code, 201)
        self.assertEqual(self.login(email, client=c).status_code, 200)
        return c

    def loan(self, c, **kw):
        d = dict(name="Ravi Kumar", email="r@y.com", aadhaar="123456789012", mobile="9000000001", password="Loanpass1", status="Middle class",
                 occupation="employee", age=35, income=4500000, amount=100000, agreementName="a.txt", agreementData=AGR, photo=JPEG)
        d.update(kw)
        return self.post("/lendings", d, c)


class AuthTests(Base):
    def test_signup_twice_says_account_exists(self):
        self.assertEqual(self.signup().status_code, 201)
        r = self.signup()
        self.assertEqual(r.status_code, 409); self.assertIn("already exists", r.json["message"])
        r = self.signup(email="other@x.org")      # same phone
        self.assertEqual(r.status_code, 409); self.assertIn("phone", r.json["message"])

    def test_login_messages(self):
        self.signup()
        wrong, ghost = self.login(pw="nope-nope"), self.login(email="ghost@x.org")
        self.assertEqual((wrong.status_code, ghost.status_code), (401, 401))
        self.assertEqual(wrong.json["message"], "Incorrect email or password.")
        self.assertEqual(wrong.json, ghost.json)                  # an unknown e-mail looks exactly like a wrong password
        self.assertEqual(self.login().status_code, 200)

    def test_unknown_email_gets_locked_like_a_real_one(self):
        for _ in range(5): self.login(email="ghost@x.org", pw="bad-password")
        r = self.login(email="ghost@x.org")
        self.assertEqual(r.status_code, 429)

    def test_lockout_after_five_wrong_passwords(self):
        self.signup()
        for _ in range(5): self.login(pw="bad-password")
        self.assertEqual(self.login().status_code, 429)

    def test_protected_page_and_api_need_login(self):
        self.assertEqual(self.c.get("/api/me").status_code, 401)
        self.assertEqual(self.post("/lendings/lookup").status_code, 401)
        self.assertEqual(self.c.post("/api/login", json={}).status_code, 403)       # no CSRF header

    def test_forgot_password_otp_flow(self):
        self.signup(); self.login()
        ghost, real = self.post("/forgot", {"email": "ghost@x.org"}), self.post("/forgot", {"email": "a@x.org"})
        self.assertEqual((ghost.status_code, real.status_code), (200, 200))
        self.assertEqual(ghost.json, real.json)                    # same answer whether or not the account exists
        self.assertEqual([to for to, _ in OUTBOX], ["a@x.org"])    # ...but only a real account gets an e-mail
        to, code = OUTBOX[-1]; self.assertEqual(to, "a@x.org"); self.assertRegex(code, r"^\d{6}$")
        self.assertEqual(self.post("/forgot", {"email": "a@x.org"}).status_code, 429)        # 60 s cooldown
        wrong = "000000" if code != "000000" else "111111"
        r = self.post("/verify-otp", {"email": "a@x.org", "otp": wrong}); self.assertIn("4 attempts left", r.json["message"])
        self.assertEqual(self.post("/reset-password", {"email": "a@x.org", "resetToken": "x" * 64, "password": "Newpass99"}).status_code, 400)
        tok = self.post("/verify-otp", {"email": "a@x.org", "otp": code}).json["resetToken"]
        self.assertEqual(self.post("/reset-password", {"email": "a@x.org", "resetToken": tok, "password": "short"}).status_code, 400)
        self.assertEqual(self.post("/reset-password", {"email": "a@x.org", "resetToken": tok, "password": "Newpass99"}).status_code, 200)
        self.assertEqual(self.post("/reset-password", {"email": "a@x.org", "resetToken": tok, "password": "Again1234"}).status_code, 400)   # single use
        self.assertEqual(self.login(pw="Passw0rd!").json["message"], "Incorrect email or password.")
        self.assertEqual(self.login(pw="Newpass99").status_code, 200)
        self.assertEqual(self.c.get("/api/me").status_code, 200)

    def test_otp_dies_after_five_wrong_tries(self):
        self.signup(); self.post("/forgot", {"email": "a@x.org"}); code = OUTBOX[-1][1]
        wrong = "000000" if code != "000000" else "111111"
        for _ in range(5): r = self.post("/verify-otp", {"email": "a@x.org", "otp": wrong})
        self.assertIn("Too many wrong codes", r.json["message"])
        self.assertEqual(self.post("/verify-otp", {"email": "a@x.org", "otp": code}).status_code, 400)


class LendingTests(Base):
    def test_other_lender_sees_existing_loan_with_date_time_lender_phone(self):
        a, b = self.user("a@x.org", "9876543210", "Asha"), self.user("b@x.org", "9123456780", "Bala")
        self.assertEqual(self.loan(a).status_code, 201)
        who = dict(name="  ravi   KUMAR ", aadhaar="123456789012", mobile="9000000001")
        r = self.post("/borrowers/check", who, b).json
        self.assertTrue(r["confirmed"]); L = r["loans"][0]
        self.assertEqual((L["amount"], L["lenderName"], L["lenderPhone"], L["isMine"]), ("1000.00", "Asha Rao", "9876543210", False))
        self.assertRegex(L["date"], r"^\d{2} \w{3} \d{4}$"); self.assertRegex(L["time"], r"^\d{2}:\d{2} (AM|PM) IST$")
        self.assertEqual(r["borrower"]["mobile"], "******0001"); self.assertNotIn("123456789012", str(r))
        self.assertFalse(self.post("/borrowers/check", dict(who, aadhaar="999999999999"), b).json["exists"])
        r = self.post("/borrowers/check", dict(who, name="Someone Else"), b).json
        self.assertFalse(r["confirmed"]); self.assertNotIn("loans", r)

    def test_second_lender_can_lend_but_name_must_match_and_no_duplicates(self):
        a, b = self.user("a@x.org", "9876543210", "Asha"), self.user("b@x.org", "9123456780", "Bala")
        self.assertEqual(self.loan(a).status_code, 201)
        self.assertIn("already exists", self.loan(a).json["message"])
        self.assertIn("different name", self.loan(b, name="Fake Name").json["message"])
        self.assertEqual(self.loan(b, amount=50000).status_code, 201)
        r = self.post("/borrowers/check", dict(name="Ravi Kumar", aadhaar="123456789012", mobile="9000000001"), a).json
        self.assertEqual(len(r["loans"]), 2); self.assertEqual(r["totalDue"], "1500.00")

    def test_edit_confirms_owner_and_does_old_loan_minus_paying(self):
        a, b = self.user("a@x.org", "9876543210", "Asha"), self.user("b@x.org", "9123456780", "Bala")
        self.loan(a)
        key = dict(name="Ravi Kumar", aadhaar="123456789012", mobile="9000000001")
        r = self.post("/lendings/lookup", key, a).json
        self.assertTrue(r["confirmed"]); self.assertEqual((r["name"], r["due"], r["aadhaarLast4"]), ("Ravi Kumar", 100000, "9012"))
        self.assertIsNone(self.post("/lendings/lookup", key, b).json)                              # not b's loan
        self.assertFalse(self.post("/lendings/lookup", dict(key, name="Other Person"), a).json["confirmed"])
        c = dict(key, password="Loanpass1")
        self.assertEqual(self.post("/lendings/update", dict(c, paying=25050), a).json["due"], 74950)
        self.assertEqual(self.post("/lendings/update", dict(c, paying=4950), a).json["due"], 70000)  # 2nd payment starts from the NEW old amount
        self.assertEqual(self.post("/lendings/lookup", key, a).json["due"], 70000)
        self.assertIn("more than the old loan", self.post("/lendings/update", dict(c, paying=70001), a).json["message"])
        self.assertEqual(self.post("/lendings/update", dict(c, paying=0), a).status_code, 400)
        self.assertEqual(self.post("/lendings/update", dict(key, password="Wrongpass1", paying=100), a).status_code, 404)
        self.assertEqual(self.post("/lendings/update", dict(c, paying=100), b).status_code, 404)
        self.assertEqual(self.post("/lendings/update", dict(c, paying=70000), a).json["due"], 0)

    def test_loan_password_is_locked_after_five_wrong_guesses(self):
        a = self.user("a@x.org", "9876543210", "Asha")
        self.loan(a)
        key = dict(name="Ravi Kumar", aadhaar="123456789012", mobile="9000000001")
        for _ in range(5):
            self.assertEqual(self.post("/lendings/find", dict(key, password="Wrongpass1"), a).status_code, 404)
        self.assertEqual(self.post("/lendings/find", dict(key, password="Loanpass1"), a).status_code, 429)     # even the right one is refused now
        ghost = dict(key, aadhaar="999999999999")                                                              # unknown borrower: locks the same way
        for _ in range(5):
            self.post("/lendings/find", dict(ghost, password="Wrongpass1"), a)
        self.assertEqual(self.post("/lendings/find", dict(ghost, password="Wrongpass1"), a).status_code, 429)

    def test_remove_and_lists(self):
        a = self.user("a@x.org", "9876543210", "Asha")
        self.loan(a)
        self.assertEqual(a.get("/api/lendings").json["items"][0]["name"], "Ravi Kumar")
        res = a.get("/api/results").json["items"][0]; self.assertEqual((res["ref"], res["amount"], res["status"]), ("FT-0001", "1000.00", "Pending"))
        key = dict(name="Ravi Kumar", aadhaar="123456789012", mobile="9000000001")
        self.assertEqual(self.post("/lendings/remove", dict(key, password="bad-pass-1"), a).status_code, 404)
        self.assertEqual(self.post("/lendings/remove", dict(key, password="Loanpass1"), a).status_code, 200)
        self.assertEqual(a.get("/api/lendings").json["items"], [])
        self.assertFalse(self.post("/borrowers/check", key, a).json["exists"])

    def test_validation(self):
        a = self.user("a@x.org", "9876543210", "Asha")
        self.assertEqual(self.loan(a, aadhaar="123").status_code, 400)
        self.assertEqual(self.loan(a, occupation="astronaut").status_code, 400)
        self.assertEqual(self.loan(a, amount=0).status_code, 400)
        self.assertEqual(self.loan(a, agreementData="data:text/html;base64,AAAA").status_code, 400)

    def test_risk_is_scored_and_uses_payment_history(self):
        a = self.user("a@x.org", "9876543210", "Asha")
        r = self.loan(a).json
        self.assertIn(r["risk"], ("NO", "LOW", "MEDIUM", "MEDIUM_HIGH", "HIGH")); self.assertIsNone(r["riskVotes"]["frequency"])
        key = dict(name="Ravi Kumar", aadhaar="123456789012", mobile="9000000001", password="Loanpass1")
        self.assertIn("risk", self.post("/lendings/update", dict(key, paying=25000), a).json)
        with self.app.app_context():                      # make the two payments look 1 month apart, then re-score
            from backend.database import connect
            d = connect(self.app.config["DB_PATH"]); d.execute("UPDATE payments SET paid_at = '2026-01-01T00:00:00+00:00'"); d.commit(); d.close()
        self.post("/lendings/update", dict(key, paying=25000), a)
        row = a.get("/api/results").json["items"][0]; self.assertEqual(row["status"], "Part paid"); self.assertIn("risk:", row["type"])


class PerformanceTests(Base):
    def make_loans(self, c, n):
        for i in range(n):
            self.assertEqual(self.loan(c, name=f"Person {i}", aadhaar=f"1000000000{i:02d}", mobile=f"90000000{i:02d}").status_code, 201)

    def test_list_is_light_and_paginated(self):
        a = self.user("a@x.org", "9876543210", "Asha")
        self.make_loans(a, 5)
        r = a.get("/api/lendings?page=1&per_page=2").json
        self.assertEqual((len(r["items"]), r["page"], r["perPage"], r["total"], r["hasMore"]), (2, 1, 2, 5, True))
        item = r["items"][0]
        self.assertEqual(set(item), {"id", "name", "fileName", "date", "photoUrl", "fileUrl"})   # no photo / agreement data in the list
        self.assertNotIn("base64", str(r))
        self.assertEqual(len(a.get("/api/lendings?page=3&per_page=2").json["items"]), 1)
        self.assertFalse(a.get("/api/lendings?page=3&per_page=2").json["hasMore"])
        self.assertEqual(a.get("/api/lendings?page=9&per_page=2").json["items"], [])
        refs = [x["ref"] for p in (1, 2, 3) for x in a.get(f"/api/results?page={p}&per_page=2").json["items"]]
        self.assertEqual(refs, [f"FT-000{i}" for i in range(1, 6)])                          # numbering continues across pages
        for q in ("page=0", "per_page=0", "per_page=500", "page=x"):
            self.assertEqual(a.get("/api/lendings?" + q).status_code, 400, q)
        self.assertEqual(a.get("/api/me").json["stats"], {"active": 5, "approved": 0, "pending": 5})

    def test_photo_and_agreement_load_on_demand_and_only_for_the_owner(self):
        a, b = self.user("a@x.org", "9876543210", "Asha"), self.user("b@x.org", "9123456780", "Bala")
        self.loan(a)
        item = a.get("/api/lendings").json["items"][0]
        ph, ag = a.get(item["photoUrl"]), a.get(item["fileUrl"])
        self.assertEqual((ph.status_code, ph.mimetype, ph.data), (200, "image/jpeg", JPEG_BYTES))
        self.assertIn("private", ph.headers["Cache-Control"])
        self.assertEqual((ag.status_code, ag.data), (200, b"agreement"))
        self.assertIn("attachment", ag.headers["Content-Disposition"]); self.assertIn("a.txt", ag.headers["Content-Disposition"])
        self.assertEqual(ag.headers["Cache-Control"], "no-store")
        self.assertEqual(b.get(item["photoUrl"]).status_code, 404)                         # someone else's loan
        self.assertEqual(b.get(item["fileUrl"]).status_code, 404)
        self.assertEqual(a.get("/api/lendings/99999/photo").status_code, 404)
        self.assertEqual(self.app.test_client().get(item["photoUrl"]).status_code, 401)    # not logged in

    def test_indexes_exist(self):
        from backend.database import connect
        d = connect(self.app.config["DB_PATH"])
        names = {r[0] for r in d.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}
        d.close()
        self.assertTrue({"idx_loans_lender", "idx_payments_loan", "idx_sessions_exp", "idx_rate_hits"} <= names)


class SecurityTests(Base):
    def contact(self, c=None, **headers):
        d = dict(first="A", last="B", email="a@x.org", phone="9876543210", message="hello there, friend")
        return (c or self.c).post("/api/contact", json=d, headers={**H, **headers})

    def test_contact_is_rate_limited(self):
        self.assertEqual([self.contact().status_code for _ in range(5)], [201] * 5)
        self.assertEqual(self.contact().status_code, 429)

    def test_rate_limits_are_shared_between_workers(self):
        other = create_app({"DB_PATH": self.app.config["DB_PATH"], "INSTANCE": Path(self.tmp.name), "SECRET_KEY": "test", "FACE_MODE": "0"}).test_client()
        for _ in range(3): self.contact()
        for _ in range(2): self.assertEqual(self.contact(other).status_code, 201)
        self.assertEqual(self.contact(other).status_code, 429)                 # the 6th hit counts across both "workers"

    def test_lockout_is_shared_between_workers(self):
        self.signup()
        other = create_app({"DB_PATH": self.app.config["DB_PATH"], "INSTANCE": Path(self.tmp.name), "SECRET_KEY": "test", "FACE_MODE": "0"}).test_client()
        for _ in range(5): self.login(pw="bad-password")
        self.assertEqual(self.login(client=other).status_code, 429)

    def test_proxyfix_uses_forwarded_address_only_when_trusted(self):
        def app_with(n):
            return create_app({"DB_PATH": str(Path(self.tmp.name) / f"p{n}.db"), "INSTANCE": Path(self.tmp.name), "SECRET_KEY": "test",
                               "FACE_MODE": "0", "TRUSTED_PROXIES": n}).test_client()
        trusted, direct = app_with(1), app_with(0)
        for c, expect in ((trusted, 201), (direct, 429)):        # 5 hits from "client 1.1.1.1", then the same sender with another header
            for _ in range(5): self.contact(c, **{"X-Forwarded-For": "1.1.1.1"})
            self.assertEqual(self.contact(c, **{"X-Forwarded-For": "2.2.2.2"}).status_code, expect)

    def test_signup_is_rate_limited(self):
        codes = [self.signup(email=f"u{i}@x.org", phone=f"98765432{i:02d}").status_code for i in range(11)]
        self.assertEqual(codes, [201] * 10 + [429])


class HealthTests(Base):
    def test_health(self):
        r = self.c.get("/health"); self.assertEqual((r.status_code, r.json), (200, {"status": "ok"}))
        r = self.c.get("/health/ready"); self.assertEqual((r.status_code, r.json), (200, {"status": "ok"}))
        self.assertEqual(self.c.get("/health/other").status_code, 404)


class ErrorAndSiteTests(Base):
    def test_errors_are_json_and_never_leak_details(self):
        r = self.c.get("/api/nothing"); self.assertEqual((r.status_code, r.json), (404, {"message": "Not found."}))
        self.assertEqual(self.c.put("/api/login", json={}, headers=H).status_code, 405)
        with mock.patch("backend.routes.auth_routes.auth_service.save_contact", side_effect=RuntimeError("secret detail")):
            r = self.c.post("/api/contact", json=dict(first="A", last="B", email="a@x.org", phone="9876543210", message="hello there, friend"), headers=H)
        self.assertEqual((r.status_code, r.json["message"]), (500, "Something went wrong. Please try again."))
        self.assertNotIn("secret", r.get_data(as_text=True))
        self.assertEqual(self.c.post("/api/login", data="x" * (5 * 1024 * 1024), content_type="application/json", headers=H).status_code, 413)

    def test_static_site_and_protected_pages(self):
        root = Path(self.tmp.name) / "dist"; (root / "css").mkdir(parents=True)
        for name in ("index.html", "login.html", "services.html", "css/app.abcd1234.css"): (root / name).write_text("x")
        app = create_app({"DB_PATH": str(Path(self.tmp.name) / "s.db"), "INSTANCE": Path(self.tmp.name), "SECRET_KEY": "test", "FACE_MODE": "0", "STATIC_DIR": root})
        c = app.test_client()
        for sneaky in ("/pages/../services.html", "/pages/%2e%2e/services.html", "/./services.html", "/Services.html", "/SERVICES.HTML"):
            r = c.get(sneaky)
            self.assertEqual((r.status_code, r.headers.get("Location")), (302, "/login.html"), sneaky)       # no way round the login check
        r = c.get("/services.html"); self.assertEqual((r.status_code, r.headers["Location"]), (302, "/login.html"))
        self.assertEqual(c.get("/").status_code, 200)
        self.assertEqual(c.get("/css/app.abcd1234.css").headers["Cache-Control"], "public, max-age=31536000, immutable")
        self.assertEqual(c.get("/login.html").headers["Cache-Control"], "no-cache")
        self.assertEqual(c.get("/missing.html").status_code, 404)
        h = c.get("/login.html").headers
        self.assertIn("default-src 'self'", h["Content-Security-Policy"]); self.assertEqual(h["X-Frame-Options"], "DENY")
        c.post("/api/signup", json=dict(first="A", last="B", email="a@x.org", phone="9876543210", password="Passw0rd!"), headers=H)
        c.post("/api/login", json=dict(email="a@x.org", password="Passw0rd!"), headers=H)
        self.assertEqual(c.get("/services.html").status_code, 200)

    def test_mail_service(self):
        mail_service = auth_service
        cfg = dict(SMTP_HOST="smtp.test", SMTP_PORT=587, SMTP_USER="u", SMTP_PASSWORD="p", SMTP_FROM="F <f@x.org>")
        with mock.patch("backend.services.auth_service.smtplib.SMTP") as smtp:
            REAL_SEND_OTP(cfg, "a@x.org", "Asha", "123456", 10)
            s = smtp.return_value.__enter__.return_value
            s.starttls.assert_called_once(); s.login.assert_called_with("u", "p")
            self.assertIn("123456", s.send_message.call_args[0][0].get_content())
        with mock.patch("builtins.print") as pr:                         # no SMTP_HOST -> printed (development only)
            mail_service.send_mail(dict(cfg, SMTP_HOST=""), "a@x.org", "Hi", "body")
            self.assertTrue(pr.called)

    def test_failed_email_removes_the_code(self):
        self.signup()
        with mock.patch("backend.services.auth_service.send_otp", side_effect=OSError("smtp down")):
            self.assertEqual(self.post("/forgot", {"email": "a@x.org"}).status_code, 200)     # the answer does not change
        self.assertEqual(self.post("/verify-otp", {"email": "a@x.org", "otp": "123456"}).status_code, 400)   # ...but no live code exists


class FaceTests(Base):
    def setUp(self):
        super().setUp()
        for p in (mock.patch.object(image_upload, "available", lambda mode="auto": True), mock.patch.object(image_upload, "embed_data_url", fake_embed),
                  mock.patch.object(face_matching, "similarity", lambda a, b: 1.0 if a == b else 0.0),
                  mock.patch.object(face_matching, "THRESHOLD", 0.7)):
            p.start(); self.addCleanup(p.stop)

    def test_face_rules(self):
        a, b = self.user("a@x.org", "9876543210", "Asha"), self.user("b@x.org", "9123456780", "Bala")
        self.assertEqual(self.loan(a, photo=photo(b"\x00")).status_code, 201)
        self.assertIn("No face", self.loan(b, photo=photo(b"noface"), aadhaar="111122223333", mobile="9111111111", name="New Guy").json["message"])
        # same face under other details -> blocked
        r = self.loan(b, photo=photo(b"\x00"), aadhaar="111122223333", mobile="9111111111", name="New Guy")
        self.assertEqual(r.status_code, 409); self.assertIn("already registered under different", r.json["message"])
        # same details, different face -> blocked; same details, same face -> allowed
        self.assertIn("does not match", self.loan(b, photo=photo(b"\x01")).json["message"])
        self.assertEqual(self.loan(b, photo=photo(b"\x00")).status_code, 201)
        # face check endpoint returns the loans and whether it equals the typed details
        r = self.post("/borrowers/face-check", dict(photo=photo(b"\x00"), aadhaar="123456789012", mobile="9000000001"), b).json
        self.assertTrue(r["matched"] and r["sameAsEntered"]); self.assertEqual(len(r["loans"]), 2)
        r = self.post("/borrowers/face-check", dict(photo=photo(b"\x00"), aadhaar="111122223333", mobile="9111111111"), b).json
        self.assertFalse(r["sameAsEntered"])
        self.assertFalse(self.post("/borrowers/face-check", dict(photo=photo(b"\x03")), b).json["matched"])


if __name__ == "__main__":
    unittest.main()
