"""Run:  python -m unittest backend.tests.test_risk_model -v"""
import tempfile, unittest
from pathlib import Path
from unittest import mock

import joblib

from backend.services import prediction_service as risk_service
from ml import predict as risk_model
from ml.preprocessing import FEATURES, LEVELS, read_rows, vector

CASE = (35, "employee", "high", 200_000, 20_000)           # clearly low risk
BAD = (40, "unemployed", "below_middle", 0, 900_000)       # clearly high risk


class RiskModel(unittest.TestCase):
    def test_shipped_model_loads_and_probabilities_sum_to_one(self):
        m = risk_model.load()
        self.assertIsNotNone(m)
        self.assertEqual(m.features, list(FEATURES))
        level, probs = m.predict(vector(*CASE))
        self.assertIn(level, LEVELS)
        self.assertAlmostEqual(sum(probs.values()), 1.0, places=2)

    def test_predict_wrapper_matches_the_model(self):
        level, probs = risk_model.predict(*CASE)
        self.assertEqual((level, probs), risk_model.load().predict(vector(*CASE)))

    def test_clear_cases_are_decided_by_the_model(self):
        level, votes = risk_service.assess(*CASE)
        self.assertEqual((level, votes["decidedBy"]), ("LOW", "model"))
        self.assertEqual(risk_service.assess(*BAD)[0], "HIGH")

    def test_unsure_model_hands_over_to_the_rules(self):
        with mock.patch.object(risk_service, "MIN_CONFIDENCE", 1.01):
            level, votes = risk_service.assess(*CASE)
        self.assertEqual(votes["decidedBy"], "rules")
        self.assertEqual(level, risk_service.assess_rules(*CASE)[0])

    def test_missing_or_broken_model_falls_back_to_rules(self):
        d = Path(tempfile.mkdtemp())
        (d / "bad.joblib").write_bytes(b"this is not a joblib file")
        joblib.dump({"features": [], "estimator": None}, d / "empty.joblib")
        joblib.dump({"features": ["age"], "estimator": object()}, d / "wrong_features.joblib")
        for path in (d / "nope.joblib", d / "bad.joblib", d / "empty.joblib", d / "wrong_features.joblib"):
            risk_model._cache.clear()
            with mock.patch.object(risk_model, "DEFAULT_PATH", path):
                level, votes = risk_service.assess(*CASE)
            self.assertEqual((level, votes["decidedBy"], votes["model"]), (risk_service.assess_rules(*CASE)[0], "rules", None))
        risk_model._cache.clear()

    def test_model_exception_never_blocks_a_loan(self):
        with mock.patch.object(risk_model.RiskModel, "predict", side_effect=RuntimeError("boom")):
            self.assertEqual(risk_service.assess(*CASE)[1]["decidedBy"], "rules")

    def test_payment_history_changes_the_features(self):
        self.assertEqual(vector(*CASE)[5], 0.0)
        self.assertEqual(vector(*CASE, 50, 2)[5], 1.0)

    def test_shipped_dataset_is_valid(self):
        rows = read_rows()
        self.assertGreater(len(rows), 1000)
        self.assertTrue(all(0 <= r["risk"] < len(LEVELS) for r in rows))

    def test_bad_dataset_row_is_reported_with_its_line(self):
        f = Path(tempfile.mkdtemp()) / "bad.csv"
        f.write_text("age,occupation,status,income,amount,paid_pct,months_between,risk\n30,astronaut,high,1,1,,,1\n")
        with self.assertRaisesRegex(ValueError, "line 2.*astronaut"):
            read_rows(f)


if __name__ == "__main__":
    unittest.main()
