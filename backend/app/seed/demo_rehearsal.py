"""Automatic rehearsal of docs/DEMO.md: runs all 7 demo steps through the real API,
checks what the audience should see, then resets the scenario.

    python -m app.seed.demo_rehearsal         (exit code 1 if a step does not behave)
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone
from typing import Any

os.environ.setdefault("SCHEDULER_ENABLED", "false")

from fastapi.testclient import TestClient  # noqa: E402

from app.db import mysql  # noqa: E402
from app.db.mysql import DbRuleError, call_proc  # noqa: E402
from app.main import app  # noqa: E402
from app.seed import scenario_demo as sd  # noqa: E402

client = TestClient(app)
results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str) -> None:
    results.append((name, ok, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")


def login(path: str, **body: str) -> dict[str, str]:
    r = client.post(path, json=body)
    r.raise_for_status()
    return {"Authorization": f"Bearer {r.json()['token']}"}


def iso(dt: datetime) -> str:
    return dt.replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")


def search(headers: dict[str, str], **body: Any) -> dict[str, Any]:
    r = client.post("/api/search", headers=headers, json=body)
    r.raise_for_status()
    return r.json()


def branch_search(headers: dict[str, str], day: str, branch: int) -> dict[str, Any]:
    d = datetime.fromisoformat(day).date()
    return search(headers, vehicle_class="FourWheeler", pickup_branch_id=branch, drop_branch_id=branch,
                  start=iso(sd.local(d, 10)), end=iso(sd.local(d, 18)), est_km=120)


def main() -> int:
    s = sd.run()
    admin = login("/api/auth/admin/login", username="admin", password="Admin@1234")
    staff = login("/api/auth/admin/login", username="staff_bengaluru", password="Staff@1234")
    cust = login("/api/auth/login", email=sd.DEMO_EMAIL, password=sd.DEMO_PASSWORD)

    # 1 stock-out and relocation
    short, home = s["branches"]["short"], s["branches"]["home"]
    before = branch_search(cust, s["demo_day"], short)["results"]
    gen = client.post("/api/admin/relocation-plans/generate", headers=admin, json={}).json()
    plans = [p for p in client.get("/api/admin/relocation-plans", headers=admin).json()["items"]
             if p["status"] == "Proposed" and p["to_branch_id"] == short and p["resource_type"] == "Vehicle"]
    for p in plans:
        client.post(f"/api/admin/relocation-plans/{p['plan_id']}/approve", headers=admin).raise_for_status()
        client.post(f"/api/admin/relocation-plans/{p['plan_id']}/execute", headers=admin).raise_for_status()
    after = branch_search(cust, s["demo_day"], short)["results"]
    # "2 free" is for the whole day; a car busy only early in the morning can still show for 10:00-18:00
    check("1 relocation", len(before) <= 3 and len(plans) > 0 and len(after) == len(before) + len(plans),
          f"{sd.STOCKOUT_CITY} results {len(before)} -> {len(after)} after {len(plans)} executed moves "
          f"(unmet {gen['unmet_before']} -> {gen['unmet_after']}, cost Rs {gen['total_cost']})")

    # 2 dynamic price: the same vehicle on a busy and a quiet day
    busy = {r["vehicle"]["id"]: r for r in after}
    quiet = {r["vehicle"]["id"]: r for r in branch_search(cust, s["quiet_day"], short)["results"]}
    common = sorted(set(busy) & set(quiet))
    if common:
        b, q = busy[common[0]], quiet[common[0]]
        check("2 dynamic price", b["price"] > q["price"],
              f"vehicle {common[0]}: busy day Rs {b['price']} (x{b['price_breakdown']['demand_multiplier']}) vs "
              f"quiet day Rs {q['price']} (x{q['price_breakdown']['demand_multiplier']})")
    else:
        check("2 dynamic price", False, "no vehicle available on both days")

    # 3 loyalty: 2 trips -> book, start, complete a third -> 3 % next time
    stats = client.get("/api/me/stats", headers=cust).json()
    start = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0) + timedelta(minutes=70)
    res = search(cust, vehicle_class="FourWheeler", pickup_branch_id=home, drop_branch_id=home,
                 start=iso(start), end=iso(start + timedelta(hours=3)), est_km=60)["results"]
    pick = next(r for r in res if r["vehicle"]["id"] != s["bad_sedan"]["vehicle_id"])
    bk = client.post("/api/bookings", headers=cust, json={"quote_ref": pick["quote_ref"],
                                                          "vehicle_id": pick["vehicle"]["id"]}).json()
    odo = int(mysql.scalar("SELECT Mileage_KM FROM Vehicle WHERE Vehicle_ID = :v", {"v": pick["vehicle"]["id"]}))
    client.post(f"/api/admin/trips/{bk['trip_id']}/start", headers=staff, json={"odometer": odo}).raise_for_status()
    client.post(f"/api/admin/trips/{bk['trip_id']}/complete", headers=staff,
                json={"end_odometer": odo + 55, "drop_branch_id": home}).raise_for_status()
    stats2 = client.get("/api/me/stats", headers=cust).json()
    again = search(cust, vehicle_class="FourWheeler", pickup_branch_id=home, drop_branch_id=home,
                   start=iso(start + timedelta(days=2)), end=iso(start + timedelta(days=2, hours=5)), est_km=60)
    check("3 loyalty", stats["previous_trips"] == 2 and stats["loyalty_discount"] == 0
          and stats2["previous_trips"] == 3 and abs(again["loyalty_rate"] - 0.03) < 1e-9,
          f"trips {stats['previous_trips']} -> {stats2['previous_trips']}, discount now {again['loyalty_rate']:.0%}")

    # 4 bad vehicle: two low ratings -> Maintenance, hidden, flagged; service brings it back
    vid = s["bad_sedan"]["vehicle_id"]
    status = []
    for trip in s["bad_sedan"]["demo_trip_ids"]:
        client.post("/api/ratings", headers=cust, json={"trip_id": trip, "car_score": 1, "value_score": 3,
                                                        "comment": "Brakes felt weak and the car was dirty."}
                    ).raise_for_status()
        status.append(mysql.scalar("SELECT Status FROM Vehicle WHERE Vehicle_ID = :v", {"v": vid}))
    sedans = search(cust, vehicle_type="Sedan", pickup_branch_id=home, drop_branch_id=home,
                    start=iso(start + timedelta(days=3)), end=iso(start + timedelta(days=3, hours=6)), est_km=50)
    hidden = vid not in [r["vehicle"]["id"] for r in sedans["results"]]
    flag = mysql.scalar("SELECT COUNT(*) FROM Entity_Flag WHERE Entity_ID = :v AND Entity_Type = 'Vehicle' "
                        "AND Flag_Type = 'NeedsService' AND Status = 'Open'", {"v": vid})
    client.post("/api/admin/maintenance", headers=admin, json={"vehicle_id": vid, "service_type": "Repair",
                                                               "cost": 4200}).raise_for_status()
    back = mysql.scalar("SELECT Status FROM Vehicle WHERE Vehicle_ID = :v", {"v": vid})
    check("4 bad vehicle", status == ["Available", "Maintenance"] and hidden and flag == 1 and back == "Available",
          f"status after each rating {status}, hidden from search={hidden}, open flag={flag}, after service={back}")

    # 5 over-priced hatchback: one rule run cuts 0.05, the next does not cut again
    hv = (s["overpriced_hatchback"] or {}).get("vehicle_id")
    if hv:
        from app.services import rating_rules

        rating_rules.run_vehicle(hv)
        m1 = float(mysql.scalar("SELECT Rating_Price_Multiplier FROM Vehicle WHERE Vehicle_ID = :v", {"v": hv}))
        rating_rules.run_vehicle(hv)
        m2 = float(mysql.scalar("SELECT Rating_Price_Multiplier FROM Vehicle WHERE Vehicle_ID = :v", {"v": hv}))
        check("5 over-priced", abs(m1 - 0.95) < 1e-9 and m2 == m1, f"multiplier 1.000 -> {m1:.3f} -> {m2:.3f}")

    # 6 driver: the poorly rated driver is not chosen
    poor = s["poor_driver"]
    withd = search(cust, vehicle_class="FourWheeler", pickup_branch_id=home, drop_branch_id=home,
                   start=iso(start + timedelta(days=4)), end=iso(start + timedelta(days=4, hours=8)), est_km=80,
                   driver_requested=True)
    chosen = withd["results"][0]["driver_name"] if withd["results"] else None
    check("6 driver", poor is not None and chosen is not None and chosen != poor["Name"],
          f"{poor['Name'] if poor else '?'} has priority {poor['Priority_Weight'] if poor else '?'}; chosen: {chosen}")

    # 7 integrity in SQL: double booking and rating an unfinished trip
    d7 = datetime.fromisoformat(s["demo_day"]).date() + timedelta(days=2)
    t0, t1 = sd.local(d7, 9), sd.local(d7, 15)
    free = search(cust, vehicle_class="FourWheeler", pickup_branch_id=short, drop_branch_id=short,
                  start=iso(t0), end=iso(t1), est_km=50)["results"]
    codes = []
    if free:  # the first booking succeeds, the identical second one must be refused
        try:
            for _ in range(2):
                call_proc("sp_create_booking", [s["demo_customer"]["customer_id"], free[0]["vehicle"]["id"], short,
                                                short, t0, t1, 50, False, None, 900, None], 1)
        except DbRuleError as exc:
            codes.append(exc.code)
    try:
        mysql.execute("INSERT INTO Rating (Trip_ID, Customer_ID, Car_Score, Value_Score) "
                      "SELECT t.Trip_ID, b.Customer_ID, 5, 5 FROM Trip t JOIN Booking b ON b.Booking_ID = t.Booking_ID "
                      "WHERE t.Status = 'Scheduled' LIMIT 1")
    except DbRuleError as exc:
        codes.append(exc.code)
    check("7 integrity", codes == ["VEHICLE_OVERLAP", "RATING_NOT_ALLOWED"], f"database refused with {codes}")

    sd.run()  # leave the scenario fresh for the real demo
    failed = [n for n, ok, _ in results if not ok]
    print("Demo rehearsal: " + ("ALL STEPS PASS" if not failed else f"FAILED: {', '.join(failed)}"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
