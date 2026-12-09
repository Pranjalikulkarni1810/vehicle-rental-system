"""Collaborative-filtering recommender for the customer "Picked for you" page.

Item-based collaborative filtering ("customers who rented this car also rented ..."):

* rows = customers, columns = vehicles; a cell adds up the customer's completed trips in that
  vehicle, each weighted by the car score they gave (5 stars counts more than 1 star);
* every vehicle column is scaled to length 1 and the vehicle-vehicle cosine similarity is
  S = Xᵀ X (diagonal set to 0);
* a customer's score for vehicle j is  Σ_i history_i × S[i, j]  over the vehicles i in their history.

The model is checked by "leave the last trip out": for every customer with 3+ trips we hide the
latest trip, train on the rest and see whether the hidden car is in their top 10 (hit rate @ 10).
It is compared with two baselines: the 10 most popular cars, and 10 random cars (10 / number of cars).

The team dataset is synthetic and customers pick cars at random, so on it the model is only a
little better than the baselines. ``tests/unit/test_recommender.py`` shows that the same code finds
real patterns when the data has them.

Train with ``python -m app.ml.recommender`` (the seed scripts do this after ``app.ml.train``).
Without a trained model ``taste_scores`` falls back to popularity, so the page always works.
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import numpy as np

from app.db import mysql
from app.ml import registry

NAME = "recommender"
TOP_K = 10
MIN_TRIPS_TO_TEST = 3
# a trip counts more when the customer liked the car
SCORE_WEIGHT = {1: 0.2, 2: 0.4, 3: 0.8, 4: 1.1, 5: 1.3}
UNRATED_WEIGHT = 1.0


def trip_weight(car_score: int | None) -> float:
    return UNRATED_WEIGHT if car_score is None else SCORE_WEIGHT.get(int(car_score), UNRATED_WEIGHT)


@dataclass(frozen=True)
class Interaction:
    customer_id: int
    vehicle_id: int
    start: datetime
    car_score: int | None = None

    @property
    def weight(self) -> float:
        return trip_weight(self.car_score)


@dataclass
class RecModel:
    vehicle_ids: list[int]
    similarity: np.ndarray       # vehicles x vehicles, float32, zero diagonal
    popularity: np.ndarray       # weighted trips per vehicle

    def index(self) -> dict[int, int]:
        return {v: i for i, v in enumerate(self.vehicle_ids)}


def fit(rows: Sequence[Interaction]) -> RecModel:
    if not rows:
        raise registry.NotEnoughData("No completed trips to learn from.")
    vids = sorted({r.vehicle_id for r in rows})
    cids = sorted({r.customer_id for r in rows})
    vix = {v: i for i, v in enumerate(vids)}
    cix = {c: i for i, c in enumerate(cids)}
    m = np.zeros((len(cids), len(vids)), dtype=np.float32)
    for r in rows:
        m[cix[r.customer_id], vix[r.vehicle_id]] += r.weight
    x = m / np.maximum(np.linalg.norm(m, axis=0, keepdims=True), 1e-9)
    sim = (x.T @ x).astype(np.float32)
    np.fill_diagonal(sim, 0.0)
    return RecModel(vehicle_ids=vids, similarity=sim, popularity=m.sum(axis=0))


def raw_scores(model: RecModel, history: Iterable[tuple[int, float]]) -> np.ndarray:
    """Score of every vehicle in the model for one customer's history [(vehicle_id, weight)]."""
    vix = model.index()
    u = np.zeros(len(model.vehicle_ids), dtype=np.float32)
    for v, w in history:
        if v in vix:
            u[vix[v]] += w
    return u @ model.similarity


def evaluate(rows: Sequence[Interaction], k: int = TOP_K) -> dict[str, Any]:
    """Leave-last-out hit rate @ k for the model and the two baselines."""
    by: dict[int, list[Interaction]] = defaultdict(list)
    for r in sorted(rows, key=lambda r: (r.start, r.vehicle_id)):
        by[r.customer_id].append(r)
    train: list[Interaction] = []
    tests: list[tuple[list[Interaction], Interaction]] = []
    for rs in by.values():
        if len(rs) >= MIN_TRIPS_TO_TEST:
            tests.append((rs[:-1], rs[-1]))
            train += rs[:-1]
        else:
            train += rs
    if not tests:
        raise registry.NotEnoughData(f"No customer has {MIN_TRIPS_TO_TEST}+ trips to test on.")
    model = fit(train)
    vix = model.index()
    top_pop = set(np.argsort(-model.popularity, kind="stable")[:k].tolist())
    hits_model = hits_pop = 0
    for past, last in tests:
        target = vix.get(last.vehicle_id)
        if target is None:
            continue
        scores = raw_scores(model, ((r.vehicle_id, r.weight) for r in past))
        # ties (e.g. all zero) are broken by popularity, as in taste_scores
        order = np.lexsort((-model.popularity, -scores))
        hits_model += int(target in set(order[:k].tolist()))
        hits_pop += int(target in top_pop)
    n = len(tests)
    return {
        "k": k, "customers_tested": n,
        "hit_rate": round(hits_model / n, 4),
        "popularity_hit_rate": round(hits_pop / n, 4),
        "random_hit_rate": round(min(1.0, k / len(model.vehicle_ids)), 4),
    }


def load_interactions() -> list[Interaction]:
    rows = mysql.fetch_all(
        "SELECT b.Customer_ID, b.Vehicle_ID, b.Start_Date, r.Car_Score FROM Booking b "
        "JOIN Trip t ON t.Booking_ID = b.Booking_ID LEFT JOIN Rating r ON r.Trip_ID = t.Trip_ID "
        "WHERE b.Status = 'Completed'")
    return [Interaction(int(r["Customer_ID"]), int(r["Vehicle_ID"]), r["Start_Date"],
                        int(r["Car_Score"]) if r["Car_Score"] is not None else None) for r in rows]


def train() -> dict[str, Any]:
    started = datetime.now(timezone.utc)
    rows = load_interactions()
    metrics = evaluate(rows)
    model = fit(rows)  # the saved model uses every trip
    metrics.update({"customers": len({r.customer_id for r in rows}), "vehicles": len(model.vehicle_ids),
                    "trips": len(rows)})
    params = {"k": TOP_K, "weights": {str(k): w for k, w in SCORE_WEIGHT.items()}}  # Mongo needs string keys
    return registry.save(NAME, model, metrics, rows_used=len(rows), params=params, started_at=started,
                         notes="item-based collaborative filtering")


def info() -> dict[str, Any]:
    """What the page shows under "How this works"."""
    latest = registry.latest_info(NAME)
    model = registry.load(NAME)
    if latest is None or model is None:
        return {"available": False}
    return {"available": True, "version": latest["version"], "trained_at": latest["trained_at"],
            "metrics": latest["metrics"]}


def taste_scores(history: Sequence[tuple[int, float]], vehicle_ids: Sequence[int]) -> tuple[dict[int, float], str]:
    """0..1 score per candidate vehicle (rank among the candidates) and how it was made.

    "model": collaborative filtering on the customer's history; "popularity": no model or no history.
    """
    model: RecModel | None = registry.load(NAME)
    if not vehicle_ids:
        return {}, "popularity"
    source = "model" if model is not None and history else "popularity"
    if model is not None:
        vix = model.index()
        cf = raw_scores(model, history) if history else np.zeros(len(model.vehicle_ids), dtype=np.float32)
        pairs = [(float(cf[vix[v]]) if v in vix else 0.0, float(model.popularity[vix[v]]) if v in vix else 0.0, v)
                 for v in vehicle_ids]
    else:
        pop = popularity_from_db(vehicle_ids)
        pairs = [(0.0, pop.get(v, 0.0), v) for v in vehicle_ids]
    ordered = sorted(pairs, key=lambda p: (-p[0], -p[1], p[2]))
    n = len(ordered)
    return {v: (1.0 if n == 1 else 1 - i / (n - 1)) for i, (_, _, v) in enumerate(ordered)}, source


def popularity_from_db(vehicle_ids: Sequence[int]) -> dict[int, float]:
    if not vehicle_ids:
        return {}
    wanted = set(vehicle_ids)
    rows = mysql.fetch_all("SELECT Vehicle_ID, COUNT(*) AS n FROM Booking WHERE Status = 'Completed' GROUP BY Vehicle_ID")
    return {int(r["Vehicle_ID"]): float(r["n"]) for r in rows if int(r["Vehicle_ID"]) in wanted}


def main() -> None:
    argparse.ArgumentParser(description="Train the vehicle recommender").parse_args()
    # import the module by name so the saved model refers to app.ml.recommender.RecModel, not __main__
    from app.ml import recommender as module

    out = module.train()
    print(json.dumps({"model": NAME, "version": out["version"], "metrics": out["metrics"]}, indent=2))


if __name__ == "__main__":
    main()
