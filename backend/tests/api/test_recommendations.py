"""POST /api/recommendations: ranked, explained, bookable picks; works with and without a trained model."""
from __future__ import annotations

import shutil
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.ml import recommender, registry
from tests.helpers import CUSTOMER_PASSWORD, Seeded, db_now, insert_booking

client = TestClient(app)


@pytest.fixture(autouse=True)
def no_saved_recommender() -> Iterator[None]:
    """Each test starts and ends without a trained recommender."""
    def clear() -> None:
        shutil.rmtree(registry.models_dir() / recommender.NAME, ignore_errors=True)
        registry.clear_cache()
    clear()
    yield
    clear()


def login() -> dict[str, str]:
    r = client.post("/api/auth/login", json={"email": "asha@test.in", "password": CUSTOMER_PASSWORD})
    return {"Authorization": f"Bearer {r.json()['token']}"}


def body(db: Seeded, **kw: Any) -> dict[str, Any]:
    start = db_now().replace(hour=4, minute=0, second=0, microsecond=0) + timedelta(days=2)
    out = {"pickup_branch_id": db.branch_a, "start": start.isoformat() + "Z",
           "end": (start + timedelta(days=1)).isoformat() + "Z", "est_km": 40, "people": 1, "luggage": "none"}
    out.update(kw)
    return out


def test_needs_a_customer(db: Seeded) -> None:
    assert client.post("/api/recommendations", json=body(db)).status_code == 401


def test_ranked_and_explained_without_a_model(db: Seeded) -> None:
    r = client.post("/api/recommendations", headers=login(), json=body(db, budget=5000))
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["model"] == {"available": False} and d["taste_source"] == "popularity"
    matches = [p["match"] for p in d["results"]]
    assert matches == sorted(matches, reverse=True) and all(0 <= m <= 100 for m in matches)
    assert {p["vehicle"]["type"] for p in d["results"]} == {"Sedan", "Two-Wheeler"}  # the cars at branch A
    assert d["results"][0]["vehicle"]["type"] == "Two-Wheeler"  # solo, no bags, 40 km in the city
    for p in d["results"]:
        assert p["reasons"] and p["quote_ref"]
    # the pick is a real quote: it can be opened on the booking page
    assert client.get(f"/api/quotes/{d['results'][0]['quote_ref']}", headers=login()).status_code == 200


def test_people_filter_and_heavy_luggage_warning(db: Seeded) -> None:
    d = client.post("/api/recommendations", headers=login(), json=body(db, people=4, luggage="heavy")).json()
    assert [p["vehicle"]["type"] for p in d["results"]] == ["Sedan", "Sedan"]  # the scooter has 2 seats
    assert all("Small boot: suitcases may not fit" in p["warnings"] for p in d["results"])


def test_uses_the_trained_model(db: Seeded) -> None:
    past = db_now() - timedelta(days=60)
    for i in range(3):
        insert_booking(db.customer, db.sedan1, db.branch_a, db.branch_a, past + timedelta(days=i * 3),
                       past + timedelta(days=i * 3 + 1), status="Completed")
    insert_booking(db.customer2, db.sedan1, db.branch_a, db.branch_a, past + timedelta(days=20),
                   past + timedelta(days=21), status="Completed")
    insert_booking(db.customer2, db.scooter, db.branch_a, db.branch_a, past + timedelta(days=23),
                   past + timedelta(days=24), status="Completed")
    info = recommender.train()
    assert info["metrics"]["trips"] == 5 and info["metrics"]["customers_tested"] == 1
    d = client.post("/api/recommendations", headers=login(), json=body(db)).json()
    assert d["taste_source"] == "model" and d["model"]["available"] is True
    assert d["profile"] == {"trips": 3, "favourite_type": "Sedan", "types": {"Sedan": 3}}


def test_budget_is_a_hard_line(db: Seeded) -> None:
    """Regression: a car far over the budget was shown as the best match."""
    d = client.post("/api/recommendations", headers=login(), json=body(db, people=1, est_km=300)).json()
    prices = sorted(p["price"] for p in d["results"])
    assert len(prices) >= 2
    budget = prices[0]  # only the cheapest car fits
    d = client.post("/api/recommendations", headers=login(), json=body(db, people=1, est_km=300, budget=budget)).json()
    assert d["within_budget"] >= 1
    first = d["results"][0]
    assert first["price"] <= budget and not first.get("over_budget")
    seen_over = False
    for p in d["results"]:  # every car within budget comes before every car over it
        if p["price"] > budget:
            seen_over = True
            assert p["over_budget"] and f"₹{p['price'] - budget:,.0f} over your budget" in p["warnings"]
        else:
            assert not seen_over
    # a budget nothing meets: list the cheapest first, all flagged
    d = client.post("/api/recommendations", headers=login(), json=body(db, people=1, est_km=300, budget=1)).json()
    assert d["within_budget"] == 0 and all(p["over_budget"] for p in d["results"])
    assert [p["price"] for p in d["results"]] == sorted(p["price"] for p in d["results"])
