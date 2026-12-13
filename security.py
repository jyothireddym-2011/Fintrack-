"""Hashing, secrets and security headers."""
import hashlib
import hmac
import secrets

from flask import request

# ---------- passwords and keyed hashes ---------------------------------------------------------------------------
def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def hash_pw(pw, salt=None):
    """-> (salt, scrypt hash). Pass the stored salt to re-compute a hash for comparison."""
    salt = salt or secrets.token_hex(16)
    return salt, hashlib.scrypt(pw.encode(), salt=salt.encode(), n=2**14, r=8, p=1, dklen=64).hex()


_DUMMY = hash_pw("dummy-password-for-timing")


def check_pw(pw, salt, expected):
    """Constant-work check: a missing record still costs one scrypt, so timing does not reveal it."""
    ok = hmac.compare_digest(hash_pw(pw, salt or _DUMMY[0])[1], expected or _DUMMY[1])
    return ok and expected is not None


def same(a, b):
    """Constant-time string comparison."""
    return hmac.compare_digest(a, b)


def borrower_key(secret, aadhaar, mobile):
    """Same person -> same key for every lender. Keyed, so a leaked database cannot be reversed by trying all Aadhaar numbers."""
    return hmac.new(secret.encode(), f"{aadhaar}|{mobile}".encode(), hashlib.sha256).hexdigest()


def new_token():
    """A random 256-bit token: session ids (new on every login, so no session fixation) and password-reset tokens.
    Only the hash of it is ever stored."""
    return secrets.token_hex(32)


def new_otp_code():
    return f"{secrets.randbelow(10**6):06d}"


# ---------- response headers -------------------------------------------------------------------------------------
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; font-src 'self'; connect-src 'self'; "
       "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'")


def register_security_headers(app):
    @app.after_request
    def headers(resp):
        resp.headers.update({"Content-Security-Policy": CSP, "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY",
                             "Referrer-Policy": "strict-origin-when-cross-origin", "Permissions-Policy": "camera=(self), microphone=(), geolocation=()",
                             "Cross-Origin-Opener-Policy": "same-origin"})
        if app.config["COOKIE_SECURE"]:
            resp.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        if request.path.startswith("/api/"):
            resp.headers.setdefault("Cache-Control", "no-store")     # a route may set its own (photos)
        return resp
