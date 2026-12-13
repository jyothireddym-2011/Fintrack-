"""Settings and the page-navigation map.

Everything can be overridden with environment variables (see .env.example). `load()` returns one plain dict that
create_app() copies into app.config.
"""
import os
import secrets
from pathlib import Path

from image_processing.image_upload import DEFAULT_STORAGE_DIR

BASE = Path(__file__).resolve().parent            # .../backend
ROOT = BASE.parent                                # project folder (has frontend/, ml/, image_processing/)

# Where the browser goes after a form is accepted. Routes put one of these in their JSON answer as "redirect";
# the frontend scripts simply follow it (location.href = res.redirect).
PAGES = {
    "home": "/index.html",
    "login": "/login.html",
    "login_after_reset": "/login.html?reset=1",
    "signup": "/signup.html",
    "forgot": "/forgot.html",
    "services": "/services.html",
    "results": "/pages/results.html",
    "added": "/pages/thankyou.html?a=added",
    "updated": "/pages/thankyou.html?a=updated",
    "removed": "/pages/thankyou.html?a=removed",
}

# Pages that need a logged-in user (the site route redirects everyone else to PAGES["login"]).
PROTECTED_PAGES = {"/services.html", "/dashboard.html", "/profile.html", "/pages/results.html", "/pages/feedback.html",
                   "/pages/enter-lending.html", "/pages/edit-lending.html", "/pages/remove-lending.html", "/pages/thankyou.html"}


def _secret(instance: Path) -> str:
    """HMAC secret for Aadhaar lookup keys. It must stay the same between restarts, so it is stored once."""
    if os.environ.get("SECRET_KEY"):
        return os.environ["SECRET_KEY"]
    instance.mkdir(parents=True, exist_ok=True)
    f = instance / "secret.key"
    if not f.exists():
        f.write_text(secrets.token_hex(32))
        try:
            f.chmod(0o600)
        except OSError:
            pass
    return f.read_text().strip()


def _static_dir() -> Path:
    """The built site (npm run build -> frontend/dist) if it exists, otherwise the plain frontend/ sources."""
    if os.environ.get("STATIC_DIR"):
        return Path(os.environ["STATIC_DIR"])
    dist = ROOT / "frontend" / "dist"
    return dist if dist.is_dir() else ROOT / "frontend"


def load(overrides=None):
    instance = Path(os.environ.get("INSTANCE_DIR", BASE / "database"))
    cfg = {
        "INSTANCE": instance,
        "DB_PATH": os.environ.get("DB_PATH", str(instance / "fintrack.db")),      # backend/database/fintrack.db
        "STATIC_DIR": _static_dir(),
        "COOKIE_SECURE": os.environ.get("COOKIE_SECURE") == "1" or os.environ.get("APP_ENV") == "production",
        "SESSION_SECONDS": 2 * 60 * 60,
        "MAX_CONTENT_LENGTH": 4 * 1024 * 1024,
        # e-mail (OTP). If SMTP_HOST is empty the code is printed in the server console (development only).
        "SMTP_HOST": os.environ.get("SMTP_HOST", ""),
        "SMTP_PORT": int(os.environ.get("SMTP_PORT", "587")),
        "SMTP_USER": os.environ.get("SMTP_USER", ""),
        "SMTP_PASSWORD": os.environ.get("SMTP_PASSWORD", ""),
        "SMTP_FROM": os.environ.get("SMTP_FROM", "Fintrack <no-reply@fintrack.local>"),
        "OTP_MINUTES": 10,
        "RATE_LIMIT_SCALE": float(os.environ.get("RATE_LIMIT_SCALE", "1")),
        "MAIL_ASYNC": True,                      # send the OTP e-mail after answering (tests turn this off)
        # number of reverse proxies in front of the app (nginx, a load balancer...). 0 = none. With 1 the real client
        # address comes from X-Forwarded-For; never set this if clients can reach the app directly.
        "TRUSTED_PROXIES": int(os.environ.get("TRUSTED_PROXIES", "0")),
        # face matching: "auto" = on when OpenCV/torch/model file exist, "1" = required, "0" = off
        "FACE_MODE": os.environ.get("FACE_MODE", "auto"),
        "FACE_ENFORCE": os.environ.get("FACE_ENFORCE", "1") == "1",
        # where borrower photos are saved (image_processing/storage by default; Docker: /data/images)
        "IMAGE_STORAGE_DIR": Path(os.environ.get("IMAGE_STORAGE_DIR", DEFAULT_STORAGE_DIR)),
    }
    if overrides:
        cfg.update(overrides)
    if "SECRET_KEY" not in cfg:                       # tests pass their own key and must not leave a secret.key file behind
        cfg["SECRET_KEY"] = _secret(Path(cfg["INSTANCE"]))
    return cfg
