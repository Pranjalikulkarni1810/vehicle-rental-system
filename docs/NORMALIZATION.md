# Normalization of the team dataset (and how the app implements it)

The team dataset (`data/dataset/`, 8 tables: BRANCH 20, CUSTOMER 5,000, VEHICLE 400, DRIVER 200,
BOOKING 50,000, TRIP 35,000, MAINTENANCE 2,000, RATING 25,000) was normalized in the separate folder
`vehicle-rental-normalization/` (SQL scripts plus the 2-page submission `Normalization_Component6.pdf`).
Every number below was produced by those scripts on the original data. This file summarises the result
and shows where each decision appears in this application's schema (`db/schema.sql`).

## 1. Method

1. Load the data as given.
2. Test each candidate functional dependency on the data: `X → Y` holds when
   `GROUP BY X HAVING COUNT(DISTINCT Y) > 1` returns nothing.
3. Keep only dependencies that are **business rules**; a pattern that happens to be true in today's rows is
   not an FD.
4. Check 1NF, 2NF, 3NF and BCNF, decompose where needed, and prove the decomposition lossless with `EXCEPT`
   in both directions.

## 2. Functional dependencies found

| Table | Dependency | Evidence | Business rule? |
|---|---|---|---|
| BRANCH | `Branch_ID → all`; `Branch_Name → Branch_ID` | 20 distinct names | yes (candidate key) |
| BRANCH | `Address` contains `City` | all 20 addresses end with the city | non-atomic value |
| CUSTOMER | `Customer_ID → all`; `Email`, `Phone`, `Licence_No → Customer_ID` | 5,000 distinct each | yes |
| VEHICLE | `Vehicle_ID → all`; `Reg_No → Vehicle_ID` | 400 distinct | yes |
| VEHICLE | **`Type → Seating_Cap`** | each of the 5 types has one seat count | **yes**: seats belong to the type |
| VEHICLE | `Type → Base_Rate`? | no (85 different rates for Hatchback alone) | — |
| DRIVER | `Driver_ID → all`; `Licence_No → Driver_ID` | 200 distinct | yes |
| BOOKING | `Vehicle_ID → Pickup_Branch_ID` | true on all 50,000 rows | **no** (see §4) |
| TRIP | `Booking_ID → Trip_ID` | 35,000 distinct | yes (1:1) |
| RATING | `Trip_ID → Rating_ID`; `Trip_ID → Customer_ID` via BOOKING | 25,000 / 25,000 match | yes |

## 3. Normal-form check

- **1NF.** No repeating groups, but `BRANCH.Address` ("12 Main Road, Bengaluru") repeats the city that is
  already in `City`. **Fix:** keep only the street part. In the app, `Branch.Address` holds the street and
  `City` the city.
- **2NF.** Every table has a single-column primary key, so there can be no partial dependency.
- **3NF.** `Vehicle_ID → Type → Seating_Cap` is transitive: "a Sedan has 5 seats" was stored 102 times
  (update, insertion and deletion anomalies). **Fix:** new table **`Vehicle_Type(Type PK, Seating_Cap)`**;
  `Vehicle.Type` is a foreign key to it and `Vehicle` no longer stores seats.
- **BCNF.** After these fixes every determinant is a candidate key.

In the app, `Vehicle_Type` also holds the other facts that belong to a type (`Vehicle_Class`, `Base_Rate`,
`Operating_Cost_Per_KM`, `Service_Reserve_Per_KM`; the costs are our assumptions). All are determined by
`Type`, the key, so the table stays in BCNF. Each vehicle's own price (`Per_KM_Price_Basic`) stays in
`Vehicle`, because it is **not** determined by the type.

## 4. Decisions to be ready to defend

1. **`Vehicle_ID → Pickup_Branch_ID` is not decomposed.** It holds on every row only because the dataset
   happens to start every booking at the car's home branch. 21 % of bookings are one-way, so a car's next
   booking can start elsewhere. An FD must hold for every valid state, not just today's rows.
2. **`RATING.Customer_ID` is a controlled redundancy.** It is derivable (Trip → Booking → Customer). The
   normalization worksheet removes it and derives it with a view. The application keeps the column so the
   ratings pages and rules need no extra join, and protects it with the trigger
   `trg_rating_only_after_completion` (`db/triggers.sql`), which refuses a rating unless the trip is
   completed **and** the customer is the one who booked. So the two copies cannot disagree.
3. **`Customer.Discount_Flag` is kept.** In the dataset it is not derived from completed bookings (both
   groups average about 7), so it is an independent fact. In the app it is maintained only by
   `sp_complete_trip`; the authoritative loyalty rate is the view `v_customer_stats`.

## 5. Derived values are views, not columns

| Value | View |
|---|---|
| vehicle age, km / days to service, seats, class | `v_vehicle_status` (joins `Vehicle_Type`) |
| previous trips, total spent, loyalty discount | `v_customer_stats` |
| driver trips / hours this month | `v_driver_month_load` |
| stock per branch | `v_branch_stock` |
| monthly profit | `v_profit_monthly` |

## 6. Final tables in the application

```
Branch(Branch_ID PK, Branch_Name UK, City, Address /*street*/, Latitude, Longitude, Contact_No UK,
       Capacity_TwoWheeler, Capacity_FourWheeler, Capacity_Driver)
Customer(Customer_ID PK, Name, Phone UK, Email UK, Password_Hash, Licence_No UK, Licence_Expiry NULL,
         Discount_Flag, Created_At)
Vehicle_Type(Type PK, Vehicle_Class, Seating_Cap, Base_Rate, Operating_Cost_Per_KM, Service_Reserve_Per_KM)
Vehicle(Vehicle_ID PK, Reg_No UK, Type FK→Vehicle_Type, Fuel_Type NULL, Year_Mfg NULL, Mileage_KM,
        Next_Service_KM, Last_Service_Date, Per_KM_Price_Basic, Vehicle_Condition, Rating_Price_Multiplier,
        Status, Branch_ID FK→Branch)
Driver(Driver_ID PK, Name, Phone NULL, Licence_No UK, Availability, Monthly_Salary, Priority_Weight, Status,
       Joined_On, Branch_ID FK→Branch)
Booking(Booking_ID PK, Customer_ID FK, Vehicle_ID FK, Pickup_Branch_ID FK, Drop_Branch_ID FK, Start_Date,
        End_Date, Est_KM, Driver_Requested, Est_Price, Quote_Ref, Status, Payment_Status, Created_At,
        UK(Vehicle_ID, Start_Date))
Trip(Trip_ID PK, Booking_ID FK UK, Driver_ID FK NULL, Status, Start_Time, End_Time, Start_Odometer,
     End_Odometer, Distance_KM, Final_Price)
Rating(Rating_ID PK, Trip_ID FK UK, Customer_ID FK, Car_Score, Driver_Score NULL, Value_Score, Comment_Ref UK NULL,
       Created_At)
Maintenance(Maint_ID PK, Vehicle_ID FK, Service_Date, Service_Type, Cost, Odometer_At_Service, Remarks)
```

Columns the application needs beyond the dataset (coordinates, capacities, odometers, salary, …) are
filled by the importer in one documented way each (README §5). Support tables (also BCNF): Admin_User,
Policy, Relocation_Plan, Demand_Forecast, Price_Factor, Entity_Flag, ML_Model_Run.

Every candidate key is declared: Branch_Name and Contact_No (Branch); Email, Phone, Licence_No (Customer); Reg_No
(Vehicle); Licence_No (Driver); (Vehicle_ID, Start_Date) (Booking); Booking_ID (Trip); Trip_ID and Comment_Ref
(Rating). Format CHECK constraints are listed in ER.md.

## 7. What normalization cannot fix

Rules that compare **different rows** need triggers or procedures. In the dataset: 9,569 pairs of live
bookings of the same car overlap and 25,704 pairs of trips share a driver at the same time. The importer
cancels overlapping **future** bookings (3,248 on a 2026-12-07 import; past-start reservations become no-shows first); past driver overlaps are kept as recorded history (loaded
with `@legacy_import`) and reported as warnings. For every **new** booking and trip, `sp_create_booking`
(`SELECT … FOR UPDATE`) and the trip triggers refuse overlaps.
