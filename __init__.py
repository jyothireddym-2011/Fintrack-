"""Fintrack loan-risk ML package: preprocessing, training, evaluation and prediction.

    python -m ml.train        # train on ml/dataset/loan_data.csv -> ml/model/loan_model.joblib
    python -m ml.evaluation   # metrics on the held-out split
    python -m ml.predict ...  # score one borrower from the command line

The backend only imports ml.predict and ml.preprocessing (both work without scikit-learn installed).
"""
