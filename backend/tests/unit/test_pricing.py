"""Pricing formula checked against numbers worked out by hand (no database needed)."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from app.services.pricing_core import (
    PriceInputs,
    PricePolicy,
    billing_days,
    compute,
    duration_factor,
    multiplier_grid,
    oneway_factor,
    quote,
    round_up_10,
)

# The default Policy values from db/seed_policy.sql
POL = PricePolicy(min_km_per_day=80, margin_floor=0.12, avg_speed=30, driver_charge_per_day=1200,
                  driver_extra_hour=150, max_driver_hours_per_day=10, oneway_base=0.10, oneway_per_km=0.002,
                  oneway_reloc_discount=0.92, mult_min=0.85, mult_max=1.40, mult_step=0.05,
                  driver_travel_per_km=6)
START = datetime(2026, 12, 1, 4, 30)


def sedan(**kw) -> PriceInputs:  # type: ignore[no-untyped-def]
    base = PriceInputs(per_km_price=11.0, condition="Good", age_years=3, rating_multiplier=1.0,
                       operating_cost_per_km=4.8, service_reserve_per_km=0.9, pickup=1, drop=1, road_km=0.0,
                       start=START, end=START + timedelta(days=2), est_km=120, driver_requested=False,
                       driver_monthly_salary=0.0, loyalty_rate=0.0, demand_multiplier_rule=1.0)
    return replace(base, **kw)


def test_hand_calculated_example() -> None:
    """Sedan, 2 days, 120 km, busy day (m = 1.15), returning customer (3 %).

    days         = ceil(48 h / 24 h)               = 2
    billed_km    = max(120, 80 x 2)                = 160
    base         = 11 x 160                        = 1760
    duration     = 0.97 (2-3 days)
    list_price   = 1760 x 0.97                     = 1707.20
    reference    = 1707.20 x 1.00 x 1.00 x 1.00 x 1.00 = 1707.20
    vehicle_part = 1707.20 x 1.15                  = 1963.28
    loyalty      = 0.03 x 1963.28                  = 58.8984
    before floor = 1963.28 - 58.8984               = 1904.3816
    cost         = (4.8 + 0.9) x 160               = 912
    floor        = 912 / (1 - 0.12)                = 1036.36
    final        = round up to 10 of 1904.38       = 1910
    margin       = (1910 - 912) / 1910             = 0.5225
    """
    r = compute(sedan(loyalty_rate=0.03, demand_multiplier_rule=1.15), POL, 1.15)
    b = r.breakdown
    assert b["days"] == 2 and b["billed_km"] == 160 and b["base"] == 1760
    assert b["list_price"] == pytest.approx(1707.20)
    assert b["vehicle_part"] == pytest.approx(1963.28)
    assert b["loyalty_discount"] == pytest.approx(58.90, abs=0.01)
    assert b["price_before_floor"] == pytest.approx(1904.38, abs=0.01)
    assert r.cost == 912 and b["price_floor"] == pytest.approx(1036.36, abs=0.01)
    assert r.price == 1910 and not r.floor_applied
    assert r.expected_margin == pytest.approx(0.5225, abs=1e-4)
    assert "15% higher" in r.explanation and "3% as a returning customer" in r.explanation


def test_margin_floor_applies_when_price_is_below_cost() -> None:
    """Per-km price 4 on a car that costs 4.8/km to run:
    list = 4 x 160 x 0.97 = 620.80, cost = 4.8 x 160 = 768, floor = 768 / 0.88 = 872.73 -> 880."""
    r = compute(sedan(per_km_price=4.0, operating_cost_per_km=4.0, service_reserve_per_km=0.8), POL, 1.0)
    assert r.floor_applied
    assert r.price == 880
    assert r.price >= r.cost / (1 - POL.margin_floor)
    assert "minimum price" in r.explanation


@pytest.mark.parametrize("m", [0.85, 0.9, 1.0, 1.2, 1.4])
def test_price_never_below_floor(m: float) -> None:
    for per_km in (2.0, 5.0, 11.0, 20.0):
        r = compute(sedan(per_km_price=per_km, loyalty_rate=0.12), POL, m)
        assert r.price >= r.breakdown["price_floor"] - 1e-6
        assert r.price % 10 == 0


@pytest.mark.parametrize("days,factor", [(1, 1.00), (2, 0.97), (3, 0.97), (4, 0.93), (7, 0.93), (8, 0.88), (30, 0.88)])
def test_duration_factor(days: int, factor: float) -> None:
    assert duration_factor(days) == factor


def test_billing_days_rounds_up() -> None:
    assert billing_days(START, START + timedelta(hours=3)) == 1
    assert billing_days(START, START + timedelta(hours=24)) == 1
    assert billing_days(START, START + timedelta(hours=25)) == 2


def test_one_way_factor() -> None:
    assert oneway_factor(sedan(), POL) == 1.0
    # 10 km: 1 + 0.10 + 0.002 x 10 = 1.12
    assert oneway_factor(sedan(drop=2, road_km=10), POL) == pytest.approx(1.12)
    # 100 km would be 1.30 but is capped at 1.25
    assert oneway_factor(sedan(drop=2, road_km=100), POL) == pytest.approx(1.25)
    # moving a car from a surplus to a deficit branch gets the 0.92 relocation discount
    assert oneway_factor(sedan(drop=2, road_km=10, relocation_helps=True), POL) == 0.92


def test_driver_charge_and_extra_hours() -> None:
    # 2 days, 160 billed km -> 5.3 h of driving, under 20 h -> 2 x 1200 = 2400
    assert compute(sedan(driver_requested=True, driver_monthly_salary=26000), POL, 1.0).breakdown["driver_charge"] == 2400
    # 1 day, 600 km -> 20 h, 10 h over -> 1200 + 10 x 150 = 2700
    r = compute(sedan(end=START + timedelta(hours=20), est_km=600, driver_requested=True,
                      driver_monthly_salary=26000), POL, 1.0)
    assert r.breakdown["driver_charge"] == pytest.approx(2700)
    assert r.breakdown["driver_cost"] == pytest.approx(1000)  # 26000 / 26 x 1 day


def test_one_way_adds_the_return_move_to_cost() -> None:
    # same as the planned return move: 20 km x (4.8 running + 6 driver travel)
    r = compute(sedan(drop=2, road_km=20), POL, 1.0)
    assert r.breakdown["relocation_share"] == pytest.approx(20 * (4.8 + 6))
    # the car's next booking starts 50 km from the drop branch: that is the move we pay for
    r = compute(sedan(drop=2, road_km=20, return_km=50), POL, 1.0)
    assert r.breakdown["relocation_share"] == pytest.approx(50 * (4.8 + 6))
    # ... or right at the drop branch: no move at all
    assert compute(sedan(drop=2, road_km=20, return_km=0), POL, 1.0).breakdown["relocation_share"] == 0
    # a trip that rebalances the fleet is not driven back: half the running cost, as before
    r = compute(sedan(drop=2, road_km=20, relocation_helps=True), POL, 1.0)
    assert r.breakdown["relocation_share"] == pytest.approx(20 * 4.8 * 0.5)


@pytest.mark.parametrize("road_km", [50, 300, 630, 1500])
@pytest.mark.parametrize("days,est_km", [(1, 60), (1, 300), (3, 200)])
def test_one_way_price_always_covers_the_return(road_km: float, days: int, est_km: float) -> None:
    """Regression: Chennai -> Hyderabad (630 km) was quoted Rs 4,790 while its return move cost Rs 10,221."""
    inp = sedan(drop=2, road_km=road_km, end=START + timedelta(days=days), est_km=est_km)
    for m in multiplier_grid(1.0, POL):
        r = compute(inp, POL, m)
        assert r.price >= road_km * (4.8 + 6) / (1 - POL.margin_floor)
        assert r.expected_margin >= POL.margin_floor - 0.01
    r = compute(inp, POL, 1.0)
    assert ("driving the vehicle back" in r.explanation) == r.breakdown["floor_applied"]


def test_condition_and_age_factors() -> None:
    assert compute(sedan(condition="Excellent"), POL, 1.0).breakdown["condition_factor"] == 1.05
    assert compute(sedan(condition="Fair"), POL, 1.0).breakdown["condition_factor"] == 0.92
    assert compute(sedan(age_years=8), POL, 1.0).breakdown["age_factor"] == 0.95
    assert compute(sedan(age_years=7), POL, 1.0).breakdown["age_factor"] == 1.00


def test_multiplier_grid_respects_bounds() -> None:
    assert multiplier_grid(1.0, POL) == [0.9, 0.95, 1.0, 1.05, 1.1]
    assert multiplier_grid(0.9, POL) == [0.85, 0.9, 0.95, 1.0]       # never below 0.85
    assert multiplier_grid(1.4, POL) == [1.3, 1.35, 1.4]             # never above 1.40


def test_quote_picks_highest_expected_profit() -> None:
    # A customer who books almost regardless of price -> the highest multiplier wins.
    res, table = quote(sedan(), POL, lambda ratios: [0.9] * len(ratios))
    assert res.demand_multiplier == 1.1 and sum(r["chosen"] for r in table) == 1
    # A very price-sensitive customer -> the lowest multiplier wins.
    res, _ = quote(sedan(), POL, lambda ratios: [max(0.0, 2.0 - 1.8 * r) for r in ratios])
    assert res.demand_multiplier == 0.9
    # Without a model the rule multiplier m0 is used as is.
    res, table = quote(sedan(demand_multiplier_rule=1.15), POL, None)
    assert res.demand_multiplier == 1.15 and table[0]["probability"] is None


def test_quote_is_deterministic() -> None:
    a = compute(sedan(loyalty_rate=0.05), POL, 1.05).as_dict()
    b = compute(sedan(loyalty_rate=0.05), POL, 1.05).as_dict()
    assert a == b


def test_round_up_10() -> None:
    assert round_up_10(1900.0) == 1900 and round_up_10(1900.01) == 1910 and round_up_10(1.0) == 10
