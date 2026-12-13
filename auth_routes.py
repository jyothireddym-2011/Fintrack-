"""Signup, login, logout, forgot password, profile and the contact form.

HTTP only: read the request, validate, call a service, answer JSON. Where the person goes next is in the answer's
"redirect" field (see config.PAGES); the frontend does `location.href = res.redirect`.

  POST /api/signup          -> 201 {redirect: /login.html}
  POST /api/login           -> 200 {redirect: /services.html} + session cookie
  POST /api/logout          -> 200 {redirect: /login.html}
  POST /api/forgot          -> e-mails a code           (step 1, same page)
  POST /api/verify-otp      -> {resetToken}             (step 2, same page)
  POST /api/reset-password  -> {redirect: /login.html?reset=1}
  GET  /api/me              -> the logged-in user + loan counts
  POST /api/contact         -> 201 (stays on the contact page)
"""
from flask import Blueprint, current_app, g, jsonify, request

from .. import config
from ..middleware.authentication import COOKIE, cookie_kwargs, login_required
from ..middleware.authorization import rate_limit
from ..services import auth_service
from ..utils import validators as V

bp = Blueprint("auth", __name__)


@bp.post("/signup")
def signup():
    rate_limit("signup-ip:" + str(request.remote_addr), 10, 3600)
    auth_service.signup(V.signup(V.body(request)))
    return jsonify({"redirect": config.PAGES["login"]}), 201


@bp.post("/login")
def login():
    email, password = V.login(V.body(request))
    rate_limit("login-ip:" + str(request.remote_addr), 30, 300)
    seconds = current_app.config["SESSION_SECONDS"]
    sid = auth_service.login(email, password, request.remote_addr, seconds)
    resp = jsonify({"ok": True, "redirect": config.PAGES["services"]})
    resp.set_cookie(COOKIE, sid, **cookie_kwargs(seconds))
    return resp


@bp.post("/logout")
def logout():
    auth_service.logout(request.cookies.get(COOKIE))
    resp = jsonify({"redirect": config.PAGES["login"]})
    resp.set_cookie(COOKIE, "", **cookie_kwargs(0))
    return resp


@bp.post("/forgot")
def forgot():
    email = V.forgot(V.body(request))
    rate_limit("forgot-ip:" + str(request.remote_addr), 20, 3600)
    # limits are per e-mail address whether or not it has an account, so hitting one does not reveal anything
    rate_limit("forgot-email-m:" + email, 1, 60, "Please wait a minute before asking for another code.")
    rate_limit("forgot-email-h:" + email, 5, 3600, "Too many codes requested. Try again in an hour.")
    auth_service.request_code(current_app.config, email)
    return jsonify({"message": "If an account exists for this e-mail, we sent a 6-digit code to it."})


@bp.post("/verify-otp")
def verify_otp():
    email, code = V.verify_otp(V.body(request))
    return jsonify({"resetToken": auth_service.verify_code(email, code)})


@bp.post("/reset-password")
def reset_password():
    email, token, new = V.reset_password(V.body(request))
    auth_service.reset_password(email, token, new)
    return jsonify({"message": "Password changed. You can log in now.", "redirect": config.PAGES["login_after_reset"]})


@bp.get("/me")
@login_required
def me():
    return jsonify(auth_service.profile(g.user))


@bp.post("/contact")
def contact():
    rate_limit("contact-ip:" + str(request.remote_addr), 5, 3600)
    auth_service.save_contact(V.contact(V.body(request)))
    return jsonify({}), 201
