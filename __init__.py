from . import auth_routes, borrower_routes, loan_routes, prediction_routes


def register_routes(app):
    """Every API blueprint lives under /api."""
    for bp in (auth_routes.bp, borrower_routes.bp, loan_routes.bp, prediction_routes.bp):
        app.register_blueprint(bp, url_prefix="/api")
