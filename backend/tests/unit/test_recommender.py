"""The recommender: the CF model finds real patterns, and the trip-fit rules rank sensibly (no database)."""
from __future__ import annotations

import random
from datetime import datetime, timedelta

import pytest

from app.ml.recommender import Interaction, evaluate, fit, raw_scores, trip_weight
from app.services.recommendations import TripNeeds, fit_score

T0 = datetime(2026, 1, 1)


def planted(customers: int = 400, seed: int = 7) -> list[Interaction]:
    """Customers in 4 taste groups, each renting mostly from its own 10 of 40 cars."""
    rnd = random.Random(seed)
    rows = []
    for c in range(customers):
        group = c % 4
        for t in range(6):
            v = group * 10 + rnd.randrange(10) if rnd.random() < 0.9 else rnd.randrange(40)
            rows.append(Interaction(c, v, T0 + timedelta(days=t), rnd.choice([4, 5])))
    return rows


def test_model_beats_baselines_when_tastes_exist() -> None:
    m = evaluate(planted())
    assert m["customers_tested"] == 400
    assert m["random_hit_rate"] == pytest.approx(0.25)  # 10 of 40 cars
    # a group's 10 cars hold ~90 % of its trips, so the model should find the hidden car most times
    assert m["hit_rate"] > 0.7
    assert m["hit_rate"] > m["popularity_hit_rate"] + 0.3


def test_model_is_no_better_than_chance_on_random_data() -> None:
    rnd = random.Random(1)
    rows = [Interaction(c, rnd.randrange(40), T0 + timedelta(days=t)) for c in range(400) for t in range(6)]
    m = evaluate(rows)
    assert abs(m["hit_rate"] - m["random_hit_rate"]) < 0.1


def test_scores_follow_similar_cars() -> None:
    model = fit(planted())
    scores = raw_scores(model, [(3, 1.0), (5, 1.0)])  # history in group 0 (cars 0-9)
    best = int(max(range(40), key=lambda i: scores[i]))
    assert model.vehicle_ids[best] < 10


def test_liked_trips_count_more() -> None:
    assert trip_weight(5) > trip_weight(None) > trip_weight(1)


def test_fit_puts_suitcases_in_a_big_boot() -> None:
    family = TripNeeds(people=5, luggage="heavy", budget=None)
    suv, *_ = fit_score("SUV", 7, family, km_per_day=225, price=30000)
    sedan, _, sedan_warn = fit_score("Sedan", 5, family, km_per_day=225, price=20000)
    hatch, _, hatch_warn = fit_score("Hatchback", 5, family, km_per_day=225, price=17000)
    assert suv > sedan > hatch
    assert "Small boot: suitcases may not fit" in hatch_warn and sedan_warn


def test_fit_for_a_solo_city_hop() -> None:
    solo = TripNeeds(people=1, luggage="none", budget=1000)
    scooter, reasons, warnings = fit_score("Two-Wheeler", 2, solo, km_per_day=40, price=700)
    suv, _, suv_warn = fit_score("SUV", 7, solo, km_per_day=40, price=2500)
    assert scooter > suv
    assert "Easy to park on short city hops" in reasons and "₹300 under your budget" in reasons and not warnings
    assert "₹1,500 over your budget" in suv_warn
