"""Train the Fintrack risk model and save it to ml/model/loan_model.joblib.

    pip install -r backend/requirements.txt                 (scikit-learn is part of the normal requirements)
    python -m ml.train                                      # train on ml/dataset/loan_data.csv
    python -m ml.train --csv loans.csv                      # train on your own labelled loans
    python -m ml.train --generate                           # rebuild the bootstrap CSV first, then train

BOOTSTRAP DATASET: there is no history of real repayments yet, so the shipped loan_data.csv holds generated borrowers whose
labels come from the hand-written rule forest (backend/services/fintrack_forest.py). The model learns those rules AND fills
the gaps the rules leave open (age 19, 25, 65+, income over 1 lakh ...). It is not smarter than the rules about who really
defaults. Once you have real outcomes, export them to a CSV and retrain with --csv; nothing else changes.

CSV columns: age, occupation, status (below_middle|middle|high), income, amount (rupees), paid_pct, months_between
(the last two may be empty), risk (0 NO, 1 LOW, 2 MEDIUM, 3 MEDIUM_HIGH, 4 HIGH).
"""
import argparse, csv, json, random
from pathlib import Path

from .preprocessing import CSV_COLUMNS, DATASET_PATH, LEVEL_TO_INT, OCCUPATIONS, SEED, STATUS_ORDER, load_dataset, split
from .predict import DEFAULT_PATH as MODEL_PATH


def generate_bootstrap_csv(path, n=30000, seed=SEED):
    """Write n generated borrowers, labelled by the backend's rule forest. (The only place ml/ touches backend/.)"""
    from backend.services import risk_service
    rng = random.Random(seed)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(CSV_COLUMNS)
        for _ in range(n):
            age = rng.choice([rng.randint(18, 30), rng.randint(18, 70), rng.randint(18, 100)])
            occ, status = rng.choice(OCCUPATIONS), rng.choice(list(STATUS_ORDER))
            income = int(min(rng.lognormvariate(10.4, 0.9), 400_000))
            amount = int(min(max(rng.lognormvariate(11.5, 1.1), 1_000), 3_000_000))
            hist = rng.random() < 0.5
            paid, gap = (round(rng.uniform(0, 100), 2), round(rng.uniform(0.2, 24), 2)) if hist else (None, None)
            level, _ = risk_service.assess_rules(age, occ, status, income, amount, paid, gap)
            w.writerow([age, occ, status, income, amount, "" if paid is None else paid, "" if gap is None else gap,
                        LEVEL_TO_INT[level]])
    return path


def main():
    ap = argparse.ArgumentParser(description="Train the Fintrack risk model.")
    ap.add_argument("--csv", default=str(DATASET_PATH))
    ap.add_argument("--generate", action="store_true", help="rebuild the bootstrap CSV (rule-forest labels) before training")
    ap.add_argument("--rows", type=int, default=30000, help="rows for --generate")
    ap.add_argument("--trees", type=int, default=40)
    ap.add_argument("--depth", type=int, default=10)
    ap.add_argument("--out", default=str(MODEL_PATH))
    a = ap.parse_args()

    import joblib, sklearn
    from sklearn.ensemble import RandomForestClassifier
    from .evaluation import evaluate, format_report

    if a.generate:
        print("generated", generate_bootstrap_csv(a.csv, a.rows), f"({a.rows} rows)")
    X, y = load_dataset(a.csv)
    Xtr, Xte, ytr, yte = split(X, y)
    rf = RandomForestClassifier(n_estimators=a.trees, max_depth=a.depth, min_samples_leaf=5,
                                random_state=SEED, n_jobs=-1).fit(Xtr, ytr)
    rf.set_params(n_jobs=1)                                  # serving scores one row at a time
    metrics = evaluate(rf, Xte, yte)

    from .preprocessing import FEATURES
    bundle = {"estimator": rf, "features": list(FEATURES), "sklearn_version": sklearn.__version__,
              "meta": {"source": f"csv:{Path(a.csv).name}", "rows": int(len(y)), "trees": a.trees, "depth": a.depth,
                       "holdout": metrics}}
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(bundle, out, compress=3)
    print(format_report(metrics))
    print("\nsaved", out, f"({out.stat().st_size // 1024} KB), scikit-learn {sklearn.__version__}")


if __name__ == "__main__":
    main()
