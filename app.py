"""Fintrack backend entry point (Flask + SQLite).

  routes -> utils.validators -> services -> models -> database      (middleware wraps the routes)
  routes/       HTTP only: auth_routes, borrower_routes, loan_routes, prediction_routes
  middleware/   authentication (who), authorization (what: CSRF, rate limits, loan owner)
  services/     business rules: auth_service, loan_service, prediction_service
  models/       user_model, borrower_model, loan_model (data classes + all SQL)
  utils/        validators (input rules, ApiError), security (hashing, headers)
  config.py     settings + the page-navigation map      database.py   schema + connections

Run:  python -m backend.app          (from the project folder)
"""
import os

from flask import Flask, current_app, jsonify, redirect, request, send_from_directory
from werkzeug.middleware.proxy_fix import ProxyFix

from image_processing import image_upload

from . import config, database
from .middleware import authentication, authorization
from .routes import register_routes
from .utils import security
from .utils.validators import ApiError


def register_error_handlers(app):
    @app.errorhandler(ApiError)
    def api_error(e):
        return jsonify({"message": e.message}), e.status

    @app.errorhandler(413)
    def too_big(_):
        return jsonify({"message": "That upload is too large."}), 413

    @app.errorhandler(404)
    def not_found(_):
        if request.path.startswith("/api/"):
            return jsonify({"message": "Not found."}), 404
        return "Page not found.", 404

    @app.errorhandler(Exception)
    def crash(e):
        if isinstance(getattr(e, "code", None), int) and e.code < 500:      # normal HTTP errors (405, ...)
            return jsonify({"message": getattr(e, "description", "Request failed.")}), e.code
        app.logger.exception("Unhandled error")
        return jsonify({"message": "Something went wrong. Please try again."}), 500


def register_health(app):
    """For load balancers / Docker / uptime monitors. No login, no secrets in the answer."""
    @app.get("/health")
    def live():
        return jsonify({"status": "ok"})                 # the process is up and answering

    @app.get("/health/ready")
    def ready():
        try:
            database.get_db().execute("SELECT 1").fetchone()
        except Exception:
            return jsonify({"status": "unavailable"}), 503
        return jsonify({"status": "ok"})                 # the database can be read


def register_site(app):
    """Serves the website. Logged-in-only pages redirect to the login page (authentication.page_guard)."""
    @app.get("/", defaults={"path": "index.html"})
    @app.get("/<path:path>")
    def site(path):
        if path.startswith(("api/", "health")):
            raise ApiError(404, "Not found.")
        path = authentication.clean_path(path)
        if path.startswith(("api/", "health")):
            raise ApiError(404, "Not found.")
        guard = authentication.page_guard(path)
        if guard:
            return guard
        resp = send_from_directory(current_app.config["STATIC_DIR"], path)
        hashed = path.startswith(("css/", "js/")) and path.count(".") >= 2 and len(path.rsplit(".", 2)[-2]) == 8
        resp.headers["Cache-Control"] = ("no-store" if authentication.is_protected_page(path)
                                         else "public, max-age=31536000, immutable" if hashed else "no-cache")
        return resp


def create_app(overrides=None):
    cfg = config.load(overrides)
    app = Flask(__name__, static_folder=None)
    app.config.update(cfg)
    cfg["INSTANCE"].mkdir(parents=True, exist_ok=True)
    database.init_db(cfg["DB_PATH"])
    app.teardown_appcontext(database.close_db)
    if cfg["TRUSTED_PROXIES"]:                           # behind nginx / a load balancer: trust its forwarded address, scheme and host
        n = cfg["TRUSTED_PROXIES"]
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=n, x_proto=n, x_host=n)

    authorization.register_csrf(app)
    security.register_security_headers(app)
    register_error_handlers(app)
    register_routes(app)
    register_health(app)
    register_site(app)

    app.logger.info("Face matching: %s", "ON" if image_upload.available(cfg["FACE_MODE"]) else "OFF (libraries or image_processing/yunet/face_detection.onnx missing)")
    return app


if __name__ == "__main__":
    # Development server only. For production use gunicorn / waitress (see README and backend/wsgi.py).
    create_app().run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "4173")))
