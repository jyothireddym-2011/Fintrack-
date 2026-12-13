"""Authentication: WHO is making the request. Session cookie helpers, @login_required (sets g.user) and the page guard."""
import posixpath
from functools import wraps

from flask import current_app, g, redirect, request

from .. import config
from ..services import auth_service
from ..utils.validators import ApiError

COOKIE = "sid"
PROTECTED_LOWER = {p.lower() for p in config.PROTECTED_PAGES}      # case-insensitive file systems would serve /Services.html


def cookie_kwargs(max_age):
    return dict(max_age=max_age, httponly=True, samesite="Strict", path="/", secure=current_app.config["COOKIE_SECURE"])


def session_user():
    return auth_service.user_for_session(request.cookies.get(COOKIE))


def login_required(fn):
    """API routes: no valid session -> 401 JSON (the frontend then sends the person to the login page)."""
    @wraps(fn)
    def wrapper(*a, **kw):
        user = session_user()
        if not user:
            raise ApiError(401, "Your session has expired. Please log in again.")
        g.user = user
        return fn(*a, **kw)
    return wrapper


def clean_path(path):
    """'a/../b' and './' are resolved BEFORE the login check, so they cannot sneak past it."""
    return posixpath.normpath("/" + path).lstrip("/") or "index.html"


def is_protected_page(path):
    return ("/" + path).lower() in PROTECTED_LOWER


def page_guard(path):
    """Website pages: a logged-in-only page without a session -> redirect to the login page. Otherwise None."""
    if is_protected_page(path) and not session_user():
        resp = redirect(config.PAGES["login"])
        resp.headers["Cache-Control"] = "no-store"
        return resp
    return None
