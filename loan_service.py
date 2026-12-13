"""Borrower registry and lending rules.

  borrower check / face check   is this person already known? (name + Aadhaar + mobile, or the face)
  create                        enter lending: duplicate, identity and face checks, then save + score the risk
  lookup / find / pay / remove  edit lending (old loan - paying now = due) and remove lending
  cards / results / photo / agreement   lists and downloads for the logged-in lender
"""
import base64
import sqlite3
from datetime import datetime, timedelta, timezone

from image_processing import ImageError, face_matching, image_upload

from .. import database as db
from ..models import borrower_model, loan_model
from ..models.borrower_model import Borrower
from ..models.loan_model import Loan
from ..utils.security import borrower_key, check_pw, hash_pw
from ..utils.validators import STATUS_MAP, ApiError, norm_name
from . import prediction_service
from .auth_service import now_iso

DIFFERENT_NAME = "These Aadhaar and mobile details are already registered under a different name. Check the details."
IST = timezone(timedelta(hours=5, minutes=30))


# ---------- how money, dates and phone numbers are shown to the lender -------------------------------------------
def rupees(p):
    return f"{p / 100:.2f}"


def when(iso):
    d = datetime.fromisoformat(iso).astimezone(IST)
    return d.strftime("%d %b %Y"), d.strftime("%I:%M %p") + " IST"


def mask(mobile):
    return "******" + mobile[-4:]


def loan_view(l, me):
    date, time_ = when(l.created_at)
    return {"amount": rupees(l.amount), "paid": rupees(l.paid), "due": rupees(l.due), "date": date, "time": time_,
            "lenderName": f"{l.lender_first} {l.lender_last}", "lenderPhone": l.lender_phone, "isMine": l.lender_id == me}


# ---------- is this borrower already in the shared records? ------------------------------------------------------
def summary(br, me):
    loans = loan_model.with_lenders(br.id)
    return {"exists": True, "confirmed": True,
            "borrower": {"name": br.name, "mobile": mask(br.mobile), "aadhaarLast4": br.aadhaar_last4},
            "loans": [loan_view(l, me) for l in loans], "totalDue": rupees(sum(l.due for l in loans))}


def check_borrower(cfg, user, c):
    br = borrower_model.get(borrower_key(cfg["SECRET_KEY"], c["aadhaar"], c["mobile"]))
    if not br:
        return {"exists": False}
    if norm_name(br.name) != norm_name(c["name"]):
        return {"exists": True, "confirmed": False, "message": DIFFERENT_NAME}
    return summary(br, user.id)


def face_check(cfg, user, d):
    if not image_upload.available(cfg["FACE_MODE"]):
        raise ApiError(503, "Face matching is not enabled on this server.")
    try:
        emb = image_upload.embed_data_url(d["photo"])
    except ImageError as e:
        raise ApiError(400, str(e))
    bid, score = face_matching.best_match(emb, borrower_model.embeddings())
    if not bid:
        return {"matched": False}
    out = summary(borrower_model.get(bid), user.id)
    out.update(matched=True, score=round(score, 2))
    if d["has_ids"]:                                    # compare with what was typed on the form
        out["sameAsEntered"] = borrower_key(cfg["SECRET_KEY"], d["aadhaar"], d["mobile"]) == bid
    return out


# ---------- enter lending ----------------------------------------------------------------------------------------
def create(cfg, user, d):
    key = borrower_key(cfg["SECRET_KEY"], d["aadhaar"], d["mobile"])
    br = borrower_model.get(key)
    if br and norm_name(br.name) != norm_name(d["name"]):
        raise ApiError(409, DIFFERENT_NAME)
    if br and loan_model.for_lender(key, user.id):
        raise ApiError(409, "A record already exists for this Aadhaar and mobile number.")

    embedding = None
    if image_upload.available(cfg["FACE_MODE"]):         # image processing: the photo must be one clear face
        try:
            embedding = image_upload.embed_data_url(d["photo"])
        except ImageError as ex:
            raise ApiError(400, str(ex))
        if cfg["FACE_ENFORCE"]:
            if face_matching.best_match(embedding, borrower_model.embeddings(exclude_id=key))[0]:
                raise ApiError(409, "This face is already registered under different Aadhaar/mobile details. Check the borrower's identity.")
            if br and br.embedding and face_matching.best_match(embedding, [(key, br.embedding)])[0] is None:
                raise ApiError(409, "The photo does not match the borrower already registered with these details.")

    now, (salt, h) = now_iso(), hash_pw(d["password"])
    photo_ref = None
    try:
        if not br:                                       # the photo is kept as a file in image_processing/storage
            try:
                photo_ref = image_upload.save(image_upload.receive(d["photo"], ("jpeg",)), cfg["IMAGE_STORAGE_DIR"])
            except ImageError as ex:
                raise ApiError(400, str(ex))
            borrower_model.create(Borrower(key, d["name"], d["email"], d["mobile"], d["aadhaar"][-4:], photo_ref, embedding, now))
        elif embedding and not br.embedding:
            borrower_model.set_embedding(key, embedding)
        loan_id = loan_model.create(Loan(0, key, user.id, d["amount"], 0, d["amount"], STATUS_MAP[d["status"]], d["occupation"], d["age"],
                                         d["income"], salt, h, d["agreement_name"], d["agreement_data"], None, None, now, now))
        level, votes = prediction_service.refresh_loan_risk(loan_id)
        db.commit()
    except sqlite3.IntegrityError:
        db.rollback()
        image_upload.delete(photo_ref, cfg["IMAGE_STORAGE_DIR"])
        raise ApiError(409, "A record already exists for this Aadhaar and mobile number.")
    except Exception:
        image_upload.delete(photo_ref, cfg["IMAGE_STORAGE_DIR"])    # nothing was saved, so the new photo file must not stay behind
        raise
    return {"risk": level, "riskVotes": votes, "faceChecked": embedding is not None}


# ---------- edit / remove lending --------------------------------------------------------------------------------
def _own_loan(cfg, user, c, check_password):
    """The lender's own loan for name + Aadhaar + mobile (+ loan password). One generic error so nothing leaks."""
    key = borrower_key(cfg["SECRET_KEY"], c["aadhaar"], c["mobile"])
    guard = f"loanpw|{user.id}|{key}"                    # computed from the input, so it does not reveal whether the borrower exists
    if check_password and db.is_locked(guard):
        raise ApiError(429, "Too many wrong attempts for this record. Try again in 15 minutes.")
    br = borrower_model.get(key)
    loan = br and norm_name(br.name) == norm_name(c["name"]) and loan_model.for_lender(br.id, user.id) or None
    if check_password:
        ok = check_pw(c["password"], loan.pw_salt if loan else None, loan.pw_hash if loan else None)
        if not loan or not ok:
            db.register_failure(guard, 5, 15 * 60)
            raise ApiError(404, "No matching record. Check the name, Aadhaar, mobile and password.")
        db.clear_failure(guard)
    return br, loan


def lookup(cfg, user, c):
    """Confirms the old loan belongs to this person (no password needed; only the lender's own loans are visible)."""
    br, loan = _own_loan(cfg, user, c, False)
    if not br:
        return None
    if norm_name(br.name) != norm_name(c["name"]):
        return {"confirmed": False, "message": "The name does not match the Aadhaar and mobile number on this loan."}
    if not loan:
        return None
    date, time_ = when(loan.created_at)
    return {"confirmed": True, "name": br.name, "aadhaarLast4": br.aadhaar_last4, "mobile": mask(br.mobile),
            "amount": loan.amount, "paid": loan.paid, "due": loan.due, "date": date, "time": time_, "risk": loan.risk}


def find(cfg, user, c):
    br, loan = _own_loan(cfg, user, c, True)
    return {"name": br.name, "amount": loan.amount, "paid": loan.paid, "due": loan.due}


def pay(cfg, user, c, paying):
    br, loan = _own_loan(cfg, user, c, True)
    if paying > loan.due:
        raise ApiError(400, f"Paid amount cannot be more than the old loan amount (Rs. {rupees(loan.due)}).")
    paid = loan.paid + paying
    due = loan.amount - paid                             # the server, not the browser, decides the due amount
    now = now_iso()
    if not loan_model.apply_payment(loan.id, paid, due, now, loan.due):
        db.rollback()
        raise ApiError(409, "This loan was just changed. Reload and try again.")
    loan_model.add_payment(loan.id, paying, now)
    level, _ = prediction_service.refresh_loan_risk(loan.id)
    db.commit()
    return {"paid": paid, "due": due, "risk": level}


def remove(cfg, user, c):
    br, loan = _own_loan(cfg, user, c, True)
    loan_model.delete(loan.id)
    photo_ref = None
    if loan_model.count_for_borrower(br.id) == 0:
        photo_ref = borrower_model.photo_ref(br.id)
        borrower_model.delete(br.id)                     # nobody lends to them any more: drop photo + face data
    db.commit()
    image_upload.delete(photo_ref, cfg["IMAGE_STORAGE_DIR"])


# ---------- lists and downloads ----------------------------------------------------------------------------------
def _page(items, page, per, total):
    return {"items": items, "page": page, "perPage": per, "total": total, "hasMore": page * per < total}


def cards(user, page, per):
    rows = loan_model.cards_for_lender(user.id, per, (page - 1) * per)
    items = [{"id": l.id, "name": l.borrower_name, "fileName": l.agreement_name, "date": when(l.created_at)[0],
              "photoUrl": f"/api/lendings/{l.id}/photo", "fileUrl": f"/api/lendings/{l.id}/agreement"} for l in rows]
    return _page(items, page, per, loan_model.count_for_lender(user.id))


def results(user, page, per):
    offset = (page - 1) * per
    rows = loan_model.page_for_lender(user.id, per, offset)
    items = [{"ref": f"FT-{offset + i:04d}", "type": f"Lending (risk: {(l.risk or 'n/a').replace('_', ' ').title()})", "amount": rupees(l.amount),
              "status": "Paid" if l.due == 0 else "Part paid" if l.paid else "Pending"} for i, l in enumerate(rows, 1)]
    return _page(items, page, per, loan_model.count_for_lender(user.id))


def _decode(data_url):
    """data:<mime>;base64,<payload> -> (bytes, mime). The validators already guaranteed this shape when it was saved."""
    head, payload = data_url.split(",", 1)
    return base64.b64decode(payload), head[5:].split(";")[0] or "application/octet-stream"


def photo(cfg, user, loan_id):
    found = image_upload.load(loan_model.photo_of(loan_id, user.id), cfg["IMAGE_STORAGE_DIR"])
    if not found:
        raise ApiError(404, "Not found.")
    return found


def agreement(user, loan_id):
    found = loan_model.agreement_of(loan_id, user.id)
    if not found:
        raise ApiError(404, "Not found.")
    name, data_url = found
    return (name, *_decode(data_url))
