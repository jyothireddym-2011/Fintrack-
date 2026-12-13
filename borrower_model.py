"""Borrowers: one row per real person, shared by every lender."""
from dataclasses import dataclass
from typing import Optional

from ..database import build, get_db


@dataclass
class Borrower:
    id: str; name: str; email: Optional[str]; mobile: str; aadhaar_last4: str
    photo: Optional[str]; embedding: Optional[bytes]; created_at: str


def get(borrower_id):
    """Without the photo: lookups run on every keystroke of the form and never need it."""
    return build(Borrower, get_db().execute("SELECT id, name, email, mobile, aadhaar_last4, NULL AS photo, embedding, created_at "
                                            "FROM borrowers WHERE id = ?", (borrower_id,)).fetchone())


def create(b: Borrower):
    get_db().execute("INSERT INTO borrowers (id, name, email, mobile, aadhaar_last4, photo, embedding, created_at) VALUES (?,?,?,?,?,?,?,?)",
                     (b.id, b.name, b.email, b.mobile, b.aadhaar_last4, b.photo, b.embedding, b.created_at))


def set_embedding(borrower_id, embedding):
    get_db().execute("UPDATE borrowers SET embedding = ? WHERE id = ?", (embedding, borrower_id))


def photo_ref(borrower_id):
    """The saved photo's file name (or, in old rows, the whole data URL)."""
    r = get_db().execute("SELECT photo FROM borrowers WHERE id = ?", (borrower_id,)).fetchone()
    return r["photo"] if r else None


def delete(borrower_id):
    get_db().execute("DELETE FROM borrowers WHERE id = ?", (borrower_id,))


def embeddings(exclude_id=None):
    """[(borrower_id, embedding_bytes)] for face matching."""
    rows = get_db().execute("SELECT id, embedding FROM borrowers WHERE id IS NOT ?", (exclude_id,)).fetchall()
    return [(r["id"], r["embedding"]) for r in rows]
