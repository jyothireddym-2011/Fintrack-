"""Risk scoring: rule forest, trained model runner, features, fallback behaviour and the training script."""
import json
from pathlib import Path
from unittest import mock

import pytest

from backend.services import risk_service
from backend.services.ml import fintrack_forest as F, risk_model
from backend.services.ml.features import FEATURES, OCCUPATIONS, STATUS_ORDER, vector
from backend.models.entities import Loan

CLEAR_LOW = (35, "employee", "high", 200_000, 20_000)
CLEAR_HIGH = (40, "unemployed", "below_middle", 0, 900_000)


@pytest.fixture(autouse=True)
def fresh_model_cache():
    risk_model._cache.clear()
    yield
    risk_model._cache.clear()


# ---------- rule forest ------------------------------------------------------------------------------------------
@pytest.mark.parametrize("status,amount,expected", [
    ("below_middle", 50_000, F.Risk.LOW), ("below_middle", 200_000, F.Risk.MEDIUM), ("below_middle", 200_001, F.Risk.HIGH),
    ("middle", 100_000, F.Risk.LOW), ("middle", 299_999, F.Risk.MEDIUM), ("middle", 300_000, F.Risk.HIGH),
    ("high", 300_000, F.Risk.LOW), ("high", 900_000, F.Risk.MEDIUM), ("high", 900_001, F.Risk.HIGH)])
def test_status_tree(status, amount, expected):
    assert F.status_tree(status, amount) == expected


def test_status_tree_rejects_unknown_status():
    with pytest.raises(ValueError):
        F.status_tree("royal", 1)


@pytest.mark.parametrize("income,amount,expected", [
    (20_000, 200_000, F.Risk.LOW), (20_000, 400_000, F.Risk.MEDIUM), (20_000, 400_001, F.Risk.HIGH),
    (50_000, 300_000, F.Risk.LOW), (50_000, 500_000, F.Risk.MEDIUM), (50_000, 500_001, F.Risk.HIGH),
    (100_000, 500_000, F.Risk.LOW), (100_000, 799_999, F.Risk.MEDIUM), (100_000, 800_000, F.Risk.HIGH),
    (100_001, 1, None)])
def test_income_tree(income, amount, expected):
    assert F.income_tree(income, amount) == expected


@pytest.mark.parametrize("age,occ,amount,expected", [
    (15, "worker", 1, F.Risk.HIGH), (17, "student", 1, F.Risk.HIGH), (17, "worker", 10_000, F.Risk.MEDIUM),
    (18, "employee", 10_001, F.Risk.MEDIUM_HIGH),
    (22, "worker", 300_000, F.Risk.NO), (22, "worker", 399_999, F.Risk.MEDIUM), (22, "worker", 400_000, F.Risk.HIGH),
    (22, "student_working", 100_000, F.Risk.LOW), (22, "student_working", 249_999, F.Risk.MEDIUM),
    (22, "student_working", 250_000, F.Risk.HIGH), (22, "student", 1, F.Risk.HIGH), (22, "employee", 1, None),
    (40, "employee", 700_000, F.Risk.LOW), (40, "employee", 700_001, F.Risk.HIGH),
    (40, "self_employed", 100_000, F.Risk.LOW), (40, "self_employed", 500_000, None), (40, "self_employed", 1_000_001, F.Risk.HIGH),
    (40, "unemployed", 1, F.Risk.HIGH),
    (19, "employee", 1, None), (25, "employee", 1, None), (70, "employee", 1, None)])
def test_age_tree(age, occ, amount, expected):
    assert F.age_tree(age, amount, occ) == expected


@pytest.mark.parametrize("pct,gap,expected", [
    (25, 1, F.Risk.LOW), (25, 5, F.Risk.MEDIUM), (25, 6, F.Risk.HIGH),
    (50, 1, F.Risk.NO), (50, 12, F.Risk.MEDIUM), (50, 13, F.Risk.HIGH),
    (70, 6, F.Risk.LOW), (70, 15, F.Risk.MEDIUM), (70, 16, F.Risk.HIGH),
    (30, 1, F.Risk.LOW), (60, 1, F.Risk.NO)])                 # nearest of 25 / 50 / 70 is used
def test_frequency_tree(pct, gap, expected):
    assert F.frequency_tree(pct, gap) == expected


def test_forest_majority_and_tie_goes_to_higher_risk():
    final, votes = F.predict(dict(age=30, occupation="employee", status="middle", income=50_000, amount=250_000,
                                  paid_pct=50, months_between=1))
    assert set(votes) == {"frequency", "age", "status", "income"}
    assert isinstance(final, F.Risk)
    # LOW vs HIGH tie (two votes each) -> HIGH
    with mock.patch.object(F, "frequency_tree", return_value=F.Risk.HIGH), \
            mock.patch.object(F, "age_tree", return_value=F.Risk.HIGH), \
            mock.patch.object(F, "status_tree", return_value=F.Risk.LOW), \
            mock.patch.object(F, "income_tree", return_value=F.Risk.LOW):
        assert F.predict(dict(age=1, occupation="x", status="x", income=1, amount=1, paid_pct=1, months_between=1))[0] == F.Risk.HIGH


# ---------- features ---------------------------------------------------------------------------------------------
def test_vector_matches_feature_names():
    assert len(vector(*CLEAR_LOW)) == len(FEATURES)
    assert len(FEATURES) == 8 + len(OCCUPATIONS)


def test_vector_history_flag_and_clamping():
    assert vector(*CLEAR_LOW)[5] == 0.0
    v = vector(*CLEAR_LOW, 150, 2)
    assert v[5] == 1.0 and v[6] == 100.0 and v[7] == 2
    assert vector(*CLEAR_LOW, -5, 2)[6] == 0.0


def test_vector_one_hot_occupation_and_status():
    v = vector(30, "student", "high", 10_000, 5_000)
    names = dict(zip(FEATURES, v))
    assert names["occ_student"] == 1.0 and sum(names[f"occ_{o}"] for o in OCCUPATIONS) == 1.0
    assert names["status"] == STATUS_ORDER["high"]


def test_amount_to_income_never_divides_by_zero():
    assert vector(30, "worker", "middle", 0, 5_000)[3] == 5.0


# ---------- trained model runner ---------------------------------------------------------------------------------
def test_shipped_model_loads_and_probabilities_sum_to_one():
    m = risk_model.load()
    assert m is not None and m.features == list(FEATURES)
    level, probs = m.predict(vector(*CLEAR_LOW))
    assert level in risk_model.LEVELS and abs(sum(probs.values()) - 1.0) < 0.02


def test_tiny_handmade_forest_predicts_as_expected(tmp_path):
    tree = {"f": [0, -2, -2], "t": [10.0, -2.0, -2.0], "l": [1, -1, -1], "r": [2, -1, -1],
            "v": [[0.5, 0.5], [1.0, 0.0], [0.0, 1.0]]}
    path = tmp_path / "m.json"
    path.write_text(json.dumps({"features": ["x"], "classes": [1, 4], "trees": [tree], "meta": {}}))
    m = risk_model.load(path)
    assert m.predict([5]) == ("LOW", {"LOW": 1.0, "HIGH": 0.0})
    assert m.predict([50])[0] == "HIGH"
    with pytest.raises(ValueError):
        m.proba([1, 2])                                         # wrong feature count


def test_model_is_cached():
    assert risk_model.load() is risk_model.load()


@pytest.mark.parametrize("content", ["{not json", json.dumps({"features": [], "classes": [], "trees": []}), json.dumps({"nope": 1})])
def test_broken_model_files_load_as_none(tmp_path, content):
    path = tmp_path / "bad.json"
    path.write_text(content)
    assert risk_model.load(path) is None
    assert risk_model.load(tmp_path / "missing.json") is None


# ---------- risk service -----------------------------------------------------------------------------------------
def test_clear_cases_are_decided_by_the_model():
    level, votes = risk_service.assess(*CLEAR_LOW)
    assert (level, votes["decidedBy"]) == ("LOW", "model")
    assert risk_service.assess(*CLEAR_HIGH)[0] == "HIGH"


def test_votes_always_carry_the_four_rules_plus_model_info():
    _, votes = risk_service.assess(*CLEAR_LOW)
    assert {"age", "status", "income", "frequency", "model", "modelProbabilities", "decidedBy"} <= set(votes)
    assert votes["frequency"] is None                           # no payment history yet


def test_unsure_model_hands_over_to_the_rules():
    with mock.patch.object(risk_service, "MIN_CONFIDENCE", 1.01):
        level, votes = risk_service.assess(*CLEAR_LOW)
    assert votes["decidedBy"] == "rules" and level == risk_service.assess_rules(*CLEAR_LOW)[0]


@pytest.mark.parametrize("content", [None, "{not json", json.dumps({"features": [], "classes": [], "trees": []})])
def test_missing_or_broken_model_falls_back_to_rules(tmp_path, content):
    path = tmp_path / "m.json"
    if content is not None:
        path.write_text(content)
    with mock.patch.object(risk_model, "DEFAULT_PATH", path):
        level, votes = risk_service.assess(*CLEAR_LOW)
    assert (level, votes["decidedBy"], votes["model"]) == (risk_service.assess_rules(*CLEAR_LOW)[0], "rules", None)


def test_model_exception_never_blocks_a_loan():
    with mock.patch.object(risk_model.Forest, "predict", side_effect=RuntimeError("boom")):
        assert risk_service.assess(*CLEAR_LOW)[1]["decidedBy"] == "rules"


def test_frequency_tree_votes_only_with_payment_history():
    assert risk_service.assess_rules(*CLEAR_LOW)[1]["frequency"] is None
    assert risk_service.assess_rules(*CLEAR_LOW, 50, 1)[1]["frequency"] == "NO"


def test_months_between_payments():
    assert risk_service.months_between_payments(["2026-01-01T00:00:00"]) is None
    gap = risk_service.months_between_payments(["2026-01-01T00:00:00", "2026-02-01T00:00:00", "2026-03-01T00:00:00"])
    assert 0.95 < gap < 1.05


def test_assess_loan_uses_payment_history_only_when_present():
    loan = Loan(1, "b", "u", 100_000_00, 50_000_00, 50_000_00, "middle", "employee", 35, 4_500_000, "s", "h",
                "a.txt", "d", None, None, "t", "t")
    _, votes = risk_service.assess_loan(loan, [])
    assert votes["frequency"] is None
    _, votes = risk_service.assess_loan(loan, ["2026-01-01T00:00:00", "2026-02-01T00:00:00"])
    assert votes["frequency"] is not None


def test_assess_loan_with_zero_amount_does_not_crash():
    loan = Loan(1, "b", "u", 0, 0, 0, "middle", "employee", 35, 0, "s", "h", "a.txt", "d", None, None, "t", "t")
    assert risk_service.assess_loan(loan, [])[0] in risk_model.LEVELS


# ---------- training script (needs scikit-learn; skipped when it is not installed) ------------------------------
def test_training_script_writes_a_loadable_model(tmp_path):
    pytest.importorskip("sklearn")
    pytest.importorskip("numpy")
    from backend.ml_training import train
    out = tmp_path / "model.json"
    with mock.patch("sys.argv", ["train", "--rows", "600", "--trees", "5", "--depth", "5", "--out", str(out)]):
        train.main()
    model = risk_model.load(out)
    assert model is not None and len(model.trees) == 5 and model.features == list(FEATURES)
    assert json.loads(out.read_text())["meta"]["rows"] == 600


def test_training_from_csv(tmp_path):
    pytest.importorskip("sklearn")
    pd = pytest.importorskip("pandas")
    from backend.ml_training import train
    rows = [dict(age=35, occupation="employee", status="high", income=200_000, amount=20_000, paid_pct=None, months_between=None, risk=1),
            dict(age=40, occupation="unemployed", status="below_middle", income=0, amount=900_000, paid_pct=50, months_between=3, risk=4)] * 20
    csv = tmp_path / "loans.csv"
    pd.DataFrame(rows).to_csv(csv, index=False)
    out = tmp_path / "m.json"
    with mock.patch("sys.argv", ["train", "--csv", str(csv), "--trees", "3", "--out", str(out)]):
        train.main()
    assert json.loads(out.read_text())["meta"]["source"] == "csv:loans.csv"
