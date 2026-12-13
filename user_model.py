"""Users, login sessions, forgot-password codes and contact messages. All SQL for those tables lives here."""
from dataclasses import dataclass
from typing import Optional

from ..database import build, get_db


@dataclass
class User:
    id: str; first: str; last: str; email: str; phone: str; salt: str; hash: str; created_at: str


@dataclass
class Otp:
    email: str; salt: str; code_hash: str; exp: float; attempts: int; sent_at: float; sent_count: int; window_start: float
    token_hash: Optional[str] = None; token_exp: Optional[float] = None


# ---------- users ------------------------------------------------------------------------------------------------
def by_email(email):
    return build(User, get_db().execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone())


def by_phone(phone):
    return build(User, get_db().execute("SELECT * FROM users WHERE phone = ?", (phone,)).fetchone())


def create(u: User):
    get_db().execute("INSERT INTO users (id, first, last, email, phone, salt, hash, created_at) VALUES (?,?,?,?,?,?,?,?)",
                     (u.id, u.first, u.last, u.email, u.phone, u.salt, u.hash, u.created_at))


def set_password(email, salt, hash_):
    get_db().execute("UPDATE users SET salt = ?, hash = ? WHERE email = ?", (salt, hash_, email))


# ---------- sessions (only the hash of the session id is stored) -------------------------------------------------
def create_session(sid_hash, user_id, exp):
    get_db().execute("INSERT INTO sessions VALUES (?,?,?)", (sid_hash, user_id, exp))


def find_session(sid_hash):
    """-> (User, exp) or None"""
    row = get_db().execute("SELECT s.exp, u.* FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.sid_hash = ?", (sid_hash,)).fetchone()
    return (build(User, row), row["exp"]) if row else None


def delete_session(sid_hash):
    get_db().execute("DELETE FROM sessions WHERE sid_hash = ?", (sid_hash,))


def delete_sessions_for_email(email):
    get_db().execute("DELETE FROM sessions WHERE user_id = (SELECT id FROM users WHERE email = ?)", (email,))


def purge_expired_sessions(now):
    get_db().execute("DELETE FROM sessions WHERE exp < ?", (now,))


# ---------- one-time codes for forgot password -------------------------------------------------------------------
def get_otp(email):
    return build(Otp, get_db().execute("SELECT * FROM otps WHERE email = ?", (email,)).fetchone())


def save_otp(o: Otp):
    get_db().execute("INSERT OR REPLACE INTO otps (email, salt, code_hash, exp, attempts, sent_at, sent_count, window_start, token_hash, token_exp) "
                     "VALUES (?,?,?,?,?,?,?,?,?,?)",
                     (o.email, o.salt, o.code_hash, o.exp, o.attempts, o.sent_at, o.sent_count, o.window_start, o.token_hash, o.token_exp))


def set_otp_attempts(email, n):
    get_db().execute("UPDATE otps SET attempts = ? WHERE email = ?", (n, email))


def mark_otp_verified(email, token_hash, token_exp):
    get_db().execute("UPDATE otps SET code_hash = '', token_hash = ?, token_exp = ? WHERE email = ?", (token_hash, token_exp, email))


def delete_otp(email):
    get_db().execute("DELETE FROM otps WHERE email = ?", (email,))


# ---------- contact form messages --------------------------------------------------------------------------------
def add_contact(first, last, email, phone, message, at):
    get_db().execute("INSERT INTO contacts (first, last, email, phone, message, at) VALUES (?,?,?,?,?,?)", (first, last, email, phone, message, at))
