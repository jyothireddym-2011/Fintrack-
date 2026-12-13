"""SQLite: schema, connections and the shared counters (rate limits, login lockouts).

Models never commit; services decide when a unit of work is finished (database.commit / rollback).
The database file itself lives in backend/database/fintrack.db (set DB_PATH or INSTANCE_DIR to move it).
"""
import random
import sqlite3
import time
from dataclasses import fields

from flask import current_app, g

# Money is whole paise (integers) everywhere.
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id TEXT PRIMARY KEY, first TEXT NOT NULL, last TEXT NOT NULL,
  email TEXT NOT NULL UNIQUE, phone TEXT NOT NULL UNIQUE,
  salt TEXT NOT NULL, hash TEXT NOT NULL, created_at TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS sessions (
  sid_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE, exp REAL NOT NULL);

CREATE TABLE IF NOT EXISTS otps (            -- forgot-password codes (one live code per e-mail)
  email TEXT PRIMARY KEY, salt TEXT NOT NULL, code_hash TEXT NOT NULL, exp REAL NOT NULL,
  attempts INTEGER NOT NULL DEFAULT 0, sent_at REAL NOT NULL, sent_count INTEGER NOT NULL DEFAULT 1, window_start REAL NOT NULL,
  token_hash TEXT, token_exp REAL);

-- One row per real person, shared by every lender. Aadhaar is stored only as a keyed hash + last 4 digits.
CREATE TABLE IF NOT EXISTS borrowers (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, email TEXT, mobile TEXT NOT NULL, aadhaar_last4 TEXT NOT NULL,
  photo TEXT, embedding BLOB, created_at TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS loans (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  borrower_id TEXT NOT NULL REFERENCES borrowers(id) ON DELETE CASCADE,
  lender_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  amount INTEGER NOT NULL, paid INTEGER NOT NULL DEFAULT 0, due INTEGER NOT NULL,
  status_class TEXT NOT NULL, occupation TEXT NOT NULL, age INTEGER NOT NULL, income INTEGER NOT NULL,
  pw_salt TEXT NOT NULL, pw_hash TEXT NOT NULL,
  agreement_name TEXT NOT NULL, agreement_data TEXT NOT NULL,
  risk TEXT, risk_detail TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
  UNIQUE (borrower_id, lender_id));

CREATE TABLE IF NOT EXISTS payments (
  id INTEGER PRIMARY KEY AUTOINCREMENT, loan_id INTEGER NOT NULL REFERENCES loans(id) ON DELETE CASCADE,
  amount INTEGER NOT NULL, paid_at TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS contacts (
  id INTEGER PRIMARY KEY AUTOINCREMENT, first TEXT, last TEXT, email TEXT, phone TEXT, message TEXT, at TEXT);

-- Shared counters. They live in the database (not in process memory) so every worker sees the same numbers.
CREATE TABLE IF NOT EXISTS rate_hits (key TEXT NOT NULL, at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS login_failures (key TEXT PRIMARY KEY, n INTEGER NOT NULL, until REAL NOT NULL, updated REAL NOT NULL);

-- Indexes for the queries the app runs most (CREATE ... IF NOT EXISTS also upgrades existing databases).
CREATE INDEX IF NOT EXISTS idx_loans_lender ON loans (lender_id, id);
CREATE INDEX IF NOT EXISTS idx_payments_loan ON payments (loan_id);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions (user_id);
CREATE INDEX IF NOT EXISTS idx_sessions_exp ON sessions (exp);
CREATE INDEX IF NOT EXISTS idx_rate_hits ON rate_hits (key, at);
CREATE INDEX IF NOT EXISTS idx_login_failures_updated ON login_failures (updated);
"""


# ---------- connections ------------------------------------------------------------------------------------------
def connect(path):
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


def init_db(path):
    db = connect(path)
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript(SCHEMA)
    db.commit()
    db.close()


def get_db():
    if "db" not in g:
        g.db = connect(current_app.config["DB_PATH"])
    return g.db


def close_db(_=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def commit():
    get_db().commit()


def rollback():
    get_db().rollback()


def build(cls, row):
    """sqlite Row -> dataclass (extra columns are ignored, None stays None)."""
    if row is None:
        return None
    keys = set(row.keys())
    return cls(**{f.name: row[f.name] for f in fields(cls) if f.name in keys})


# ---------- shared counters: rate limits and lockouts ------------------------------------------------------------
# Each call uses its own short transaction, so a request that fails and rolls back still counts.
def _tx(fn):
    db = connect(current_app.config["DB_PATH"])
    try:
        db.execute("BEGIN IMMEDIATE")
        out = fn(db)
        db.commit()
        return out
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def hit(key, limit, window):
    """Records one hit unless `limit` hits already happened in the last `window` seconds. -> True if allowed."""
    def run(db):
        now = time.time()
        db.execute("DELETE FROM rate_hits WHERE key = ? AND at <= ?", (key, now - window))
        if db.execute("SELECT COUNT(*) FROM rate_hits WHERE key = ?", (key,)).fetchone()[0] >= limit:
            return False
        db.execute("INSERT INTO rate_hits (key, at) VALUES (?, ?)", (key, now))
        if random.random() < 0.02:                                   # housekeeping: nothing here lives longer than a day
            db.execute("DELETE FROM rate_hits WHERE at < ?", (now - 86400,))
            db.execute("DELETE FROM login_failures WHERE updated < ?", (now - 86400,))
        return True
    return _tx(run)


def is_locked(key):
    def run(db):
        row = db.execute("SELECT until FROM login_failures WHERE key = ?", (key,)).fetchone()
        return bool(row and row["until"] > time.time())
    return _tx(run)


def register_failure(key, max_tries, lock_seconds):
    def run(db):
        now = time.time()
        row = db.execute("SELECT n, until FROM login_failures WHERE key = ?", (key,)).fetchone()
        expired = row and row["until"] and row["until"] <= now
        n = (0 if expired or not row else row["n"]) + 1
        db.execute("INSERT OR REPLACE INTO login_failures (key, n, until, updated) VALUES (?,?,?,?)",
                   (key, n, now + lock_seconds if n >= max_tries else 0, now))
    _tx(run)


def clear_failure(key):
    _tx(lambda db: db.execute("DELETE FROM login_failures WHERE key = ?", (key,)))


def clear_failures_ending_with(suffix):
    _tx(lambda db: db.execute("DELETE FROM login_failures WHERE substr(key, -length(?)) = ?", (suffix, suffix)))
