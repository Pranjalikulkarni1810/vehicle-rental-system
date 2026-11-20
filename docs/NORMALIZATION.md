# Normalization: from one rental sheet (UNF) to 8 BCNF tables

> **Note for the team:** the specification gave us the final 8 tables (our normalization result) but not
> the worksheet. This file reconstructs the steps so that they end at exactly those 8 tables and explains
> every decision. If your own worksheet used different intermediate names, keep your version for the
> viva; the final tables, keys and functional dependencies below are what the database implements.

## Step 0 – Unnormalized form (UNF)

The company's original paper/spreadsheet "rental record" kept everything about one rental in one row,
with repeating groups for ratings and services:

```
RENTAL(Booking_No, Customer_Name, Customer_Phone, Customer_Email, Licence_No, Licence_Expiry,
       Vehicle_Reg_No, Vehicle_Type, Seats, Fuel, Year, Mileage, Next_Service_KM, Last_Service_Date,
       Rate_Per_KM, Condition, Vehicle_Age, KMs_To_Service,
       Pickup_Branch_Name, Pickup_Address, Pickup_Phone, Drop_Branch_Name, Drop_Address, Drop_Phone,
       Start, End, Est_KM, Driver_Name, Driver_Phone, Driver_Licence, Driver_Salary,
       Actual_Start, Actual_End, Odometer_Out, Odometer_In, Distance, Final_Price, Status,
       { Car_Stars, Driver_Stars, Value_Stars, Comment },                 -- repeating group
       { Service_Date, Service_Type, Service_Cost, Service_Remarks } )    -- repeating group
```

Problems: the same customer, vehicle, branch and driver details are copied into every rental (update
anomalies), a vehicle that was never rented cannot be stored (insertion anomaly), and deleting a rental can
delete the only copy of a driver's phone number (deletion anomaly).

## Step 1 – First normal form (1NF): atomic values, no repeating groups

- Split composite/repeating groups into their own relations: **Rating** (one per trip) and **Maintenance**
  (many per vehicle).
- Give every relation a key: surrogate keys `Booking_ID`, `Rating_ID`, `Maint_ID`.
- Remove **derived** attributes that depend on "today" or on other rows: `Vehicle_Age`, `KMs_To_Service`,
  `Days_To_Service`, previous-trip counts, driver trips this month. They become **views** (Step 5).

## Step 2 – Second normal form (2NF): no partial dependencies

In the 1NF rental relation the natural key was the composite (`Vehicle_Reg_No`, `Start`), the business
rule "one car cannot start two rentals at the same moment". Many attributes depended on only part of it:

| Partial dependency | Moved to |
|---|---|
| `Vehicle_Reg_No → Type, Seats, Fuel, Year, Mileage, Next_Service_KM, Last_Service_Date, Rate_Per_KM, Condition` | **Vehicle** (surrogate key `Vehicle_ID`, `Reg_No` stays UNIQUE) |

The pair (`Vehicle_ID`, `Start_Date`) is kept as a **candidate key** of Booking: `UNIQUE(Vehicle_ID, Start_Date)`.

## Step 3 – Third normal form (3NF): no transitive dependencies

| Transitive dependency (via a non-key attribute) | Fix |
|---|---|
| `Booking → Customer_Email → Name, Phone, Licence…` | **Customer** table; Booking keeps only `Customer_ID` |
| `Booking → Pickup_Branch_Name → Address, Phone, Capacities…` (and the same for the drop branch) | **Branch** table; Booking keeps `Pickup_Branch_ID`, `Drop_Branch_ID` |
| `Booking → Driver_Licence → Driver_Name, Phone, Salary…` | **Driver** table |
| `Booking → actual times, odometers, distance, final price, driver` (facts about the *execution*, not the reservation) | **Trip** table, 1:1 with Booking (`Trip.Booking_ID` UNIQUE) |

Splitting Booking (the plan) from Trip (what really happened) also removes NULL-heavy columns from Booking
and lets a cancelled booking exist without trip facts.

## Step 4 – Boyce–Codd normal form (BCNF): every determinant is a candidate key

| Table | Functional dependencies (determinant → …) | Candidate keys | BCNF? |
|---|---|---|---|
| Branch | `Branch_ID → all`; `Branch_Name → Branch_ID` | `Branch_ID`, `Branch_Name` | ✓ |
| Customer | `Customer_ID → all`; `Email → Customer_ID`; `Phone → Customer_ID`; `Licence_No → Customer_ID` | `Customer_ID`, `Email`, `Phone`, `Licence_No` | ✓ |
| Vehicle | `Vehicle_ID → all`; `Reg_No → Vehicle_ID` | `Vehicle_ID`, `Reg_No` | ✓ |
| Driver | `Driver_ID → all`; `Licence_No → Driver_ID` | `Driver_ID`, `Licence_No` | ✓ |
| Booking | `Booking_ID → all`; `(Vehicle_ID, Start_Date) → Booking_ID` | `Booking_ID`, `(Vehicle_ID, Start_Date)` | ✓ |
| Trip | `Trip_ID → all`; `Booking_ID → Trip_ID` | `Trip_ID`, `Booking_ID` | ✓ |
| Rating | `Rating_ID → all`; `Trip_ID → Rating_ID` | `Rating_ID`, `Trip_ID` | ✓ |
| Maintenance | `Maint_ID → all` | `Maint_ID` | ✓ |

**One BCNF trap we avoided:** the vehicle's *type* determines its operating cost and service reserve per km
(`Type → Operating_Cost_Per_KM, Service_Reserve_Per_KM, Base_Rate`). Storing those costs in Vehicle would
create `Vehicle_ID → Type → Operating_Cost` (a transitive dependency, and `Type` is not a key of Vehicle).
So they live in the support table **Vehicle_Type_Cost(Type PK, …)**. `Vehicle.Per_KM_Price_Basic` stays
in Vehicle because each car may be priced differently (it is *not* determined by Type).

**One attribute to be ready to defend:** `Customer.Discount_Flag` can be computed from the number of
completed trips, so strictly it is derived. It is in the specification's BCNF table, so we kept it as a
cached flag maintained only by `sp_complete_trip` (a single writer). The authoritative value is the view
`v_customer_stats.Loyalty_Discount`.

## Step 5 – Derived values as views

| Was in UNF | Now |
|---|---|
| `Vehicle_Age`, `KMs_To_Service`, `Days_To_Service` | `v_vehicle_status` |
| previous trips, total spent, loyalty discount | `v_customer_stats` (uses `fn_loyalty_discount`) |
| driver trips / hours this month | `v_driver_month_load` |
| stock per branch | `v_branch_stock` |
| monthly profit | `v_profit_monthly` |

Storing these would make them go stale every day (age, days to service) or after every trip.

## The 8 BCNF tables (final)

```
Branch(Branch_ID PK, Branch_Name UK, City, Address, Latitude, Longitude, Contact_No,
       Capacity_TwoWheeler, Capacity_FourWheeler, Capacity_Driver)
Customer(Customer_ID PK, Name, Phone UK, Email UK, Password_Hash, Licence_No UK, Licence_Expiry,
         Discount_Flag, Created_At)
Vehicle(Vehicle_ID PK, Reg_No UK, Type, Seating_Cap, Fuel_Type, Year_Mfg, Mileage_KM, Next_Service_KM,
        Last_Service_Date, Per_KM_Price_Basic, Vehicle_Condition, Rating_Price_Multiplier, Status,
        Branch_ID FK→Branch)
Driver(Driver_ID PK, Name, Phone, Licence_No UK, Availability, Monthly_Salary, Priority_Weight, Status,
       Joined_On, Branch_ID FK→Branch)
Booking(Booking_ID PK, Customer_ID FK, Vehicle_ID FK, Pickup_Branch_ID FK, Drop_Branch_ID FK, Start_Date,
        End_Date, Est_KM, Driver_Requested, Est_Price, Quote_Ref, Status, Payment_Status, Created_At,
        UK(Vehicle_ID, Start_Date))
Trip(Trip_ID PK, Booking_ID FK UK, Driver_ID FK NULL, Status, Start_Time, End_Time, Start_Odometer,
     End_Odometer, Distance_KM, Final_Price)
Rating(Rating_ID PK, Trip_ID FK UK, Customer_ID FK, Car_Score, Driver_Score NULL, Value_Score, Comment_Ref,
       Created_At)
Maintenance(Maint_ID PK, Vehicle_ID FK, Service_Date, Service_Type, Cost, Odometer_At_Service, Remarks)
```

Support tables (not part of the normalization exercise, also in BCNF): Admin_User, Policy,
Vehicle_Type_Cost, Relocation_Plan, Demand_Forecast, Price_Factor, Entity_Flag, ML_Model_Run.
The exact SQL is in [`db/schema.sql`](../db/schema.sql).
