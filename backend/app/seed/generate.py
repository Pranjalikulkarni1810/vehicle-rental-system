"""Reproducible synthetic data set (there is no public data set for this project).

    python -m app.seed.generate --seed 42 [--end-date 2026-11-19] [--small]

The same seed always produces the same data. We simulate the business DAY BY DAY
so that stock, mileage, services and driver loads stay consistent:
  1. draw booking requests per branch and vehicle class (Poisson; weekday,
     month, holiday, Diwali and trend factors),
  2. look for a free vehicle (and driver) at that branch; if none -> lost_demand,
  3. price it with the REAL pricing formula, let the customer decide with a
     logistic "book or not" curve (the ground truth for the conversion model),
  4. complete trips, move cars to drop branches, service them when due,
  5. once a week the (historical) staff rebalance stock between branches,
  6. rate ~65 % of completed trips from hidden quality values.
All rows are kept in memory and written at the end in bulk.
"""
from __future__ import annotations

import argparse
import math
import secrets
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any

import holidays
import numpy as np
from faker import Faker
from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

from app.db import mongo, mysql
from app.security import hash_password
from app.seed import reference as ref
from app.services import policy
from app.services.geo import build_matrix
from app.services.pricing_core import PriceInputs, PricePolicy, billing_days, compute, duration_factor

IST = timedelta(hours=5, minutes=30)
DEMO_PASSWORDS = {"admin": "Admin@1234", "staff_indiranagar": "Staff@1234"}


def to_utc(local: datetime) -> datetime:
    """Local Bengaluru time -> UTC (India has no daylight saving)."""
    return local - IST


def sigmoid(x: float) -> float:
    return 1 / (1 + math.exp(-x))


# ---------------------------------------------------------------- state objects
@dataclass
class Veh:
    id: int
    reg: str
    vtype: str
    cls: str
    seats: int
    fuel: str
    year: int
    mileage: int
    next_service: int
    last_service: date
    price: float
    condition: str
    branch: int
    quality: float               # hidden: drives car scores
    busy_until: datetime = datetime.min
    status: str = "Available"
    value_scores: list[int] = field(default_factory=list)


@dataclass
class Drv:
    id: int
    name: str
    phone: str
    licence: str
    salary: float
    joined: date
    branch: int
    skill: float                 # hidden: drives driver scores
    busy_until: datetime = datetime.min
    month_trips: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    month_hours: dict[str, float] = field(default_factory=lambda: defaultdict(float))
    availability: str = "Available"


@dataclass
class World:
    branches: list[dict[str, Any]]
    vehicles: list[Veh]
    drivers: list[Drv]
    customers: list[dict[str, Any]]
    bookings: list[dict[str, Any]] = field(default_factory=list)
    trips: list[dict[str, Any]] = field(default_factory=list)
    ratings: list[dict[str, Any]] = field(default_factory=list)
    comments: list[dict[str, Any]] = field(default_factory=list)
    maintenance: list[dict[str, Any]] = field(default_factory=list)
    relocations: list[dict[str, Any]] = field(default_factory=list)
    quotes: list[dict[str, Any]] = field(default_factory=list)
    lost: list[dict[str, Any]] = field(default_factory=list)
    planted: dict[str, list[int]] = field(default_factory=dict)


# ---------------------------------------------------------------- building the world
def build_branches() -> list[dict[str, Any]]:
    return [
        {"id": i + 1, "name": b[0], "lat": b[1], "lng": b[2], "cap2": b[3], "cap4": b[4], "capd": b[5],
         "address": b[6], "phone": f"080-41{i + 1:02d}{1000 + i * 7:04d}"}
        for i, b in enumerate(ref.BRANCHES)
    ]


def class_of(vtype: str) -> str:
    return "TwoWheeler" if vtype in ref.TWO_WHEELERS else "FourWheeler"


def quotas(total: int, caps: list[int]) -> list[int]:
    """Split `total` vehicles over branches in proportion to capacity (largest remainder)."""
    raw = [total * c / sum(caps) for c in caps]
    out = [int(x) for x in raw]
    for i in sorted(range(len(caps)), key=lambda k: raw[k] - out[k], reverse=True)[: total - sum(out)]:
        out[i] += 1
    return [min(o, c) for o, c in zip(out, caps, strict=True)]


def build_fleet(rng: np.random.Generator, branches: list[dict[str, Any]], sim_start: date,
                type_rates: dict[str, float]) -> list[Veh]:
    two_q = quotas(sum(ref.FLEET[t] for t in ref.TWO_WHEELERS), [b["cap2"] for b in branches])
    four_q = quotas(sum(v for t, v in ref.FLEET.items() if t not in ref.TWO_WHEELERS), [b["cap4"] for b in branches])
    remaining = {"TwoWheeler": two_q, "FourWheeler": four_q}
    vehicles: list[Veh] = []
    used_regs: set[str] = set()
    vid = 0
    for vtype, count in ref.FLEET.items():
        cls = class_of(vtype)
        for _ in range(count):
            vid += 1
            weights = np.array(remaining[cls], dtype=float)
            if cls == "FourWheeler":  # SUVs and sedans lean towards the Airport
                k = ("Hatchback", "Sedan", "SUV", "Jeep").index(vtype)
                weights *= np.array([ref.FOUR_MIX.get(b["name"], ref.FOUR_MIX_DEFAULT)[k] for b in branches])
            weights = weights / weights.sum() if weights.sum() > 0 else np.array(remaining[cls]) / sum(remaining[cls])
            bi = int(rng.choice(len(branches), p=weights))
            remaining[cls][bi] -= 1
            reg = ""
            while not reg or reg in used_regs:
                letters = "".join(rng.choice(list("ABCDEFGHJKLMNPRSTUVWXYZ"), 2))
                reg = f"KA{int(rng.choice([1, 2, 3, 4, 5, 41, 50, 51, 53])):02d}{letters}{int(rng.integers(1000, 9999))}"
            used_regs.add(reg)
            year = int(rng.choice(range(2016, 2026), p=np.array([4, 5, 6, 8, 9, 10, 12, 14, 16, 16]) / 100))
            age = max(0.3, sim_start.year - year + 0.5)
            mileage = int(age * rng.uniform(8000, 14000) * (0.6 if cls == "TwoWheeler" else 1.0))
            km_since = int(rng.uniform(0, 3500))
            fuel_names, fuel_p = zip(*ref.FUEL[vtype], strict=True)
            cond = str(rng.choice(["Excellent", "Good", "Fair"], p=[0.35, 0.55, 0.10]))
            vehicles.append(Veh(
                id=vid, reg=reg, vtype=vtype, cls=cls, seats=ref.SEATS[vtype],
                fuel=str(rng.choice(fuel_names, p=fuel_p)), year=year, mileage=mileage,
                next_service=mileage - km_since + 5000,
                last_service=sim_start - timedelta(days=int(rng.integers(5, 150))),
                price=round(type_rates[vtype] * float(rng.uniform(0.95, 1.08)), 2), condition=cond,
                branch=branches[bi]["id"], quality=float(np.clip(rng.normal(4.25, 0.35), 3.4, 5.0)),
            ))
    return vehicles


def plant_problems(rng: np.random.Generator, vehicles: list[Veh], drivers: list[Drv],
                   type_rates: dict[str, float]) -> dict[str, list[int]]:
    """Known problem cases the rule engine must find (printed by the seed report)."""
    def pick(vtype: str, n: int, taken: set[int]) -> list[Veh]:
        pool = [v for v in vehicles if v.vtype == vtype and v.id not in taken]
        return [pool[i] for i in rng.choice(len(pool), n, replace=False)]

    taken: set[int] = set()
    poor = pick("Sedan", 1, taken) + pick("Hatchback", 1, taken) + pick("SUV", 1, taken)
    for v in poor:
        v.quality, v.condition = 2.95, "Fair"
        taken.add(v.id)
    over = pick("Hatchback", 2, taken) + pick("Sedan", 1, taken) + pick("SUV", 1, taken)
    for v in over:
        v.price = round(type_rates[v.vtype] * 1.33, 2)  # 33 % above the market rate
        taken.add(v.id)
    bad_drivers = [drivers[i] for i in rng.choice(len(drivers), 2, replace=False)]
    for d in bad_drivers:
        d.skill = 2.2
    return {"poor_car_vehicles": [v.id for v in poor], "overpriced_vehicles": [v.id for v in over],
            "poor_drivers": [d.id for d in bad_drivers]}


def build_drivers(rng: np.random.Generator, fake: Faker, branches: list[dict[str, Any]], sim_start: date) -> list[Drv]:
    drivers: list[Drv] = []
    did = 0
    for b, n in zip(branches, ref.DRIVERS_PER_BRANCH, strict=True):
        for _ in range(n):
            did += 1
            drivers.append(Drv(
                id=did, name=fake.name_male() if rng.random() < 0.85 else fake.name_female(),
                phone=f"9{int(rng.integers(100000000, 999999999))}", licence=f"KA-DL-{2008 + did % 12}-{did:06d}",
                salary=float(round(rng.uniform(18000, 28000), -2)),
                joined=sim_start - timedelta(days=int(rng.integers(30, 1500))), branch=b["id"],
                skill=float(np.clip(rng.normal(4.3, 0.35), 3.4, 5.0)),
            ))
    return drivers


def build_customers(rng: np.random.Generator, fake: Faker, n: int, sim_start: date, unusable_hash: str) -> list[dict]:
    customers = []
    for i in range(1, n + 1):
        first, last = fake.first_name(), fake.last_name()
        customers.append({
            "id": i, "name": f"{first} {last}", "phone": f"9{700000000 + i * 37:09d}"[:10],
            "email": f"{first.lower()}.{last.lower()}{i}@example.in".replace(" ", ""),
            "hash": unusable_hash, "licence": f"KA{int(rng.integers(1, 60)):02d}{int(rng.integers(2005, 2024))}{i:07d}",
            "expiry": date(int(rng.integers(2027, 2036)), int(rng.integers(1, 13)), 1),
            "created": datetime.combine(sim_start - timedelta(days=int(rng.integers(0, 400))), datetime.min.time()),
            "weight": float(rng.pareto(1.6) + 0.2),  # a few customers rent very often
            "completed": 0,
        })
    return customers


# ---------------------------------------------------------------- demand shape
class DemandShape:
    def __init__(self, sim_start: date, sim_end: date):
        years = range(sim_start.year, sim_end.year + 1)
        self.hol = holidays.country_holidays("IN", subdiv="KA", years=list(years))
        self.diwali: set[date] = set()
        for d, name in self.hol.items():
            if any(k in name for k in ("Diwali", "Deepavali", "Naraka")):
                self.diwali.update(d + timedelta(days=k) for k in range(-3, 4))
        self.start, self.span = sim_start, max(1, (sim_end - sim_start).days)

    def factor(self, day: date, branch_name: str) -> float:
        dow = day.weekday()  # Monday = 0
        if branch_name in ref.COMMUTER_BRANCHES:
            f = 1.15 if dow < 5 else 0.85
        else:
            f = {4: 1.15, 5: 1.35, 6: 1.35}.get(dow, 1.0)  # Friday evening to Sunday
        f *= {12: 1.15, 10: 1.1, 11: 1.1, 4: 1.1, 5: 1.1, 6: 0.9, 7: 0.9}.get(day.month, 1.0)
        if day in self.diwali or day in self.hol:
            f *= 1.6
        return f * (1 + 0.20 * (day - self.start).days / self.span)  # ~20 % growth over the period

    def is_weekend_trip(self, start_local: datetime) -> bool:
        return start_local.weekday() >= 5 or (start_local.weekday() == 4 and start_local.hour >= 16)


# ---------------------------------------------------------------- the simulation
class Simulator:
    def __init__(self, world: World, rng: np.random.Generator, pol: PricePolicy, sim_start: date, sim_end: date,
                 type_costs: dict[str, tuple[float, float, float]], now_utc: datetime, admin_id: int):
        self.w, self.rng, self.pol = world, rng, pol
        self.sim_start, self.sim_end, self.now = sim_start, sim_end, now_utc
        self.type_costs = type_costs  # type -> (base rate, operating cost, service reserve)
        self.shape = DemandShape(sim_start, sim_end)
        self.km = build_matrix({b["id"]: (b["lat"], b["lng"]) for b in world.branches}, policy.num("ROAD_DISTANCE_FACTOR"))
        self.by_name = {b["name"]: b for b in world.branches}
        self.home: dict[int, int] = {v.id: v.branch for v in world.vehicles}  # where each car ends up
        self.driver_home: dict[int, int] = {d.id: d.branch for d in world.drivers}
        self.cust_w = np.array([c["weight"] for c in world.customers])
        self.cust_w /= self.cust_w.sum()
        self.admin_id = admin_id
        self.booking_id = self.trip_id = self.rating_id = 0
        self.vader = SentimentIntensityAnalyzer()
        self.avg_salary = {b["id"]: float(np.mean([d.salary for d in world.drivers if d.branch == b["id"]]))
                           for b in world.branches}
        self.cancel_rate = 0.04
        self.used_starts: set[tuple[int, datetime]] = set()

    # -- helpers
    def count_home(self, branch: int, cls: str) -> int:
        return sum(1 for v in self.w.vehicles if self.home[v.id] == branch and v.cls == cls)

    def cap(self, branch: int, cls: str) -> int:
        b = self.w.branches[branch - 1]
        return b["cap2"] if cls == "TwoWheeler" else b["cap4"]

    def free_vehicles(self, branch: int, cls: str, at: datetime) -> list[Veh]:
        return [v for v in self.w.vehicles
                if v.cls == cls and v.branch == branch and v.status == "Available" and v.busy_until <= at]

    def choose_drop(self, pickup: dict[str, Any], cls: str, with_driver: bool) -> int:
        share = ref.ONE_WAY_SHARE.get(pickup["name"], ref.ONE_WAY_SHARE_DEFAULT)
        if self.rng.random() >= share:
            return pickup["id"]
        others = [b for b in self.w.branches if b["id"] != pickup["id"]]
        w = np.array([ref.DROP_ATTRACTION[b["name"]] for b in others])
        drop = others[int(self.rng.choice(len(others), p=w / w.sum()))]["id"]
        # Never send a car (or driver) to a branch that is already full.
        if self.count_home(drop, cls) >= self.cap(drop, cls):
            return pickup["id"]
        if with_driver and sum(1 for d in self.w.drivers if self.driver_home[d.id] == drop) >= \
                self.w.branches[drop - 1]["capd"]:
            return pickup["id"]
        return drop

    def pick_type(self, branch_name: str, cls: str) -> str:
        if cls == "TwoWheeler":
            return str(self.rng.choice(ref.TWO_WHEELERS, p=ref.TWO_MIX))
        mix = ref.FOUR_MIX.get(branch_name, ref.FOUR_MIX_DEFAULT)
        return str(self.rng.choice(["Hatchback", "Sedan", "SUV", "Jeep"], p=mix))

    def duration_days(self, cls: str) -> int:
        r = self.rng.random()
        if cls == "TwoWheeler":
            return 1 if r < 0.6 else 2 if r < 0.8 else 3 if r < 0.9 else int(self.rng.integers(8, 11))
        return (1 if r < 0.35 else 2 if r < 0.65 else 3 if r < 0.82 else
                int(self.rng.integers(4, 8)) if r < 0.92 else int(self.rng.integers(8, 15)))

    def est_km(self, cls: str, days: int) -> float:
        if cls == "FourWheeler" and days >= 2 and self.rng.random() < 0.10:  # outstation
            return float(round(self.rng.uniform(300, 700), -1))
        per_day = self.rng.uniform(40, 110) if cls == "TwoWheeler" else self.rng.uniform(60, 150)
        return float(round(per_day * days, -1))

    def find_driver(self, branch: int, start: datetime, end: datetime) -> Drv | None:
        month = start.strftime("%Y-%m")
        hours = min((end - start).total_seconds() / 3600, billing_days(start, end) * self.pol.max_driver_hours_per_day)
        best, best_key = None, None
        for d in self.w.drivers:
            if d.branch != branch or d.busy_until > start:
                continue
            if d.month_trips[month] >= policy.integer("MAX_TRIPS_PER_MONTH_DRIVER"):
                continue
            if d.month_hours[month] + hours > policy.num("MAX_DRIVER_HOURS_PER_MONTH"):
                continue
            key = (d.month_trips[month], d.id)  # least-loaded driver first
            if best_key is None or key < best_key:
                best, best_key = d, key
        return best

    def demand_multiplier(self, branch: int, cls: str, mean: float, at: datetime) -> float:
        free = max(1, len(self.free_vehicles(branch, cls, at)))
        u = mean * 1.15 / free
        return 0.90 if u < 0.5 else 1.00 if u < 0.8 else 1.15 if u < 1.0 else 1.30 if u < 1.3 else 1.40

    # -- the daily loop
    def run(self) -> None:
        day = self.sim_start
        while day <= self.sim_end:
            if day.weekday() == 0:
                self.weekly_rebalance(day)
            todays: list[tuple[datetime, int, dict[str, Any], str, float]] = []
            for b in self.w.branches:
                for ci, cls in enumerate(("TwoWheeler", "FourWheeler")):
                    mean = ref.BASE_DEMAND[b["name"]][ci] * self.shape.factor(day, b["name"])
                    morning = to_utc(datetime.combine(day, datetime.min.time()) + timedelta(hours=7))
                    m0 = self.demand_multiplier(b["id"], cls, mean, morning)
                    for _ in range(int(self.rng.poisson(mean))):
                        hour = int(self.rng.integers(5, 23)) if b["name"] == "Kempegowda Airport" \
                            else int(self.rng.integers(7, 21))
                        start_local = datetime.combine(day, datetime.min.time()) + timedelta(
                            hours=hour, minutes=int(self.rng.choice([0, 30])))
                        todays.append((start_local, len(todays), b, cls, m0))
            # Handle the day's requests in time order, so cars freed at 10:00 can be rented at 14:00.
            for start_local, _, b, cls, m0 in sorted(todays, key=lambda r: (r[0], r[1])):
                self.request(start_local, b, cls, m0)
            day += timedelta(days=1)

    def request(self, start_local: datetime, b: dict[str, Any], cls: str, m0: float) -> None:
        rng = self.rng
        days = self.duration_days(cls)
        end_local = start_local + timedelta(days=days) - timedelta(hours=int(rng.integers(0, 6)))
        start, end = to_utc(start_local), to_utc(end_local)
        est_km = self.est_km(cls, days)
        wants_driver = cls == "FourWheeler" and rng.random() < 0.25
        vtype = self.pick_type(b["name"], cls)
        request_doc = {"branch_id": b["id"], "vehicle_class": cls, "requested_start": start}

        # (vehicle, start) pairs already used by a (possibly cancelled) booking are skipped:
        # the UNIQUE(Vehicle_ID, Start_Date) key covers cancelled bookings too.
        free = [v for v in self.free_vehicles(b["id"], cls, start)
                if v.next_service - v.mileage >= est_km + 50 and (v.id, start) not in self.used_starts]
        if not free:
            self.lost(request_doc, "NO_VEHICLE")
            return
        same_type = [v for v in free if v.vtype == vtype]
        veh = (same_type or free)[int(rng.integers(0, len(same_type or free)))]
        driver = None
        if wants_driver:
            driver = self.find_driver(b["id"], start, end)
            if driver is None:
                self.lost(request_doc, "NO_DRIVER")
                return
        drop = self.choose_drop(b, cls, wants_driver)
        cust = self.w.customers[int(rng.choice(len(self.w.customers), p=self.cust_w))]
        loyalty = policy.loyalty_rate(cust["completed"])
        base_rate, op_cost, reserve = self.type_costs[veh.vtype]
        drop_short = self.count_home(drop, cls) < 0.3 * self.cap(drop, cls)
        pick_spare = self.count_home(b["id"], cls) > 0.6 * self.cap(b["id"], cls)
        inp = PriceInputs(
            per_km_price=veh.price, condition=veh.condition, age_years=start.year - veh.year,
            rating_multiplier=1.0, operating_cost_per_km=op_cost, service_reserve_per_km=reserve,
            pickup=b["id"], drop=drop, road_km=self.km[(b["id"], drop)], start=start, end=end, est_km=est_km,
            driver_requested=wants_driver, driver_monthly_salary=driver.salary if driver else 0.0,
            loyalty_rate=loyalty, demand_multiplier_rule=m0, relocation_helps=drop != b["id"] and drop_short and pick_spare,
            pickup_name=b["name"],
        )
        res = compute(inp, self.pol, m0)
        weekend = self.shape.is_weekend_trip(start_local)
        p_book = sigmoid(2.2 - 3.0 * (res.price_ratio - 1.0) - 0.15 * (drop != b["id"]) + 0.4 * weekend
                         + rng.normal(0, 0.3))
        lead_h = float(np.clip(rng.exponential(48), 1, 30 * 24))
        quoted_at = start - timedelta(hours=lead_h)
        evs = float(np.mean(veh.value_scores[-10:])) if veh.value_scores else 4.0
        req = {"vehicle_class": cls, "type": vtype, "seats": veh.seats, "pickup_branch_id": b["id"],
               "drop_branch_id": drop, "start": start, "end": end, "est_km": est_km, "driver": wants_driver,
               "min_price": None, "max_price": None}
        if rng.random() < 0.03:  # customer had a budget below our price
            req["max_price"] = float(round(res.price * rng.uniform(0.5, 0.9), -2))
            self.lost(request_doc, "PRICE_FILTER")
            return
        booked = rng.random() < p_book
        quote = self.quote_doc(cust["id"], req, veh, res, quoted_at, evs, loyalty)
        if not booked:
            self.w.quotes.append(quote)
            return
        self.book(cust, veh, driver, b["id"], drop, start, end, est_km, res, quote, quoted_at, base_rate, weekend)

    def quote_doc(self, cust_id: int, req: dict[str, Any], veh: Veh, res: Any, at: datetime, evs: float,
                  loyalty: float) -> dict[str, Any]:
        return {"customer_id": cust_id, "request": req, "vehicle_id": veh.id, "breakdown": res.breakdown,
                "demand_multiplier": res.demand_multiplier, "shown_price": res.price, "list_price": res.list_price,
                "price_ratio": res.price_ratio, "cost": res.cost, "loyalty_rate": loyalty,
                "expected_value_score": round(evs, 2), "converted": False, "booking_id": None,
                "created_at": at, "valid_until": at + timedelta(minutes=15), "source": "seed"}

    def book(self, cust: dict[str, Any], veh: Veh, driver: Drv | None, pickup: int, drop: int, start: datetime,
             end: datetime, est_km: float, res: Any, quote: dict[str, Any], quoted_at: datetime, base_rate: float,
             weekend: bool) -> None:
        rng = self.rng
        self.booking_id += 1
        self.trip_id += 1
        bid, tid = self.booking_id, self.trip_id
        self.used_starts.add((veh.id, start))
        quote.update(converted=True, booking_id=bid)
        self.w.quotes.append(quote)
        # ~4 other quotes the same customer looked at and did not take (higher price ratio)
        for _ in range(int(rng.integers(3, 6))):
            extra = dict(quote, converted=False, booking_id=None)
            bump = float(rng.uniform(1.05, 1.6))
            extra["shown_price"] = float(math.ceil(res.price * bump / 10) * 10)
            extra["price_ratio"] = round(extra["shown_price"] / res.list_price, 4)
            extra["created_at"] = quoted_at - timedelta(minutes=int(rng.integers(1, 120)))
            extra["valid_until"] = extra["created_at"] + timedelta(minutes=15)
            self.w.quotes.append(extra)

        cancelled = rng.random() < self.cancel_rate
        booking: dict[str, Any] = {"Booking_ID": bid, "Customer_ID": cust["id"], "Vehicle_ID": veh.id, "Pickup_Branch_ID": pickup,
                   "Drop_Branch_ID": drop, "Start_Date": start, "End_Date": end, "Est_KM": est_km,
                   "Driver_Requested": driver is not None, "Est_Price": res.price, "Quote_Ref": None,
                   "Created_At": quoted_at, "Status": "Cancelled" if cancelled else "Completed",
                   "Payment_Status": "Refunded" if cancelled else "Paid"}
        trip: dict[str, Any] = {"Trip_ID": tid, "Booking_ID": bid, "Driver_ID": driver.id if driver else None,
                "Status": "Cancelled" if cancelled else "Completed", "Start_Time": None, "End_Time": None,
                "Start_Odometer": None, "End_Odometer": None, "Distance_KM": None, "Final_Price": None}
        self.w.bookings.append(booking)
        self.w.trips.append(trip)
        if cancelled:
            return

        if driver:
            month = start.strftime("%Y-%m")
            driver.month_trips[month] += 1
            driver.month_hours[month] += min((end - start).total_seconds() / 3600,
                                             billing_days(start, end) * self.pol.max_driver_hours_per_day)
            driver.busy_until = end
            self.driver_home[driver.id] = drop
        veh.busy_until = end
        self.home[veh.id] = drop

        if end > self.now:  # still on the road "today": an Active booking, trip in progress
            booking.update(Status="Active", Payment_Status="Pending")
            trip.update(Status="InProgress", Start_Time=start, Start_Odometer=veh.mileage)
            if driver:
                driver.availability = "OnTrip"
            return

        actual_km = round(est_km * float(rng.uniform(0.85, 1.2)), 1)
        billed_km = res.breakdown["billed_km"]
        overage = max(0.0, actual_km - billed_km) * veh.price * 1.0 * 1.25
        final_price = round(res.price + overage, 2)
        trip.update(Start_Time=start, End_Time=end, Start_Odometer=veh.mileage,
                    End_Odometer=veh.mileage + int(round(actual_km)), Distance_KM=actual_km, Final_Price=final_price)
        veh.mileage += int(round(actual_km))
        veh.branch = drop
        if driver:
            driver.branch = drop
        cust["completed"] += 1
        self.maybe_service(veh, end)
        if rng.random() < 0.65:
            ref_price = base_rate * billed_km * duration_factor(res.breakdown["days"]) + res.breakdown["driver_charge"]
            self.rate(tid, cust["id"], veh, driver, final_price / ref_price, end, pickup)

    def maybe_service(self, veh: Veh, at: datetime) -> None:
        due_km = veh.next_service - veh.mileage <= 300
        due_days = (at.date() - veh.last_service).days >= 175
        if not (due_km or due_days):
            return
        lo, hi = ref.MAINT_COST[veh.vtype]
        repair = self.rng.random() < 0.1
        cost = float(round(self.rng.uniform(lo, hi) * (1.6 if repair else 1.0), -1))
        self.w.maintenance.append({
            "Vehicle_ID": veh.id, "Service_Date": at.date(), "Service_Type": "Repair" if repair else "Periodic",
            "Cost": cost, "Odometer_At_Service": veh.mileage,
            "Remarks": "Periodic service + repair of worn parts" if repair else "Periodic service"})
        veh.last_service = at.date()
        veh.next_service = veh.mileage + 5000
        veh.busy_until = max(veh.busy_until, at + timedelta(days=1))  # in the workshop for a day

    def rate(self, trip_id: int, cust_id: int, veh: Veh, driver: Drv | None, value_ratio: float, end: datetime,
             pickup: int) -> None:
        rng = self.rng
        cond_eff = {"Excellent": 0.2, "Good": 0.0, "Fair": -0.4, "Poor": -0.8}[veh.condition]
        car = int(np.clip(round(veh.quality + cond_eff + rng.normal(0, 0.6)), 1, 5))
        drv = int(np.clip(round(driver.skill + rng.normal(0, 0.6)), 1, 5)) if driver else None
        value = int(np.clip(round(4.4 - 4.0 * (value_ratio - 1.0) + 0.2 * (car - 4) + rng.normal(0, 0.6)), 1, 5))
        veh.value_scores.append(value)
        self.rating_id += 1
        created = min(end + timedelta(hours=float(rng.uniform(1, 72))), self.now - timedelta(minutes=5))
        rating = {"Rating_ID": self.rating_id, "Trip_ID": trip_id, "Customer_ID": cust_id, "Car_Score": car,
                  "Driver_Score": drv, "Value_Score": value, "Comment_Ref": None, "Created_At": created}
        self.w.ratings.append(rating)
        if rng.random() < 0.6:
            avg = np.mean([s for s in (car, drv, value) if s is not None])
            mood = "good" if avg >= 4 else "neutral" if avg >= 3 else "bad"
            templates = ref.COMMENTS[mood]
            text = templates[int(rng.integers(0, len(templates)))].format(
                vtype=veh.vtype.lower(), branch=self.w.branches[pickup - 1]["name"])
            s = self.vader.polarity_scores(text)["compound"]
            label = "positive" if s >= 0.05 else "negative" if s <= -0.05 else "neutral"
            self.w.comments.append({"rating_id": self.rating_id, "trip_id": trip_id, "vehicle_id": veh.id,
                                    "driver_id": driver.id if driver else None, "customer_id": cust_id,
                                    "comment": text, "sentiment": {"compound": s, "label": label},
                                    "created_at": created})

    def weekly_rebalance(self, day: date) -> None:
        """Historical manual rebalancing: staff moved a few idle cars each Monday morning."""
        at = to_utc(datetime.combine(day, datetime.min.time()) + timedelta(hours=6))
        hourly = float(np.mean([d.salary for d in self.w.drivers])) / (26 * 8)
        for cls in ("TwoWheeler", "FourWheeler"):
            total = sum(1 for v in self.w.vehicles if v.cls == cls)
            caps = {b["id"]: self.cap(b["id"], cls) for b in self.w.branches}
            target = {bid: total * c / sum(caps.values()) for bid, c in caps.items()}
            moves = 0
            while moves < 6:
                stock = {bid: self.count_home(bid, cls) for bid in caps}
                gaps = {bid: stock[bid] - target[bid] for bid in caps}
                src = max(gaps, key=lambda k: gaps[k])
                dst = min(gaps, key=lambda k: gaps[k])
                if gaps[src] < 2 or gaps[dst] > -2 or stock[dst] >= caps[dst]:
                    break
                idle = [v for v in self.free_vehicles(src, cls, at) if self.home[v.id] == src]
                if not idle:
                    break
                v = idle[0]
                km = self.km[(src, dst)]
                op = float(np.mean([self.type_costs[t][1] for t in ref.FLEET if class_of(t) == cls]))
                cost = round(km * op + (km / self.pol.avg_speed) * hourly, 2)
                self.w.relocations.append({
                    "Resource_Type": "Vehicle", "Vehicle_ID": v.id, "From_Branch_ID": src, "To_Branch_ID": dst,
                    "Planned_Date": day, "Distance_KM": km, "Cost": cost,
                    "Reason": "Weekly manual rebalancing (historical, before the optimizer existed)",
                    "Status": "Executed", "Created_At": at, "Decided_By": self.admin_id, "Executed_At": at})
                v.branch = dst
                self.home[v.id] = dst
                v.mileage += int(round(km))
                moves += 1

    def lost(self, req: dict[str, Any], reason: str) -> None:
        self.w.lost.append(dict(req, reason=reason, created_at=req["requested_start"] - timedelta(hours=2)))


# ---------------------------------------------------------------- writing
def wipe() -> None:
    """Remove all generated data (Policy and Vehicle_Type_Cost are kept)."""
    tables = ["Rating", "Trip", "Booking", "Maintenance", "Relocation_Plan", "Demand_Forecast", "Price_Factor",
              "Entity_Flag", "ML_Model_Run", "Admin_User", "Driver", "Vehicle", "Customer", "Branch"]
    with mysql.connect() as c:
        mysql.execute("SET FOREIGN_KEY_CHECKS = 0", conn=c)
        for t in tables:
            mysql.execute(f"DELETE FROM {t}", conn=c)
            mysql.execute(f"ALTER TABLE {t} AUTO_INCREMENT = 1", conn=c)
        mysql.execute("SET FOREIGN_KEY_CHECKS = 1", conn=c)
    db = mongo.get_db()
    if db is not None:
        for name in [*mongo.INDEXES, "seed_info"]:
            db[name].delete_many({})


def bulk(sql: str, rows: list[dict[str, Any]], chunk: int = 2000) -> None:
    from sqlalchemy import text

    for i in range(0, len(rows), chunk):
        with mysql.connect() as c:
            c.execute(text(sql), rows[i:i + chunk])


def write_mysql(w: World, admin_rows: list[dict[str, Any]]) -> None:
    bulk("INSERT INTO Branch (Branch_ID, Branch_Name, City, Address, Latitude, Longitude, Contact_No, "
         "Capacity_TwoWheeler, Capacity_FourWheeler, Capacity_Driver) VALUES (:id, :name, 'Bengaluru', :address, "
         ":lat, :lng, :phone, :cap2, :cap4, :capd)", w.branches)
    bulk("INSERT INTO Admin_User (Admin_ID, Username, Password_Hash, Role, Branch_ID) "
         "VALUES (:id, :u, :h, :r, :b)", admin_rows)
    bulk("INSERT INTO Customer (Customer_ID, Name, Phone, Email, Password_Hash, Licence_No, Licence_Expiry, "
         "Discount_Flag, Created_At) VALUES (:id, :name, :phone, :email, :hash, :licence, :expiry, :flag, :created)",
         [dict(c, flag=c["completed"] >= policy.loyalty_tiers()[0][0]) for c in w.customers])
    bulk("INSERT INTO Vehicle (Vehicle_ID, Reg_No, Type, Seating_Cap, Fuel_Type, Year_Mfg, Mileage_KM, Next_Service_KM, "
         "Last_Service_Date, Per_KM_Price_Basic, Vehicle_Condition, Status, Branch_ID) VALUES (:id, :reg, :vtype, "
         ":seats, :fuel, :year, :mileage, :next_service, :last_service, :price, :condition, :status, :branch)",
         [vars(v) for v in w.vehicles])
    bulk("INSERT INTO Driver (Driver_ID, Name, Phone, Licence_No, Availability, Monthly_Salary, Joined_On, Branch_ID) "
         "VALUES (:id, :name, :phone, :licence, :availability, :salary, :joined, :branch)",
         [vars(d) for d in w.drivers])
    bulk("INSERT INTO Booking (Booking_ID, Customer_ID, Vehicle_ID, Pickup_Branch_ID, Drop_Branch_ID, Start_Date, "
         "End_Date, Est_KM, Driver_Requested, Est_Price, Quote_Ref, Status, Payment_Status, Created_At) VALUES "
         "(:Booking_ID, :Customer_ID, :Vehicle_ID, :Pickup_Branch_ID, :Drop_Branch_ID, :Start_Date, :End_Date, :Est_KM, "
         ":Driver_Requested, :Est_Price, :Quote_Ref, :Status, :Payment_Status, :Created_At)", w.bookings)
    bulk("INSERT INTO Trip (Trip_ID, Booking_ID, Driver_ID, Status, Start_Time, End_Time, Start_Odometer, End_Odometer, "
         "Distance_KM, Final_Price) VALUES (:Trip_ID, :Booking_ID, :Driver_ID, :Status, :Start_Time, :End_Time, "
         ":Start_Odometer, :End_Odometer, :Distance_KM, :Final_Price)", w.trips)
    bulk("INSERT INTO Rating (Rating_ID, Trip_ID, Customer_ID, Car_Score, Driver_Score, Value_Score, Comment_Ref, "
         "Created_At) VALUES (:Rating_ID, :Trip_ID, :Customer_ID, :Car_Score, :Driver_Score, :Value_Score, "
         ":Comment_Ref, :Created_At)", w.ratings)
    bulk("INSERT INTO Maintenance (Vehicle_ID, Service_Date, Service_Type, Cost, Odometer_At_Service, Remarks) "
         "VALUES (:Vehicle_ID, :Service_Date, :Service_Type, :Cost, :Odometer_At_Service, :Remarks)", w.maintenance)
    bulk("INSERT INTO Relocation_Plan (Resource_Type, Vehicle_ID, From_Branch_ID, To_Branch_ID, Planned_Date, "
         "Distance_KM, Cost, Reason, Status, Created_At, Decided_By, Executed_At) VALUES (:Resource_Type, :Vehicle_ID, "
         ":From_Branch_ID, :To_Branch_ID, :Planned_Date, :Distance_KM, :Cost, :Reason, :Status, :Created_At, "
         ":Decided_By, :Executed_At)", w.relocations)


def write_mongo(w: World) -> bool:
    db = mongo.get_db()
    if db is None:
        print("WARNING: MongoDB is not reachable; comments, quotes and lost demand were NOT written.")
        return False
    utc = timezone.utc

    def aware(doc: dict[str, Any]) -> dict[str, Any]:
        # Mongo stores datetimes as UTC; mark our naive-UTC values explicitly.
        out: dict[str, Any] = {}
        for k, v in doc.items():
            if isinstance(v, datetime):
                out[k] = v.replace(tzinfo=utc)
            elif isinstance(v, dict):
                out[k] = aware(v)
            else:
                out[k] = v
        return out

    if w.comments:
        ids = db.rating_comments.insert_many([aware(c) for c in w.comments]).inserted_ids
        refs = [{"cid": str(i), "rid": c["rating_id"]} for i, c in zip(ids, w.comments, strict=True)]
        bulk("UPDATE Rating SET Comment_Ref = :cid WHERE Rating_ID = :rid", refs)
    for i in range(0, len(w.quotes), 5000):
        db.quote_events.insert_many([aware(q) for q in w.quotes[i:i + 5000]])
    # booking.Quote_Ref -> the converted quote's id
    conv = list(db.quote_events.find({"converted": True}, {"_id": 1, "booking_id": 1}))
    bulk("UPDATE Booking SET Quote_Ref = :q WHERE Booking_ID = :b", [{"q": str(d["_id"]), "b": d["booking_id"]}
                                                                     for d in conv])
    if w.lost:
        db.lost_demand.insert_many([aware(x) for x in w.lost])
    db.seed_info.insert_one({"planted": w.planted, "created_at": datetime.now(utc)})
    return True


# ---------------------------------------------------------------- entry point
def generate(seed: int = 42, end_date: date | None = None, small: bool = False, days: int | None = None,
             customers: int | None = None) -> World:
    policy.clear_cache()
    rng = np.random.default_rng(seed)
    fake = Faker("en_IN")
    fake.seed_instance(seed)
    now = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
    sim_end = end_date or (now + IST).date() - timedelta(days=1)
    span = days or (120 if small else 547)
    sim_start = sim_end - timedelta(days=span)
    n_customers = customers or (300 if small else 1200)

    tc = {r["Type"]: (float(r["Base_Rate"]), float(r["Operating_Cost_Per_KM"]), float(r["Service_Reserve_Per_KM"]))
          for r in mysql.fetch_all("SELECT * FROM Vehicle_Type_Cost")}
    pol = PricePolicy.from_values(policy.num)
    branches = build_branches()
    vehicles = build_fleet(rng, branches, sim_start, {t: v[0] for t, v in tc.items()})
    drivers = build_drivers(rng, fake, branches, sim_start)
    planted = plant_problems(rng, vehicles, drivers, {t: v[0] for t, v in tc.items()})
    unusable = hash_password(secrets.token_hex(16))  # synthetic customers cannot log in
    world = World(branches, vehicles, drivers, build_customers(rng, fake, n_customers, sim_start, unusable),
                  planted=planted)

    wipe()
    admin_rows = [{"id": 1, "u": "admin", "h": hash_password(DEMO_PASSWORDS["admin"]), "r": "Admin", "b": None},
                  {"id": 2, "u": "staff_indiranagar", "h": hash_password(DEMO_PASSWORDS["staff_indiranagar"]),
                   "r": "BranchStaff", "b": ref.BRANCH_INDEX["Indiranagar"] + 1}]
    sim = Simulator(world, rng, pol, sim_start, sim_end, tc, now, admin_id=1)
    sim.run()
    # vehicles still on the road keep their pickup branch until the trip is completed
    for c in world.customers:  # nobody registers after their first booking
        first = min((b["Created_At"] for b in world.bookings if b["Customer_ID"] == c["id"]), default=None)
        if first is not None and c["created"] > first:
            c["created"] = first - timedelta(days=1)
    write_mysql(world, admin_rows)
    write_mongo(world)
    return world


def main() -> None:
    ap = argparse.ArgumentParser(description="Generate the synthetic data set")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--end-date", type=date.fromisoformat, default=None, help="last simulated day (default yesterday)")
    ap.add_argument("--small", action="store_true", help="120 days and 300 customers (fast, for tests)")
    args = ap.parse_args()
    w = generate(args.seed, args.end_date, args.small)
    completed = sum(1 for b in w.bookings if b["Status"] == "Completed")
    print(f"Generated {len(w.bookings)} bookings ({completed} completed), {len(w.ratings)} ratings, "
          f"{len(w.lost)} lost-demand events, {len(w.quotes)} quote events, {len(w.maintenance)} services, "
          f"{len(w.relocations)} historical relocations.")
    print(f"Planted problem cases: {w.planted}")


if __name__ == "__main__":
    main()
