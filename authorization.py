"""Authorization: WHAT the caller may do. CSRF guard, rate limits and the "this loan is yours" check."""
from functools import wraps
from urllib.parse import urlparse

from flask import current_app, g, request

from .. import database
from ..models import loan_model
from ..utils.validators import ApiError


def register_csrf(app):
    @app.before_request
    def csrf():
        # the cookie is SameSite=Strict; this adds a custom header + same-origin check for every API write
        if request.path.startswith("/api/") and request.method not in ("GET", "HEAD", "OPTIONS"):
            origin = request.headers.get("Origin")
            if request.headers.get("X-Requested-With") != "fintrack" or (origin and urlparse(origin).netloc != request.host):
                raise ApiError(403, "Request blocked.")


def rate_limit(key, limit, window, message="Too many requests. Please slow down."):
    """Counted in the database, so it is correct with several worker processes. RATE_LIMIT_SCALE (default 1) multiplies
    every limit; only automated browser tests, which sign up dozens of users from one address, raise it."""
    if not database.hit(key, int(limit * current_app.config["RATE_LIMIT_SCALE"]), window):
        raise ApiError(429, message)


def loan_owner_required(fn):
    """For routes with <int:loan_id>: only the lender who made the loan may use them. Use after @login_required.
    Someone else's loan answers 404, the same as a loan that does not exist, so ids cannot be probed."""
    @wraps(fn)
    def wrapper(loan_id, *a, **kw):
        if loan_model.owner_of(loan_id) != g.user.id:
            raise ApiError(404, "Not found.")
        return fn(loan_id, *a, **kw)
    return wrapper
