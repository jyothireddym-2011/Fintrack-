"""Accounts and sessions (signup, login, logout), forgot password (e-mailed OTP), contact messages and e-mail sending."""
import logging
import smtplib
import threading
import time
import uuid
from datetime import datetime, timezone
from email.message import EmailMessage

from flask import current_app

from .. import database as db
from ..models import loan_model, user_model
from ..models.user_model import Otp, User
from ..utils.security import check_pw, hash_pw, new_otp_code, new_token, same, sha
from ..utils.validators import ApiError

log = logging.getLogger(__name__)

LOGIN_MAX, LOCK_SECONDS = 5, 15 * 60
BAD_LOGIN = "Incorrect email or password."          # same answer whether the e-mail exists or not
OTP_MAX_TRIES, OTP_PER_HOUR, TOKEN_SECONDS = 5, 5, 10 * 60


def now_iso():
    return datetime.now(timezone.utc).isoformat()


# ---------- signup / login / logout ------------------------------------------------------------------------------
def signup(v):
    if user_model.by_email(v["email"]):
        raise ApiError(409, "An account with this email already exists. Try logging in.")
    if user_model.by_phone(v["phone"]):
        raise ApiError(409, "An account with this phone number already exists. Try logging in.")
    salt, h = hash_pw(v["password"])
    user_model.create(User(str(uuid.uuid4()), v["first"], v["last"], v["email"], v["phone"], salt, h, now_iso()))
    db.commit()


def login(email, password, ip, session_seconds):
    """-> session id for the cookie"""
    key = f"{ip}|{email}"
    if db.is_locked(key):
        raise ApiError(429, "Too many failed attempts. Try again in 15 minutes.")
    user = user_model.by_email(email)
    # check_pw does the same amount of work when the account does not exist, and failures are counted for unknown
    # e-mails too, so neither the message, the timing nor the lockout reveals whether an account exists.
    if not check_pw(password, user.salt if user else None, user.hash if user else None):
        db.register_failure(key, LOGIN_MAX, LOCK_SECONDS)
        raise ApiError(401, BAD_LOGIN)
    db.clear_failure(key)
    sid = new_token()
    user_model.purge_expired_sessions(time.time())
    user_model.create_session(sha(sid), user.id, time.time() + session_seconds)
    db.commit()
    return sid


def user_for_session(sid):
    if not sid:
        return None
    found = user_model.find_session(sha(sid))
    if not found:
        return None
    user, exp = found
    if exp < time.time():
        user_model.delete_session(sha(sid))
        db.commit()
        return None
    return user


def logout(sid):
    if sid:
        user_model.delete_session(sha(sid))
        db.commit()


def profile(user):
    active, paid_off = loan_model.stats_for_lender(user.id)
    return {"first": user.first, "last": user.last, "email": user.email, "phone": user.phone,
            "stats": {"active": active, "approved": paid_off, "pending": active - paid_off}}


# ---------- forgot password: e-mail a 6-digit OTP -> verify it -> set a new password -----------------------------
def send_mail(cfg, to, subject, body):
    """Without SMTP settings the message is printed to the console (development only)."""
    if not cfg["SMTP_HOST"]:
        print(f"\n[DEV MAIL - SMTP not configured]\nTo: {to}\nSubject: {subject}\n{body}\n", flush=True)
        return
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = cfg["SMTP_FROM"], to, subject
    msg.set_content(body)
    cls = smtplib.SMTP_SSL if cfg["SMTP_PORT"] == 465 else smtplib.SMTP
    with cls(cfg["SMTP_HOST"], cfg["SMTP_PORT"], timeout=15) as smtp:
        if cls is smtplib.SMTP:
            smtp.starttls()
        if cfg["SMTP_USER"]:
            smtp.login(cfg["SMTP_USER"], cfg["SMTP_PASSWORD"])
        smtp.send_message(msg)


def send_otp(cfg, to, first_name, code, minutes):
    send_mail(cfg, to, "Your Fintrack verification code",
              f"Hi {first_name},\n\nYour Fintrack password reset code is: {code}\n\n"
              f"It expires in {minutes} minutes. If you did not ask for this, ignore this e-mail - your password has not changed.\n\n- Fintrack")


def _deliver(app, email, first, code, minutes):
    """Sends the e-mail. A failure is logged and the unusable code is removed (the person can simply ask again)."""
    with app.app_context():
        try:
            send_otp(app.config, email, first, code, minutes)
        except Exception:
            app.logger.exception("Could not send the OTP e-mail")
            user_model.delete_otp(email)
            db.commit()


def request_code(cfg, email):
    """Always looks the same from outside: nothing tells the caller whether the e-mail has an account."""
    user = user_model.by_email(email)
    if not user:
        hash_pw("000000")                               # same work as a real request, so timing does not give it away
        return
    now, row = time.time(), user_model.get_otp(email)
    count, window = 1, now
    if row and now - row.window_start < 3600:
        if row.sent_count >= OTP_PER_HOUR:
            return
        count, window = row.sent_count + 1, row.window_start
    code = new_otp_code()
    salt, h = hash_pw(code)
    user_model.save_otp(Otp(email, salt, h, now + cfg["OTP_MINUTES"] * 60, 0, now, count, window))
    db.commit()
    args = (current_app._get_current_object(), email, user.first, code, cfg["OTP_MINUTES"])
    if cfg.get("MAIL_ASYNC", True):                     # sending (SMTP) is slow; do it after answering
        threading.Thread(target=_deliver, args=args, daemon=True).start()
    else:
        _deliver(*args)


def verify_code(email, code):
    """-> reset token (single use)"""
    row = user_model.get_otp(email)
    if not row or not row.code_hash:
        raise ApiError(400, "Ask for a new code first.")
    if row.exp < time.time():
        user_model.delete_otp(email); db.commit()
        raise ApiError(400, "This code has expired. Ask for a new one.")
    if not (code.isdigit() and len(code) == 6) or not same(hash_pw(code, row.salt)[1], row.code_hash):
        tries = row.attempts + 1
        if tries >= OTP_MAX_TRIES:
            user_model.delete_otp(email); db.commit()
            raise ApiError(400, "Too many wrong codes. Ask for a new one.")
        user_model.set_otp_attempts(email, tries); db.commit()
        raise ApiError(400, f"Wrong code. {OTP_MAX_TRIES - tries} attempts left.")
    token = new_token()
    user_model.mark_otp_verified(email, sha(token), time.time() + TOKEN_SECONDS)
    db.commit()
    return token


def reset_password(email, token, new_password):
    row = user_model.get_otp(email)
    if not row or not row.token_hash or row.token_exp < time.time() or not same(sha(token), row.token_hash):
        raise ApiError(400, "Verification expired. Start again with Forgot password.")
    salt, h = hash_pw(new_password)
    user_model.set_password(email, salt, h)
    user_model.delete_sessions_for_email(email)         # log out everywhere
    user_model.delete_otp(email)
    db.commit()
    db.clear_failures_ending_with("|" + email)          # lift any login lock


# ---------- contact form -----------------------------------------------------------------------------------------
def save_contact(v):
    user_model.add_contact(v["first"], v["last"], v["email"], v["phone"], v["message"], now_iso())
    db.commit()
