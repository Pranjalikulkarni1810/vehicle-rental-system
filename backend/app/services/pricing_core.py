"""The pricing formula itself, as pure functions (no database access).

Keeping the arithmetic free of database calls means:
  * the synthetic data generator prices 18 months of history with the SAME code
    the live API uses, and
  * unit tests can check the numbers by hand.
``app/services/pricing.py`` gathers the inputs from MySQL and calls ``quote()``.
The steps and their numbers follow Section 8.3 of the specification.
"""
from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

CONDITION_FACTOR = {"Excellent": 1.05, "Good": 1.00, "Fair": 0.92, "Poor": 0.85}


@dataclass(frozen=True)
class PricePolicy:
    """The Policy-table numbers the formula needs."""
    min_km_per_day: float
    margin_floor: float
    avg_speed: float
    driver_charge_per_day: float
    driver_extra_hour: float
    max_driver_hours_per_day: float
    oneway_base: float
    oneway_per_km: float
    oneway_reloc_discount: float
    mult_min: float
    mult_max: float
    mult_step: float
    driver_travel_per_km: float  # paid to the person who drives a car back between branches

    @classmethod
    def from_values(cls, get: Callable[[str], float]) -> PricePolicy:
        return cls(
            min_km_per_day=get("MIN_KM_PER_DAY_BILLED"), margin_floor=get("TARGET_MARGIN_FLOOR"),
            avg_speed=get("AVG_SPEED_KMPH"), driver_charge_per_day=get("DRIVER_CHARGE_PER_DAY"),
            driver_extra_hour=get("DRIVER_EXTRA_HOUR_CHARGE"), max_driver_hours_per_day=get("MAX_DRIVER_HOURS_PER_DAY"),
            oneway_base=get("ONE_WAY_BASE_PREMIUM"), oneway_per_km=get("ONE_WAY_DISTANCE_PREMIUM_PER_KM"),
            oneway_reloc_discount=get("ONE_WAY_RELOCATION_DISCOUNT"), mult_min=get("DEMAND_MULT_MIN"),
            mult_max=get("DEMAND_MULT_MAX"), mult_step=get("DEMAND_MULT_STEP"),
            driver_travel_per_km=get("DRIVER_TRAVEL_COST_PER_KM"),
        )


@dataclass
class PriceInputs:
    per_km_price: float          # Vehicle.Per_KM_Price_Basic
    condition: str               # Vehicle.Vehicle_Condition
    age_years: int
    rating_multiplier: float     # Vehicle.Rating_Price_Multiplier
    operating_cost_per_km: float  # Vehicle_Type
    service_reserve_per_km: float
    pickup: int
    drop: int
    road_km: float               # pickup -> drop (0 if same branch)
    start: datetime
    end: datetime
    est_km: float
    driver_requested: bool
    driver_monthly_salary: float  # assigned driver, or branch average; ignored without driver
    loyalty_rate: float          # 0 for anonymous visitors
    demand_multiplier_rule: float  # m0 from Price_Factor (1.00 if missing)
    relocation_helps: bool = False  # drop branch short AND pickup branch has spare stock
    pickup_name: str = "the pickup branch"
    # km of the move that brings the car back after a one-way trip: drop -> where its next booking
    # starts (0 if that is the drop branch). None = unknown, assume back to the pickup (road_km).
    return_km: float | None = None


@dataclass
class PriceResult:
    price: float
    cost: float
    expected_margin: float
    list_price: float
    price_ratio: float
    demand_multiplier: float
    floor_applied: bool
    explanation: str
    breakdown: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def billing_days(start: datetime, end: datetime) -> int:
    """days = max(1, ceil((end - start) / 24h))."""
    return max(1, math.ceil((end - start).total_seconds() / 86400))


def duration_factor(days: int) -> float:
    if days <= 1:
        return 1.00
    if days <= 3:
        return 0.97
    if days <= 7:
        return 0.93
    return 0.88


def oneway_factor(inp: PriceInputs, pol: PricePolicy) -> float:
    if inp.pickup == inp.drop:
        return 1.0
    if inp.relocation_helps:
        return pol.oneway_reloc_discount  # the customer helps us rebalance the fleet
    return 1 + min(0.25, pol.oneway_base + pol.oneway_per_km * inp.road_km)


def return_move_cost(inp: PriceInputs, pol: PricePolicy) -> float:
    """What bringing the car back after a one-way trip costs us.

    Same formula as the return move sp_create_booking plans: road km x (running cost + driver travel).
    When the trip moves a car to a branch that is short of cars we would not bring it back, so only
    half the running cost is counted, as before."""
    if inp.pickup == inp.drop:
        return 0.0
    if inp.relocation_helps:
        return inp.road_km * inp.operating_cost_per_km * 0.5
    km = inp.road_km if inp.return_km is None else inp.return_km
    return km * (inp.operating_cost_per_km + pol.driver_travel_per_km)


def round_up_10(x: float) -> float:
    return float(math.ceil(round(x, 6) / 10.0) * 10)


def multiplier_grid(m0: float, pol: PricePolicy) -> list[float]:
    """Candidates m in [max(min, m0-0.10), min(max, m0+0.10)] in steps of 0.05."""
    lo = max(pol.mult_min, m0 - 0.10)
    hi = min(pol.mult_max, m0 + 0.10)
    steps = int(round((hi - lo) / pol.mult_step))
    return [round(lo + i * pol.mult_step, 3) for i in range(steps + 1)]


def compute(inp: PriceInputs, pol: PricePolicy, m: float) -> PriceResult:
    """Steps 1-14 of the pricing engine for one demand multiplier m."""
    days = billing_days(inp.start, inp.end)                                   # step 1
    billed_km = max(inp.est_km, pol.min_km_per_day * days)
    base = inp.per_km_price * billed_km                                       # step 2
    dur_f = duration_factor(days)                                             # step 3
    cond_f = CONDITION_FACTOR.get(inp.condition, 1.0)                         # step 4
    age_f = 0.95 if inp.age_years >= 8 else 1.00
    rating_f = inp.rating_multiplier                                          # step 5
    ow_f = oneway_factor(inp, pol)                                            # step 6

    driver_charge = 0.0                                                       # step 7
    if inp.driver_requested:
        extra_hours = max(0.0, billed_km / pol.avg_speed - pol.max_driver_hours_per_day * days)
        driver_charge = pol.driver_charge_per_day * days + pol.driver_extra_hour * extra_hours
    list_price = base * dur_f + driver_charge

    reference_vehicle_price = base * dur_f * cond_f * age_f * rating_f * ow_f  # step 8
    vehicle_part = reference_vehicle_price * m                                # steps 9-10
    loyalty_discount = inp.loyalty_rate * vehicle_part
    price_before_floor = vehicle_part + driver_charge - loyalty_discount      # step 11

    driver_cost = (inp.driver_monthly_salary / 26) * days if inp.driver_requested else 0.0   # step 12
    relocation_share = return_move_cost(inp, pol)
    running_cost = (inp.operating_cost_per_km + inp.service_reserve_per_km) * billed_km
    cost = running_cost + driver_cost + relocation_share

    price_floor = cost / (1 - pol.margin_floor)                               # step 13
    floor_applied = price_floor > price_before_floor
    final = round_up_10(max(price_before_floor, price_floor))

    breakdown = {
        "days": days, "billed_km": round(billed_km, 1), "per_km_price": inp.per_km_price,
        "base": round(base, 2), "duration_factor": dur_f, "condition_factor": cond_f, "age_factor": age_f,
        "rating_factor": rating_f, "oneway_factor": round(ow_f, 4), "road_km": inp.road_km,
        "reference_vehicle_price": round(reference_vehicle_price, 2), "demand_multiplier": m,
        "demand_multiplier_rule": inp.demand_multiplier_rule, "vehicle_part": round(vehicle_part, 2),
        "driver_charge": round(driver_charge, 2), "loyalty_rate": inp.loyalty_rate,
        "loyalty_discount": round(loyalty_discount, 2), "price_before_floor": round(price_before_floor, 2),
        "running_cost": round(running_cost, 2), "driver_cost": round(driver_cost, 2),
        "relocation_share": round(relocation_share, 2), "cost": round(cost, 2),
        "price_floor": round(price_floor, 2), "floor_applied": floor_applied, "final_price": final,
        "list_price": round(list_price, 2),
    }
    return PriceResult(
        price=final, cost=round(cost, 2), expected_margin=round((final - cost) / final, 4),
        list_price=round(list_price, 2), price_ratio=round(final / list_price, 4) if list_price else 1.0,
        demand_multiplier=m, floor_applied=floor_applied, explanation=explain(inp, m, ow_f, floor_applied),
        breakdown=breakdown,
    )


def quote(inp: PriceInputs, pol: PricePolicy,
          book_probability: Callable[[list[float]], list[float]] | None = None,
          ) -> tuple[PriceResult, list[dict[str, Any]]]:
    """Choose the demand multiplier and return (result, table of candidates).

    Without a conversion model we use the rule multiplier m0. With one, we try
    every m on the grid and keep the one with the highest expected profit
    P(book | price ratio) * (price - cost). ``book_probability`` receives the
    candidates' price ratios (price / list price) in one list and returns one
    probability each; the caller fixes the other features. The floor in
    ``compute`` guarantees every candidate keeps the minimum margin, so the
    chosen one does too.
    """
    m0 = inp.demand_multiplier_rule
    if book_probability is None:
        res = compute(inp, pol, m0)
        return res, [{"multiplier": m0, "price": res.price, "probability": None,
                      "expected_profit": None, "chosen": True}]
    candidates = [compute(inp, pol, m) for m in multiplier_grid(m0, pol)]
    probs = book_probability([c.price_ratio for c in candidates])
    table: list[dict[str, Any]] = []
    best: PriceResult | None = None
    best_value = -math.inf
    for res, p in zip(candidates, probs, strict=True):
        m = res.demand_multiplier
        value = float(p) * (res.price - res.cost)
        table.append({"multiplier": m, "price": res.price, "probability": round(p, 4),
                      "expected_profit": round(value, 2), "chosen": False})
        if value > best_value + 1e-9:  # ties keep the lower multiplier (cheaper for the customer)
            best, best_value = res, value
    assert best is not None
    for row in table:
        row["chosen"] = row["multiplier"] == best.demand_multiplier
    best.breakdown["expected_profit"] = round(best_value, 2)
    return best, table


def explain(inp: PriceInputs, m: float, ow_f: float, floor_applied: bool) -> str:
    """One plain-English sentence about why the price is what it is."""
    parts: list[str] = []
    pct = round(abs(m - 1) * 100)
    if m > 1.0 and pct:
        parts.append(f"Price is {pct}% higher because {inp.pickup_name} is expected to be busy on that date")
    elif m < 1.0 and pct:
        parts.append(f"Price is {pct}% lower because demand at {inp.pickup_name} is expected to be low")
    if inp.pickup != inp.drop:
        if ow_f < 1:
            parts.append(f"this one-way trip gets {round((1 - ow_f) * 100)}% off because it helps us rebalance our fleet")
        elif floor_applied:
            parts.append(f"one-way: the price includes driving the vehicle back to {inp.pickup_name}")
            floor_applied = False  # already explained
        else:
            parts.append(f"one-way trips cost {round((ow_f - 1) * 100)}% more to cover bringing the vehicle back")
    if inp.loyalty_rate > 0:
        parts.append(f"you save {round(inp.loyalty_rate * 100)}% as a returning customer")
    if floor_applied:
        parts.append("the minimum price that covers our costs applies")
    if not parts:
        return "Standard price for this vehicle, distance and duration."
    sentence = "; ".join(parts)
    return sentence[0].upper() + sentence[1:] + "."
