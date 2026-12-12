"""Load ml/model/loan_model.joblib and score a borrower.

load() returns None (never raises) if the model file is missing, damaged, built for different features, or scikit-learn is
not installed; the backend then falls back to the rule forest. Only load model files you trust: joblib files are pickles.

    python -m ml.predict --age 35 --occupation employee --status high --income 200000 --amount 20000
"""
import argparse, json, logging, os
from pathlib import Path

from .preprocessing import FEATURES, LEVELS, vector

log = logging.getLogger(__name__)
DEFAULT_PATH = Path(os.environ.get("RISK_MODEL_PATH", Path(__file__).resolve().parent / "model" / "loan_model.joblib"))
_cache = {}


class RiskModel:
    """A trained scikit-learn forest plus the metadata saved with it."""

    def __init__(self, bundle):
        self.estimator = bundle["estimator"]
        self.features = list(bundle["features"])
        self.classes = [int(c) for c in self.estimator.classes_]
        self.meta = bundle.get("meta", {})
        if self.features != list(FEATURES):
            raise ValueError("model was trained on different features; retrain with python -m ml.train")
        if hasattr(self.estimator, "n_jobs"):
            self.estimator.n_jobs = 1                    # one row at a time: threads would only add overhead

    def proba(self, x):
        import numpy as np
        if len(x) != len(self.features):
            raise ValueError("feature count does not match the model")
        return self.estimator.predict_proba(np.asarray([x], dtype=float))[0].tolist()

    def predict(self, x):
        """-> (level name, {level name: probability}). A tie goes to the higher risk, as in the rule forest."""
        p = self.proba(x)
        best = max(range(len(p)), key=lambda i: (round(p[i], 9), self.classes[i]))
        return LEVELS[self.classes[best]], {LEVELS[c]: round(p[i], 3) for i, c in enumerate(self.classes)}


def load(path=None):
    path = Path(path or DEFAULT_PATH)
    if path not in _cache:
        try:
            import joblib
            _cache[path] = RiskModel(joblib.load(path))
        except Exception as e:                          # missing file, bad pickle, no scikit-learn, wrong features ...
            log.warning("Risk model not loaded (%s: %s); rule forest will be used", type(e).__name__, e)
            _cache[path] = None
    return _cache[path]


def predict(age, occupation, status, income, amount, paid_pct=None, months_between=None, path=None):
    """Convenience wrapper. -> (level, probabilities), or None if no model is available."""
    model = load(path)
    if model is None:
        return None
    return model.predict(vector(age, occupation, status, income, amount, paid_pct, months_between))


def main():
    ap = argparse.ArgumentParser(description="Score one borrower with the trained model.")
    ap.add_argument("--age", type=int, required=True)
    ap.add_argument("--occupation", required=True)
    ap.add_argument("--status", required=True, help="below_middle | middle | high")
    ap.add_argument("--income", type=float, required=True, help="monthly income, rupees")
    ap.add_argument("--amount", type=float, required=True, help="loan amount, rupees")
    ap.add_argument("--paid-pct", type=float)
    ap.add_argument("--months-between", type=float)
    ap.add_argument("--model", help="path to a .joblib file (default: ml/model/loan_model.joblib)")
    a = ap.parse_args()
    result = predict(a.age, a.occupation, a.status, a.income, a.amount, a.paid_pct, a.months_between, a.model)
    if result is None:
        raise SystemExit("No model available. Train one first: python -m ml.train")
    level, probs = result
    print(json.dumps({"risk": level, "probabilities": probs}, indent=2))


if __name__ == "__main__":
    main()
