"""Where each form sends the person next, the prediction routes and the loan-owner check.

Run:  python -m unittest backend.tests.test_navigation -v
"""
import unittest

from backend import config
from backend.tests.test_api import Base, H


class Navigation(Base):
    """Every route that accepts form input answers with the page to open next."""

    def test_signup_goes_to_login(self):
        r = self.signup()
        self.assertEqual((r.status_code, r.json["redirect"]), (201, "/login.html"))

    def test_login_goes_to_services_and_sets_an_http_only_cookie(self):
        self.signup()
        r = self.login()
        self.assertEqual((r.status_code, r.json["redirect"]), (200, "/services.html"))
        cookie = r.headers["Set-Cookie"]
        self.assertTrue("HttpOnly" in cookie and "SameSite=Strict" in cookie)

    def test_failed_input_has_no_redirect(self):
        self.signup()
        self.assertNotIn("redirect", self.login(pw="wrong-password").json)
        self.assertNotIn("redirect", self.post("/signup", {"first": "", "last": "x"}).json)

    def test_logout_goes_to_login(self):
        c = self.user("a@x.org", "9876543210", "Asha")
        self.assertEqual(self.post("/logout", client=c).json["redirect"], "/login.html")
        self.assertEqual(c.get("/api/me").status_code, 401)

    def test_forgot_password_ends_on_login_with_the_reset_notice(self):
        self.signup()
        self.assertNotIn("redirect", self.post("/forgot", {"email": "a@x.org"}).json)            # steps 1 and 2 stay on the page
        from backend.tests.test_api import OUTBOX
        code = OUTBOX[-1][1]
        token = self.post("/verify-otp", {"email": "a@x.org", "otp": code}).json["resetToken"]
        r = self.post("/reset-password", {"email": "a@x.org", "resetToken": token, "password": "NewPassw0rd!"})
        self.assertEqual(r.json["redirect"], "/login.html?reset=1")

    def test_enter_edit_remove_lending_go_to_the_thank_you_page(self):
        a = self.user("a@x.org", "9876543210", "Asha")
        r = self.loan(a)
        self.assertEqual((r.status_code, r.json["redirect"]), (201, "/pages/thankyou.html?a=added"))
        key = dict(name="Ravi Kumar", aadhaar="123456789012", mobile="9000000001", password="Loanpass1")
        self.assertEqual(self.post("/lendings/update", dict(key, paying=100), a).json["redirect"], "/pages/thankyou.html?a=updated")
        self.assertEqual(self.post("/lendings/remove", key, a).json["redirect"], "/pages/thankyou.html?a=removed")

    def test_every_redirect_target_is_a_real_page(self):
        import re
        from pathlib import Path
        root = Path(config.ROOT) / "frontend"
        for name, target in config.PAGES.items():
            self.assertTrue((root / target.lstrip("/").split("?")[0]).is_file(), f"{name} -> {target} does not exist in frontend/")
        for page in config.PROTECTED_PAGES:
            self.assertTrue((root / page.lstrip("/")).is_file(), page)

    def test_protected_pages_send_visitors_to_the_login_page(self):
        for page in ("/services.html", "/pages/thankyou.html", "/pages/enter-lending.html"):
            r = self.c.get(page)
            self.assertEqual((r.status_code, r.headers["Location"]), (302, "/login.html"), page)


class Prediction(Base):
    CASE = dict(age=35, occupation="employee", status="High class", income=20_000_000, amount=2_000_000)

    def test_predict_needs_a_login(self):
        self.assertEqual(self.post("/predict", self.CASE).status_code, 401)

    def test_predict_scores_the_input_and_goes_to_results(self):
        a = self.user("a@x.org", "9876543210", "Asha")
        r = self.post("/predict", self.CASE, a)
        self.assertEqual(r.status_code, 200)
        self.assertIn(r.json["risk"], ("NO", "LOW", "MEDIUM", "MEDIUM_HIGH", "HIGH"))
        self.assertEqual(r.json["redirect"], "/pages/results.html")
        self.assertEqual(set(r.json["riskVotes"]) & {"age", "status", "income", "frequency", "decidedBy"}, {"age", "status", "income", "frequency", "decidedBy"})

    def test_predict_rejects_bad_input(self):
        a = self.user("a@x.org", "9876543210", "Asha")
        for bad in (dict(self.CASE, age=12), dict(self.CASE, occupation="king"), dict(self.CASE, status="x"),
                    dict(self.CASE, income=-1), dict(self.CASE, amount=0), dict(self.CASE, amount="5")):
            r = self.post("/predict", bad, a)
            self.assertEqual(r.status_code, 400, bad)
            self.assertNotIn("redirect", r.json)

    def test_predict_is_rate_limited(self):
        a = self.user("a@x.org", "9876543210", "Asha")
        codes = [self.post("/predict", self.CASE, a).status_code for _ in range(61)]
        self.assertEqual((codes[:60], codes[60]), ([200] * 60, 429))

    def test_saved_prediction_is_only_for_the_loan_owner(self):
        a, b = self.user("a@x.org", "9876543210", "Asha"), self.user("b@x.org", "9123456780", "Bala")
        self.assertEqual(self.loan(a).status_code, 201)
        loan_id = a.get("/api/lendings").json["items"][0]["id"]
        mine = a.get(f"/api/predictions/{loan_id}")
        self.assertEqual(mine.status_code, 200)
        self.assertIn(mine.json["risk"], ("NO", "LOW", "MEDIUM", "MEDIUM_HIGH", "HIGH"))
        self.assertEqual(b.get(f"/api/predictions/{loan_id}").status_code, 404)              # someone else's loan
        self.assertEqual(a.get("/api/predictions/99999").status_code, 404)                   # no such loan
        self.assertEqual(self.c.get(f"/api/predictions/{loan_id}").status_code, 401)         # not logged in


class Authorization(Base):
    def test_photo_and_agreement_answer_404_for_other_lenders_and_unknown_loans(self):
        a, b = self.user("a@x.org", "9876543210", "Asha"), self.user("b@x.org", "9123456780", "Bala")
        self.loan(a)
        loan_id = a.get("/api/lendings").json["items"][0]["id"]
        for kind in ("photo", "agreement"):
            self.assertEqual(a.get(f"/api/lendings/{loan_id}/{kind}").status_code, 200, kind)
            self.assertEqual(b.get(f"/api/lendings/{loan_id}/{kind}").status_code, 404, kind)
            self.assertEqual(a.get(f"/api/lendings/9999/{kind}").status_code, 404, kind)

    def test_csrf_header_is_required_for_every_write(self):
        self.assertEqual(self.c.post("/api/signup", json={}).status_code, 403)
        self.assertEqual(self.c.post("/api/predict", json={}).status_code, 403)
        self.assertEqual(self.c.post("/api/signup", json={}, headers={**H, "Origin": "https://evil.example"}).status_code, 403)


if __name__ == "__main__":
    unittest.main()
