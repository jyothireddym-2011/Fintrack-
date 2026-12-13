"""Is this borrower already known? Called while the lender types on the enter-lending page (no navigation here).

  POST /api/borrowers/check       {name, aadhaar, mobile}  -> {exists, confirmed, borrower, loans, totalDue}
  POST /api/borrowers/face-check  {photo, aadhaar, mobile} -> {matched, ...}
"""
from flask import Blueprint, current_app, g, jsonify, request

from ..middleware.authentication import login_required
from ..middleware.authorization import rate_limit
from ..services import loan_service
from ..utils import validators as V

bp = Blueprint("borrowers", __name__)


@bp.post("/borrowers/check")
@login_required
def check():
    c = V.credentials(V.body(request))
    rate_limit("check:" + g.user.id, 40, 60)           # stops guessing Aadhaar numbers
    return jsonify(loan_service.check_borrower(current_app.config, g.user, c))


@bp.post("/borrowers/face-check")
@login_required
def face_check():
    d = V.face_check(V.body(request))
    rate_limit("face:" + g.user.id, 20, 60)
    return jsonify(loan_service.face_check(current_app.config, g.user, d))
