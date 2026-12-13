"""Loan risk prediction. Needs a login.

  POST /api/predict               {age, occupation, status, income, amount}  (income + amount in paise)
                                  -> {risk, riskVotes, redirect: /pages/results.html}   (what-if score, nothing is saved)
  GET  /api/predictions/<loan_id> the risk stored with one of your loans -> {risk, riskVotes}
"""
from flask import Blueprint, g, jsonify, request

from .. import config
from ..middleware.authentication import login_required
from ..middleware.authorization import loan_owner_required, rate_limit
from ..services import prediction_service
from ..utils import validators as V
from ..utils.validators import ApiError

bp = Blueprint("predictions", __name__)


@bp.post("/predict")
@login_required
def predict():
    d = V.prediction_input(V.body(request))
    rate_limit("predict:" + g.user.id, 60, 60)
    out = prediction_service.predict_for_input(d)
    return jsonify({**out, "redirect": config.PAGES["results"]})


@bp.get("/predictions/<int:loan_id>")
@login_required
@loan_owner_required
def saved(loan_id):
    out = prediction_service.saved_prediction(loan_id)
    if out is None:
        raise ApiError(404, "This loan has not been scored yet.")
    return jsonify(out)
