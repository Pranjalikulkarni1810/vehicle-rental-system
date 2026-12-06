"""Automatic rehearsal of docs/DEMO.md (core flow only): runs every demo step through the real API,
checks what the audience should see, then resets the scenario.

    python -m app.seed.demo_rehearsal         (exit code 1 if a step does not behave)
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone
from typing import Any

os.environ.setdefault("SCHEDULER_ENABLED", "false")

from bson import ObjectId  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import mongo, mysql  # noqa: E402
from app.db.mysql import DbRuleError, call_proc  # noqa: E402
from app.main import app  # noqa: E402
from app.seed import scenario_demo as sd  # noqa: E402
from app.util import now_utc  # noqa: E402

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


def search(headers: dict[str, str], home: int, start: datetime, hours: int, driver: bool = False) -> list[Any]:
    r = client.post("/api/search", headers=headers, json={
        "vehicle_class": "FourWheeler", "pickup_branch_id": home, "drop_branch_id": home, "start": iso(start),
        "end": iso(start + timedelta(hours=hours)), "est_km": 60, "driver_requested": driver})
    r.raise_for_status()
    return list(r.json()["results"])


def book(headers: dict[str, str], result: dict[str, Any], driver: bool = False) -> dict[str, Any]:
    # like the web app (BookPage), repeat the driver choice of the search
    r = client.post("/api/bookings", headers=headers, json={"quote_ref": result["quote_ref"],
                                                            "vehicle_id": result["vehicle"]["id"],
                                                            "driver_requested": driver})
    r.raise_for_status()
    return dict(r.json())


def demo_car(results_: list[Any], cars: set[int]) -> dict[str, Any] | None:
    return next((r for r in results_ if r["vehicle"]["id"] in cars), None)


def main() -> int:
    s = sd.run()
    home = s["branches"]["home"]
    cars = {c["vehicle_id"] for c in s["cars"]}

    # 1 registration validation and the three logins
    bad = client.post("/api/auth/register", json={"name": "X", "phone": "12345", "email": "not-an-email",
                                                   "password": "short", "licence_no": "", "licence_expiry": "2020-01-01"})
    wrong = client.post("/api/auth/login", json={"email": sd.DEMO_EMAIL, "password": "Wrong@1234"})
    cust = login("/api/auth/login", email=sd.DEMO_EMAIL, password=sd.DEMO_PASSWORD)
    admin = login("/api/auth/admin/login", username="admin", password="Admin@1234")
    staff = login("/api/auth/admin/login", username="staff_bengaluru", password="Staff@1234")
    fields = {f["field"] for f in bad.json().get("error", {}).get("fields", [])}
    check("1 register + login", bad.status_code == 422 and {"email", "phone", "password"} <= fields
          and wrong.status_code == 401,
          f"invalid registration -> {bad.status_code} on {sorted(fields)}; wrong password -> {wrong.status_code}; "
          "customer, admin and staff logins OK")

    # 2 search with a price quote and a driver
    start = now_utc() + timedelta(minutes=70)
    res = search(cust, home, start, 3, driver=True)
    pick = demo_car(res, cars)
    check("2 search + quote", pick is not None and pick["price"] > 0 and bool(pick["quote_ref"])
          and bool(pick.get("driver_name")),
          f"{len(res)} results; demo car {pick['vehicle']['id'] if pick else '?'} at Rs {pick['price'] if pick else '?'} "
          f"with driver {pick.get('driver_name') if pick else '?'}")
    if pick is None:
        return finish()

    # 3 booking with driver (sp_create_booking, overlap check, driver assigned)
    bk = book(cust, pick, driver=True)
    check("3 book with driver", bk["status"] == "Reserved" and bk["driver_id"] is not None,
          f"booking {bk['booking_id']} {bk['status']}, trip {bk['trip_id']}, driver {bk['driver_name']}")

    # 4 staff start and complete with the final bill (sp_start_trip / sp_complete_trip)
    odo = int(mysql.scalar("SELECT Mileage_KM FROM Vehicle WHERE Vehicle_ID = :v", {"v": pick["vehicle"]["id"]}))
    st = client.post(f"/api/admin/trips/{bk['trip_id']}/start", headers=staff, json={"odometer": odo})
    done = client.post(f"/api/admin/trips/{bk['trip_id']}/complete", headers=staff,
                       json={"end_odometer": odo + 55, "drop_branch_id": home})
    out = done.json() if done.status_code == 200 else {}
    check("4 start + complete", st.status_code == 200 and done.status_code == 200 and out.get("status") == "Completed"
          and float(out.get("final_price") or 0) > 0,
          f"start {st.status_code}, complete {done.status_code}: {out.get('distance_km')} km, "
          f"final bill Rs {out.get('final_price')}")

    # 5 rating with a comment stored in MongoDB
    rt = client.post("/api/ratings", headers=cust, json={"trip_id": bk["trip_id"], "car_score": 5, "driver_score": 4,
                                                          "value_score": 4, "comment": "Clean car, polite driver."})
    rj = rt.json() if rt.status_code == 201 else {}
    db = mongo.get_db()
    doc = db.rating_comments.find_one({"_id": ObjectId(rj["comment_ref"])}) if db is not None and rj.get("comment_ref") \
        else None
    in_mysql = mysql.scalar("SELECT Comment_Ref FROM Rating WHERE Rating_ID = :r", {"r": rj.get("rating_id")})
    check("5 rate + comment", rt.status_code == 201 and doc is not None and doc["rating_id"] == rj["rating_id"]
          and in_mysql == rj["comment_ref"],
          f"rating {rj.get('rating_id')} in MySQL, comment {rj.get('comment_ref')} in MongoDB "
          f"(sentiment {doc['sentiment']['label'] if doc else '?'})")

    # 6 cancel a booking
    later = search(cust, home, start + timedelta(days=2), 5)
    pick2 = demo_car(later, cars)
    cancelled: dict[str, Any] = {}
    if pick2:
        bk2 = book(cust, pick2)
        c = client.post(f"/api/bookings/{bk2['booking_id']}/cancel", headers=cust)
        cancelled = c.json() if c.status_code == 200 else {}
    check("6 cancel", cancelled.get("status") == "Cancelled",
          f"booking {cancelled.get('booking_id')} -> {cancelled.get('status')} (fee Rs {cancelled.get('cancellation_fee')})")

    # 7 branch-restricted staff
    # a booking of the demo customer at another branch (removed again by the reset)
    b0 = start + timedelta(days=1)
    b1 = b0 + timedelta(hours=4)
    car = mysql.fetch_one(
        "SELECT v.Vehicle_ID, v.Branch_ID FROM v_vehicle_status v WHERE v.Status = 'Available' AND v.Branch_ID <> :h "
        "AND NOT EXISTS (SELECT 1 FROM Booking k WHERE k.Vehicle_ID = v.Vehicle_ID AND k.Status IN ('Reserved','Active') "
        "                AND k.Start_Date < :e AND k.End_Date > :s) "
        "AND NOT EXISTS (SELECT 1 FROM Booking k WHERE k.Vehicle_ID = v.Vehicle_ID AND k.Start_Date = :s) "
        "ORDER BY v.Vehicle_ID LIMIT 1", {"h": home, "s": b0, "e": b1})
    other = None
    if car:
        bid = call_proc("sp_create_booking", [s["demo_customer"]["customer_id"], car["Vehicle_ID"], car["Branch_ID"],
                                              car["Branch_ID"], b0, b1, 40, False, None, 800, None], 1)[0]
        other = mysql.fetch_one("SELECT t.Trip_ID, b.Pickup_Branch_ID FROM Trip t JOIN Booking b "
                                "ON b.Booking_ID = t.Booking_ID WHERE b.Booking_ID = :b", {"b": bid})
    st2 = client.post(f"/api/admin/trips/{other['Trip_ID']}/start", headers=staff, json={"odometer": 0}) if other \
        else None
    lst = client.get("/api/admin/bookings", headers=staff, params={"branch_id": other["Pickup_Branch_ID"]}) if other \
        else None
    adm = client.get("/api/admin/bookings", headers=admin, params={"branch_id": other["Pickup_Branch_ID"]}) if other \
        else None
    old = mysql.scalar("SELECT Contact_No FROM Branch WHERE Branch_ID = :b", {"b": home})
    edit = client.patch(f"/api/admin/branches/{home}", headers=admin, json={"contact_no": "+91-7999999999"})
    back = client.patch(f"/api/admin/branches/{home}", headers=admin, json={"contact_no": old})
    staff_edit = client.patch(f"/api/admin/branches/{home}", headers=staff, json={"contact_no": "+91-7999999998"})
    codes = [x.status_code if x is not None else None for x in (st2, lst, adm)]
    codes += [edit.status_code, back.status_code, staff_edit.status_code]
    check("7 staff branch", codes == [403, 403, 200, 200, 200, 403] and st2 is not None
          and st2.json()["error"]["code"] == "WRONG_BRANCH",
          f"staff start/list at another branch -> {codes[0]}/{codes[1]}, admin list -> {codes[2]}; "
          f"admin edits branch contact -> {codes[3]} (restored {codes[4]}), staff edit -> {codes[5]}")

    # 8 integrity in SQL: double booking and rating an unfinished trip
    t0 = start + timedelta(days=3)
    t1 = t0 + timedelta(hours=6)
    errs: list[str] = []
    try:
        for _ in range(2):  # the first booking succeeds, the identical second one must be refused
            call_proc("sp_create_booking", [s["demo_customer"]["customer_id"], min(cars), home, home, t0, t1, 50,
                                            False, None, 900, None], 1)
    except DbRuleError as exc:
        errs.append(exc.code)
    try:
        mysql.execute("INSERT INTO Rating (Trip_ID, Customer_ID, Car_Score, Value_Score) "
                      "SELECT t.Trip_ID, b.Customer_ID, 5, 5 FROM Trip t JOIN Booking b ON b.Booking_ID = t.Booking_ID "
                      "WHERE t.Status = 'Scheduled' LIMIT 1")
    except DbRuleError as exc:
        errs.append(exc.code)
    check("8 integrity", errs == ["VEHICLE_OVERLAP", "RATING_NOT_ALLOWED"], f"database refused with {errs}")

    # 9 profile update (PATCH /api/auth/me): same rules as registration, licence read-only, reset restores it
    p1 = client.patch("/api/auth/me", headers=cust, json={"name": "Demo Customer Edited", "email": "demo.edit@rental.test"})
    clash = client.patch("/api/auth/me", headers=cust, json={"email": "customer1@example.com"})
    lic = client.patch("/api/auth/me", headers=cust, json={"licence_no": "KA0199999999"})
    relogin = client.post("/api/auth/login", json={"email": "demo.edit@rental.test", "password": sd.DEMO_PASSWORD})
    check("9 profile", p1.status_code == 200 and p1.json()["name"] == "Demo Customer Edited"
          and clash.status_code == 409 and lic.status_code == 422 and relogin.status_code == 200,
          f"edit -> {p1.status_code}, taken email -> {clash.status_code} "
          f"{clash.json().get('error', {}).get('code')}, licence change -> {lic.status_code}, "
          f"login with new email -> {relogin.status_code}")
    return finish()


def finish() -> int:
    sd.run()  # leave the scenario fresh for the real demo (also undoes the profile edit of step 9)
    row = mysql.fetch_one("SELECT Name, Email FROM Customer WHERE Licence_No = :l", {"l": sd.DEMO_LICENCE})
    check("reset", row is not None and (row["Name"], row["Email"]) == (sd.DEMO_NAME, sd.DEMO_EMAIL),
          f"demo customer after reset: {row['Name'] if row else '?'} <{row['Email'] if row else '?'}>")
    failed = [n for n, ok, _ in results if not ok]
    print("Demo rehearsal: " + ("ALL STEPS PASS" if not failed else f"FAILED: {', '.join(failed)}"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
