"""Feature engineering and dataset loading, shared by training, evaluation and the live server.

Changing FEATURES or vector() means the model must be retrained.
Importing this module needs nothing beyond the standard library; numpy is imported only inside load_dataset()/split().
"""
import csv
from pathlib import Path

ML_DIR = Path(__file__).resolve().parent
DATASET_PATH = ML_DIR / "dataset" / "loan_data.csv"

OCCUPATIONS = ("worker", "student_working", "student", "employee", "self_employed", "unemployed")
STATUS_ORDER = {"below_middle": 0, "middle": 1, "high": 2}
FEATURES = (["age", "income", "amount", "amount_to_income", "status", "has_history", "paid_pct", "months_between"]
            + [f"occ_{o}" for o in OCCUPATIONS])

LEVELS = ("NO", "LOW", "MEDIUM", "MEDIUM_HIGH", "HIGH")   # index = the integer stored in the "risk" column
LEVEL_TO_INT = {name: i for i, name in enumerate(LEVELS)}

CSV_COLUMNS = ["age", "occupation", "status", "income", "amount", "paid_pct", "months_between", "risk"]

SEED = 0
TEST_SIZE = 0.2


def vector(age, occupation, status, income, amount, paid_pct=None, months_between=None):
    """Rupees in, list of numbers out (same order as FEATURES). Missing payment history -> has_history 0."""
    hist = paid_pct is not None and months_between is not None
    return ([float(age), float(income), float(amount), float(amount) / max(float(income), 1000.0),
             float(STATUS_ORDER[status]), 1.0 if hist else 0.0,
             float(min(max(paid_pct, 0), 100)) if hist else 0.0, float(months_between) if hist else 0.0]
            + [1.0 if occupation == o else 0.0 for o in OCCUPATIONS])


def _optional_float(value):
    value = (value or "").strip()
    return float(value) if value else None


def read_rows(path=DATASET_PATH):
    """Read and validate the CSV. -> list of dicts with typed values (paid_pct / months_between may be None)."""
    path = Path(path)
    rows = []
    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        missing = [c for c in CSV_COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"{path.name}: missing column(s): {', '.join(missing)}")
        for n, r in enumerate(reader, start=2):             # line 1 is the header
            try:
                row = {"age": int(float(r["age"])), "occupation": r["occupation"].strip(), "status": r["status"].strip(),
                       "income": float(r["income"]), "amount": float(r["amount"]),
                       "paid_pct": _optional_float(r["paid_pct"]), "months_between": _optional_float(r["months_between"]),
                       "risk": int(float(r["risk"]))}
            except (TypeError, ValueError) as e:
                raise ValueError(f"{path.name} line {n}: {e}") from None
            if row["occupation"] not in OCCUPATIONS:
                raise ValueError(f"{path.name} line {n}: unknown occupation {row['occupation']!r}")
            if row["status"] not in STATUS_ORDER:
                raise ValueError(f"{path.name} line {n}: unknown status {row['status']!r}")
            if not 0 <= row["risk"] < len(LEVELS):
                raise ValueError(f"{path.name} line {n}: risk must be 0-{len(LEVELS) - 1}, got {row['risk']}")
            rows.append(row)
    if not rows:
        raise ValueError(f"{path.name}: no rows")
    return rows


def load_dataset(path=DATASET_PATH):
    """-> (X, y) as numpy arrays, ready for scikit-learn."""
    import numpy as np
    rows = read_rows(path)
    X = [vector(r["age"], r["occupation"], r["status"], r["income"], r["amount"], r["paid_pct"], r["months_between"])
         for r in rows]
    return np.array(X), np.array([r["risk"] for r in rows], dtype=int)


def split(X, y):
    """The one train / hold-out split used by train.py and evaluation.py (so the hold-out is never trained on)."""
    import numpy as np
    from sklearn.model_selection import train_test_split
    counts = np.bincount(y)
    stratify = y if counts[counts > 0].min() >= 2 else None
    return train_test_split(X, y, test_size=TEST_SIZE, random_state=SEED, stratify=stratify)
