"""Model quality metrics.

    python -m ml.evaluation                      # hold-out split of ml/dataset/loan_data.csv (rows the model never trained on)
    python -m ml.evaluation --csv new.csv --all  # every row of a separate labelled CSV
"""
import argparse, json
from pathlib import Path

from .preprocessing import DATASET_PATH, LEVELS, load_dataset, split


def evaluate(estimator, X, y):
    """-> dict: accuracy, within_one_level (off by at most one risk level), macro_f1, confusion matrix, per-class scores."""
    import numpy as np
    from sklearn.metrics import accuracy_score, classification_report, confusion_matrix, f1_score
    pred = estimator.predict(X)
    labels = sorted(set(int(v) for v in y) | set(int(v) for v in pred))
    names = [LEVELS[i] for i in labels]
    report = classification_report(y, pred, labels=labels, target_names=names, output_dict=True, zero_division=0)
    return {
        "rows": int(len(y)),
        "accuracy": round(float(accuracy_score(y, pred)), 4),
        "within_one_level": round(float(np.mean(np.abs(pred - y) <= 1)), 4),
        "macro_f1": round(float(f1_score(y, pred, labels=labels, average="macro", zero_division=0)), 4),
        "labels": names,
        "confusion_matrix": confusion_matrix(y, pred, labels=labels).tolist(),   # rows = true level, columns = predicted
        "per_class": {n: {k: round(float(report[n][k]), 4) for k in ("precision", "recall", "f1-score")}
                         | {"support": int(report[n]["support"])} for n in names},
    }


def format_report(m):
    w = max(len(n) for n in m["labels"]) + 2
    lines = [f"rows {m['rows']}   accuracy {m['accuracy']:.1%}   within one level {m['within_one_level']:.1%}   macro-F1 {m['macro_f1']:.3f}",
             "", f"{'':{w}}precision  recall     f1  support"]
    for n, s in m["per_class"].items():
        lines.append(f"{n:{w}}{s['precision']:9.3f}{s['recall']:8.3f}{s['f1-score']:7.3f}{s['support']:9d}")
    lines += ["", "confusion matrix (rows = true, columns = predicted)", " " * w + "".join(f"{n[:9]:>10}" for n in m["labels"])]
    for n, row in zip(m["labels"], m["confusion_matrix"]):
        lines.append(f"{n:{w}}" + "".join(f"{v:10d}" for v in row))
    return "\n".join(lines)


def main():
    from . import predict
    ap = argparse.ArgumentParser(description="Evaluate the saved model.")
    ap.add_argument("--csv", default=str(DATASET_PATH))
    ap.add_argument("--model", help="path to a .joblib file (default: ml/model/loan_model.joblib)")
    ap.add_argument("--all", action="store_true", help="use every row (for a CSV the model was not trained on)")
    ap.add_argument("--json", action="store_true", help="print JSON instead of a table")
    a = ap.parse_args()
    model = predict.load(a.model)
    if model is None:
        raise SystemExit("No model available. Train one first: python -m ml.train")
    X, y = load_dataset(a.csv)
    if not a.all:
        _, X, _, y = split(X, y)
    m = evaluate(model.estimator, X, y)
    print(json.dumps(m, indent=2) if a.json else format_report(m))


if __name__ == "__main__":
    main()
