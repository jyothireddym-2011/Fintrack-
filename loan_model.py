"""Loans and their payments. Money is whole paise."""
from dataclasses import dataclass
from typing import Optional

from ..database import build, get_db


@dataclass
class Loan:
    id: int; borrower_id: str; lender_id: str; amount: int; paid: int; due: int
    status_class: str; occupation: str; age: int; income: int
    pw_salt: str; pw_hash: str; agreement_name: str; agreement_data: str
    risk: Optional[str]; risk_detail: Optional[str]; created_at: str; updated_at: str


@dataclass
class LoanSummary:
    """A loan without its heavy columns (agreement file, password hash) - for lists and counts."""
    id: int; amount: int; paid: int; due: int; risk: Optional[str]; created_at: str; agreement_name: str


@dataclass
class LoanWithLender:
    amount: int; paid: int; due: int; created_at: str; lender_id: str
    lender_first: str; lender_last: str; lender_phone: str


@dataclass
class LoanCard:
    id: int; agreement_name: str; created_at: str; borrower_name: str


# Everything except the agreement file (up to ~2 MB of base64 per loan). `'' AS agreement_data` keeps the Loan shape.
LIGHT = ("id, borrower_id, lender_id, amount, paid, due, status_class, occupation, age, income, pw_salt, pw_hash, "
         "agreement_name, '' AS agreement_data, risk, risk_detail, created_at, updated_at")


# ---------- loans ------------------------------------------------------------------------------------------------
def for_lender(borrower_id, lender_id):
    return build(Loan, get_db().execute(f"SELECT {LIGHT} FROM loans WHERE borrower_id = ? AND lender_id = ?", (borrower_id, lender_id)).fetchone())


def get(loan_id):
    return build(Loan, get_db().execute(f"SELECT {LIGHT} FROM loans WHERE id = ?", (loan_id,)).fetchone())


def owner_of(loan_id):
    """-> the lender's user id, or None if there is no such loan."""
    r = get_db().execute("SELECT lender_id FROM loans WHERE id = ?", (loan_id,)).fetchone()
    return r["lender_id"] if r else None


def create(l: Loan):
    cur = get_db().execute(
        "INSERT INTO loans (borrower_id, lender_id, amount, paid, due, status_class, occupation, age, income, pw_salt, pw_hash, "
        "agreement_name, agreement_data, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (l.borrower_id, l.lender_id, l.amount, l.paid, l.due, l.status_class, l.occupation, l.age, l.income, l.pw_salt, l.pw_hash,
         l.agreement_name, l.agreement_data, l.created_at, l.updated_at))
    return cur.lastrowid


def apply_payment(loan_id, paid, due, now, expected_due):
    """Only succeeds if nobody changed the loan in between (stops a double click paying twice)."""
    cur = get_db().execute("UPDATE loans SET paid = ?, due = ?, updated_at = ? WHERE id = ? AND due = ?", (paid, due, now, loan_id, expected_due))
    return cur.rowcount == 1


def set_risk(loan_id, level, detail_json):
    get_db().execute("UPDATE loans SET risk = ?, risk_detail = ? WHERE id = ?", (level, detail_json, loan_id))


def risk_of(loan_id):
    """-> (risk level, risk_detail JSON text) or None."""
    r = get_db().execute("SELECT risk, risk_detail FROM loans WHERE id = ?", (loan_id,)).fetchone()
    return (r["risk"], r["risk_detail"]) if r else None


def delete(loan_id):
    get_db().execute("DELETE FROM loans WHERE id = ?", (loan_id,))


def count_for_borrower(borrower_id):
    return get_db().execute("SELECT COUNT(*) FROM loans WHERE borrower_id = ?", (borrower_id,)).fetchone()[0]


def with_lenders(borrower_id):
    rows = get_db().execute(
        "SELECT l.amount, l.paid, l.due, l.created_at, l.lender_id, u.first AS lender_first, u.last AS lender_last, u.phone AS lender_phone "
        "FROM loans l JOIN users u ON u.id = l.lender_id WHERE l.borrower_id = ? ORDER BY l.created_at DESC", (borrower_id,)).fetchall()
    return [build(LoanWithLender, r) for r in rows]


def count_for_lender(lender_id):
    return get_db().execute("SELECT COUNT(*) FROM loans WHERE lender_id = ?", (lender_id,)).fetchone()[0]


def stats_for_lender(lender_id):
    """-> (all loans, fully paid loans) counted in SQL."""
    r = get_db().execute("SELECT COUNT(*), COALESCE(SUM(due = 0), 0) FROM loans WHERE lender_id = ?", (lender_id,)).fetchone()
    return r[0], r[1]


def page_for_lender(lender_id, limit, offset):
    rows = get_db().execute("SELECT id, amount, paid, due, risk, created_at, agreement_name FROM loans WHERE lender_id = ? "
                            "ORDER BY id LIMIT ? OFFSET ?", (lender_id, limit, offset)).fetchall()
    return [build(LoanSummary, r) for r in rows]


def cards_for_lender(lender_id, limit, offset):
    """Newest first. No photo and no agreement here - the browser fetches those one by one."""
    rows = get_db().execute("SELECT l.id, l.agreement_name, l.created_at, b.name AS borrower_name FROM loans l "
                            "JOIN borrowers b ON b.id = l.borrower_id WHERE l.lender_id = ? ORDER BY l.created_at DESC, l.id DESC LIMIT ? OFFSET ?",
                            (lender_id, limit, offset)).fetchall()
    return [build(LoanCard, r) for r in rows]


def photo_of(loan_id, lender_id):
    r = get_db().execute("SELECT b.photo FROM loans l JOIN borrowers b ON b.id = l.borrower_id WHERE l.id = ? AND l.lender_id = ?",
                         (loan_id, lender_id)).fetchone()
    return r["photo"] if r else None


def agreement_of(loan_id, lender_id):
    """-> (file name, data URL) or None. Only the lender who made the loan can read it."""
    r = get_db().execute("SELECT agreement_name, agreement_data FROM loans WHERE id = ? AND lender_id = ?", (loan_id, lender_id)).fetchone()
    return (r["agreement_name"], r["agreement_data"]) if r else None


# ---------- payments ---------------------------------------------------------------------------------------------
def add_payment(loan_id, amount, paid_at):
    get_db().execute("INSERT INTO payments (loan_id, amount, paid_at) VALUES (?,?,?)", (loan_id, amount, paid_at))


def payment_times(loan_id):
    return [r["paid_at"] for r in get_db().execute("SELECT paid_at FROM payments WHERE loan_id = ?", (loan_id,))]
