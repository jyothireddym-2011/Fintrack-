"""Risk prediction.

1. If ml/model/loan_model.joblib loads and is confident enough, the trained random forest decides (python -m ml.train).
2. Otherwise, or if the model fails for any reason, the hand-written rule forest below decides: four small decision
   trees (payment frequency, age/occupation, status, income) vote and the majority wins; ties go to the higher risk.
   The frequency tree needs payment history, so it only votes once a loan has at least two payments.
The four rule votes are always returned too, as the explanation shown next to the score.

Assumptions of the rule trees (change if wrong):
  * An amount between two ranges gets the higher risk.
  * An amount below the lowest range counts as that lowest range.
  * Cases the chart does not cover return None (that tree does not vote).
"""
import json
import logging
from collections import Counter
from datetime import datetime
from enum import IntEnum

from ml import predict as risk_model
from ml.preprocessing import vector

from ..models import loan_model

log = logging.getLogger(__name__)
MIN_CONFIDENCE = 0.60      # below this the model is not sure enough and the rule forest decides instead


# ---------- the rule forest (four hand-written trees) ------------------------------------------------------------
class Risk(IntEnum):
    NO = 0
    LOW = 1
    MEDIUM = 2
    MEDIUM_HIGH = 3
    HIGH = 4


def frequency_tree(paid_pct, months_between):
    """paid_pct: 25, 50 or 70 (nearest is used). months_between: gap between payments."""
    pct = min((25, 50, 70), key=lambda p: abs(p - paid_pct))
    if pct == 25:
        if months_between <= 1:
            return Risk.LOW
        return Risk.MEDIUM if months_between <= 5 else Risk.HIGH
    if pct == 50:
        if months_between <= 1:
            return Risk.NO
        return Risk.MEDIUM if months_between <= 12 else Risk.HIGH
    if months_between <= 6:
        return Risk.LOW
    return Risk.MEDIUM if months_between <= 15 else Risk.HIGH


def age_tree(age, amount, occupation):
    """occupation: worker, student_working, student, employee, self_employed, unemployed.
    For age 18 and under, any 'working' occupation counts as working."""
    working = occupation in ("worker", "student_working", "employee", "self_employed")

    if age <= 18:
        if age <= 15 or not working:
            return Risk.HIGH
        return Risk.MEDIUM if amount <= 10_000 else Risk.MEDIUM_HIGH

    if 20 <= age <= 24:
        if occupation == "worker":
            if amount <= 300_000:
                return Risk.NO
            return Risk.MEDIUM if amount < 400_000 else Risk.HIGH
        if occupation == "student_working":
            if amount <= 100_000:
                return Risk.LOW
            return Risk.MEDIUM if amount < 250_000 else Risk.HIGH
        if occupation == "student":
            return Risk.HIGH
        return None

    if 25 < age < 65:
        if occupation == "employee":
            return Risk.LOW if amount <= 700_000 else Risk.HIGH
        if occupation == "self_employed":
            if amount <= 100_000:
                return Risk.LOW
            if amount > 1_000_000:
                return Risk.HIGH
            return None  # 1 lakh to 10 lakh is not defined
        if occupation == "unemployed":
            return Risk.HIGH

    return None  # ages 19, 25 and 65+ are not defined


def status_tree(status, amount):
    """status: below_middle, middle, high."""
    if status == "below_middle":
        if amount <= 50_000:
            return Risk.LOW
        return Risk.MEDIUM if amount <= 200_000 else Risk.HIGH
    if status == "middle":
        if amount <= 100_000:
            return Risk.LOW
        return Risk.MEDIUM if amount < 300_000 else Risk.HIGH
    if status == "high":
        if amount <= 300_000:
            return Risk.LOW
        return Risk.MEDIUM if amount <= 900_000 else Risk.HIGH
    raise ValueError(f"Unknown status: {status}")


def income_tree(income, amount):
    if income <= 20_000:
        low, medium = 200_000, 400_000
    elif income <= 50_000:
        low, medium = 300_000, 500_000
    elif income <= 100_000:
        if amount <= 500_000:
            return Risk.LOW
        return Risk.MEDIUM if amount < 800_000 else Risk.HIGH
    else:
        return None  # income above 1 lakh is not defined
    if amount <= low:
        return Risk.LOW
    return Risk.MEDIUM if amount <= medium else Risk.HIGH


# ---------- scoring ----------------------------------------------------------------------------------------------
def months_between_payments(payment_times):
    t = sorted(datetime.fromisoformat(x) for x in payment_times)
    if len(t) < 2:
        return None
    return (t[-1] - t[0]).total_seconds() / 86400 / 30.44 / (len(t) - 1)


def assess_rules(age, occupation, status, income_rupees, amount_rupees, paid_pct=None, months_between=None):
    """The hand-written rule forest. -> (level name, votes by tree)"""
    votes = {
        "age": age_tree(age, amount_rupees, occupation),
        "status": status_tree(status, amount_rupees),
        "income": income_tree(income_rupees, amount_rupees),
        "frequency": frequency_tree(paid_pct, months_between) if paid_pct is not None and months_between is not None else None,
    }
    counts = Counter(v for v in votes.values() if v is not None)
    final = max(counts, key=lambda r: (counts[r], r))        # the status tree always votes
    return final.name, {k: (v.name if v is not None else None) for k, v in votes.items()}


def assess(age, occupation, status, income_rupees, amount_rupees, paid_pct=None, months_between=None):
    """-> (level name, votes). votes holds the four rule votes plus "model" (the trained model's level, None if unavailable),
    "modelProbabilities" and "decidedBy" ("model" or "rules")."""
    rule_level, votes = assess_rules(age, occupation, status, income_rupees, amount_rupees, paid_pct, months_between)
    votes["model"], votes["modelProbabilities"], votes["decidedBy"] = None, None, "rules"
    forest = risk_model.load()
    if forest is not None:
        try:
            level, probs = forest.predict(vector(age, occupation, status, income_rupees, amount_rupees, paid_pct, months_between))
            votes["model"], votes["modelProbabilities"] = level, probs
            if probs[level] >= MIN_CONFIDENCE:
                votes["decidedBy"] = "model"
                return level, votes
        except Exception:                                  # a bad model file must never stop a loan being saved
            log.exception("Risk model failed; using the rule forest")
    return rule_level, votes


def assess_loan(loan, payment_times):
    """loan: Loan with age, occupation, status_class, income, amount, paid (paise)."""
    amount = loan.amount / 100
    pct = loan.paid * 100 / loan.amount if loan.amount else None
    return assess(loan.age, loan.occupation, loan.status_class, loan.income / 100, amount,
                  pct if payment_times else None, months_between_payments(payment_times))


# ---------- what the routes and the loan service call -----------------------------------------------------------
def predict_for_input(d):
    """d = validators.prediction_input(...) (income and amount in paise). A what-if score; nothing is saved."""
    level, votes = assess(d["age"], d["occupation"], d["status"], d["income"] / 100, d["amount"] / 100)
    return {"risk": level, "riskVotes": votes}


def refresh_loan_risk(loan_id):
    """Re-scores a saved loan from its payment history and stores the result. The caller commits. -> (level, votes)"""
    loan = loan_model.get(loan_id)
    level, votes = assess_loan(loan, loan_model.payment_times(loan_id))
    loan_model.set_risk(loan_id, level, json.dumps(votes))
    return level, votes


def saved_prediction(loan_id):
    """The risk stored with a loan -> {"risk", "riskVotes"} (None if it was never scored)."""
    found = loan_model.risk_of(loan_id)
    if not found or not found[0]:
        return None
    return {"risk": found[0], "riskVotes": json.loads(found[1]) if found[1] else None}
