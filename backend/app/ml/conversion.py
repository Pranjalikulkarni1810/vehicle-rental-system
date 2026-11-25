"""Model 3: probability that a customer books at a given price.

Logistic regression on the stored quote events. The pricing engine asks it
"if we show this price ratio, how likely is a booking?" for each candidate
demand multiplier and keeps the one with the highest expected profit.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import log_loss, roc_auc_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from app.ml import registry
from app.ml.data import QUOTE_FEATURES_CAT, QUOTE_FEATURES_NUM, quote_frame, time_split

NAME = "conversion"


def make_pipeline() -> Pipeline:
    pre = ColumnTransformer([
        ("num", StandardScaler(), QUOTE_FEATURES_NUM),
        ("cat", OneHotEncoder(handle_unknown="ignore"), QUOTE_FEATURES_CAT),
    ])
    return Pipeline([("pre", pre), ("clf", LogisticRegression(max_iter=1000, random_state=42))])


def calibration_table(y: np.ndarray, p: np.ndarray, bins: int = 10) -> list[dict[str, float]]:
    """Mean predicted vs observed conversion per decile of the prediction."""
    order = np.argsort(p)
    out = []
    for i, idx in enumerate(np.array_split(order, bins)):
        if len(idx):
            out.append({"decile": i + 1, "mean_predicted": round(float(p[idx].mean()), 4),
                        "observed": round(float(y[idx].mean()), 4), "n": int(len(idx))})
    return out


def train(df: pd.DataFrame | None = None) -> dict[str, Any]:
    started = datetime.now(timezone.utc)
    df = quote_frame() if df is None else df
    if df.empty or df["converted"].nunique() < 2:
        raise registry.NotEnoughData("no quote events with both outcomes (the dataset has no shown-price history); "
                                     "pricing uses the rule multiplier until customers search in the app")
    tr, te = time_split(df, "created_at")
    pipe = make_pipeline()
    feats = QUOTE_FEATURES_NUM + QUOTE_FEATURES_CAT
    pipe.fit(tr[feats], tr["converted"])
    p = pipe.predict_proba(te[feats])[:, 1]
    y = te["converted"].to_numpy()
    coefs = dict(zip(pipe.named_steps["pre"].get_feature_names_out(),
                     np.round(pipe.named_steps["clf"].coef_[0], 4).tolist(), strict=True))
    metrics = {
        "roc_auc": round(float(roc_auc_score(y, p)), 4) if len(set(y)) > 1 else None,
        "log_loss": round(float(log_loss(y, p, labels=[0, 1])), 4),
        "base_rate_test": round(float(y.mean()), 4),
        "train_rows": int(len(tr)), "test_rows": int(len(te)),
        "calibration": calibration_table(y, p),
        "coefficients": coefs,
        "split": "time-based: oldest 80% train, newest 20% test",
    }
    registry.save(NAME, pipe, metrics, len(df), params={"model": "LogisticRegression", "features": feats},
                  started_at=started)
    return metrics


def predict_many(rows: list[dict[str, Any]]) -> list[float] | None:
    """Booking probability for each feature row, or None if the model is not available."""
    pipe = registry.load(NAME)
    if pipe is None or not rows:
        return None
    frame = pd.DataFrame(rows)[QUOTE_FEATURES_NUM + QUOTE_FEATURES_CAT]
    return [float(x) for x in pipe.predict_proba(frame)[:, 1]]


def predict_book_probability(features: dict[str, Any]) -> float | None:
    out = predict_many([features])
    return None if out is None else out[0]
