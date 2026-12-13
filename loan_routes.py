"""Enter, edit and remove lending, plus the lender's lists. All need a login.

  POST /api/lendings          enter lending   -> 201 {risk, ..., redirect: /pages/thankyou.html?a=added}
  POST /api/lendings/lookup   edit page preview (is this the right loan?)
  POST /api/lendings/find     name + Aadhaar + mobile + loan password -> the loan (checked before the page asks to continue)
  POST /api/lendings/update   record a payment -> {paid, due, risk, redirect: /pages/thankyou.html?a=updated}
  POST /api/lendings/remove   delete the record -> {redirect: /pages/thankyou.html?a=removed}
  GET  /api/lendings          cards for the dashboard
  GET  /api/lendings/<id>/photo, /agreement   the owner's files
  GET  /api/results           the results table
"""
from flask import Blueprint, Response, current_app, g, jsonify, request

from .. import config
from ..middleware.authentication import login_required
from ..middleware.authorization import loan_owner_required, rate_limit
from ..services import loan_service as svc
from ..utils import validators as V

bp = Blueprint("loans", __name__)
cfg = lambda: current_app.config


@bp.post("/lendings")
@login_required
def create():
    out = svc.create(cfg(), g.user, V.new_lending(V.body(request)))
    return jsonify({**out, "redirect": config.PAGES["added"]}), 201


@bp.post("/lendings/lookup")
@login_required
def lookup():
    c = V.credentials(V.body(request))
    rate_limit("lookup:" + g.user.id, 60, 60)
    return jsonify(svc.lookup(cfg(), g.user, c))


@bp.post("/lendings/find")
@login_required
def find():
    return jsonify(svc.find(cfg(), g.user, V.credentials(V.body(request), True)))


@bp.post("/lendings/update")
@login_required
def update():
    b = V.body(request)
    out = svc.pay(cfg(), g.user, V.credentials(b, True), V.paying(b))
    return jsonify({**out, "redirect": config.PAGES["updated"]})


@bp.post("/lendings/remove")
@login_required
def remove():
    svc.remove(cfg(), g.user, V.credentials(V.body(request), True))
    return jsonify({"redirect": config.PAGES["removed"]})


@bp.get("/lendings")
@login_required
def mine():
    return jsonify(svc.cards(g.user, *V.page_args(request)))


@bp.get("/lendings/<int:loan_id>/photo")
@login_required
@loan_owner_required
def photo(loan_id):
    data, mime = svc.photo(cfg(), g.user, loan_id)
    resp = Response(data, mimetype=mime)
    resp.headers["Cache-Control"] = "private, max-age=600"          # the photo never changes; only this browser may keep it
    return resp


@bp.get("/lendings/<int:loan_id>/agreement")
@login_required
@loan_owner_required
def agreement(loan_id):
    name, data, mime = svc.agreement(g.user, loan_id)
    resp = Response(data, mimetype=mime)
    resp.headers.set("Content-Disposition", "attachment", filename=name)     # always a download, never shown in the page
    return resp


@bp.get("/results")
@login_required
def results():
    return jsonify(svc.results(g.user, *V.page_args(request)))
