# ER diagram

The 8 dataset tables plus `Vehicle_Type` (split off by the normalization: Type → Seating_Cap) are the BCNF
result (see [NORMALIZATION.md](NORMALIZATION.md)).
The rest are support tables. `PK` = primary key, `FK` = foreign key, `UK` = unique.
MongoDB collections (not relational) are listed at the end.

```mermaid
erDiagram
    Branch ||--o{ Vehicle : "parks (current branch)"
    Branch ||--o{ Driver : "home branch"
    Branch ||--o{ Booking : "pickup"
    Branch ||--o{ Booking : "drop"
    Customer ||--o{ Booking : makes
    Vehicle ||--o{ Booking : "is booked in"
    Booking ||--|| Trip : "has exactly one"
    Driver |o--o{ Trip : drives
    Trip ||--o| Rating : "rated once"
    Customer ||--o{ Rating : gives
    Vehicle ||--o{ Maintenance : "is serviced"
    Vehicle_Type ||--o{ Vehicle : "seats, class, rates by Type"
    Branch |o--o{ Admin_User : "staff work at"
    Branch ||--o{ Relocation_Plan : "from"
    Branch ||--o{ Relocation_Plan : "to"
    Vehicle |o--o{ Relocation_Plan : "moves"
    Driver |o--o{ Relocation_Plan : "moves"
    ML_Model_Run |o--o{ Relocation_Plan : "proposed by"
    ML_Model_Run |o--o{ Demand_Forecast : "produced by"
    Admin_User |o--o{ Relocation_Plan : "decided by"
    Branch ||--o{ Demand_Forecast : "for"
    Branch ||--o{ Price_Factor : "for"
    Relocation_Plan ||--o{ Relocation_Deal : "offered as"
    Booking |o--o| Relocation_Deal : "taken by"
    Admin_User |o--o{ Relocation_Deal : "offered by"
    Vehicle ||--o{ Service_Request : "complaints about"

    Branch {
        int Branch_ID PK
        varchar Branch_Name UK
        varchar City
        varchar Address
        decimal Latitude
        decimal Longitude
        varchar Contact_No UK
        int Capacity_TwoWheeler
        int Capacity_FourWheeler
        int Capacity_Driver
    }
    Customer {
        int Customer_ID PK
        varchar Name
        varchar Phone UK
        varchar Email UK
        varchar Password_Hash
        varchar Licence_No UK
        date Licence_Expiry "nullable"
        bool Discount_Flag
        datetime Created_At
    }
    Vehicle {
        int Vehicle_ID PK
        varchar Reg_No UK
        varchar Type FK
        enum Fuel_Type "nullable"
        year Year_Mfg "nullable"
        int Mileage_KM
        int Next_Service_KM
        date Last_Service_Date
        decimal Per_KM_Price_Basic
        enum Vehicle_Condition
        decimal Rating_Price_Multiplier
        enum Status
        int Branch_ID FK
    }
    Driver {
        int Driver_ID PK
        varchar Name
        varchar Phone "nullable"
        varchar Licence_No UK
        enum Availability
        decimal Monthly_Salary
        decimal Priority_Weight
        enum Status
        date Joined_On
        int Branch_ID FK
    }
    Booking {
        int Booking_ID PK
        int Customer_ID FK
        int Vehicle_ID FK "UK with Start_Date"
        int Pickup_Branch_ID FK
        int Drop_Branch_ID FK
        datetime Start_Date
        datetime End_Date
        decimal Est_KM
        bool Driver_Requested
        decimal Est_Price
        varchar Quote_Ref "Mongo id"
        enum Status
        enum Payment_Status
        datetime Created_At
    }
    Trip {
        int Trip_ID PK
        int Booking_ID FK "UK"
        int Driver_ID FK "nullable"
        enum Status
        datetime Start_Time
        datetime End_Time
        int Start_Odometer
        int End_Odometer
        decimal Distance_KM
        decimal Final_Price
    }
    Rating {
        int Rating_ID PK
        int Trip_ID FK "UK"
        int Customer_ID FK
        tinyint Car_Score
        tinyint Driver_Score "nullable"
        tinyint Value_Score
        varchar Comment_Ref UK "Mongo id, nullable"
        datetime Created_At
    }
    Maintenance {
        int Maint_ID PK
        int Vehicle_ID FK
        date Service_Date
        varchar Service_Type
        decimal Cost
        int Odometer_At_Service
        varchar Remarks
    }
    Vehicle_Type {
        varchar Type PK
        enum Vehicle_Class
        tinyint Seating_Cap
        decimal Base_Rate
        decimal Operating_Cost_Per_KM
        decimal Service_Reserve_Per_KM
    }
    Admin_User {
        int Admin_ID PK
        varchar Username UK
        varchar Password_Hash
        enum Role
        int Branch_ID FK "nullable"
    }
    Policy {
        varchar Policy_Key PK
        varchar Policy_Value
        varchar Description
    }
    Relocation_Plan {
        int Plan_ID PK
        enum Resource_Type
        int Vehicle_ID FK "one of"
        int Driver_ID FK "one of"
        int From_Branch_ID FK
        int To_Branch_ID FK
        date Planned_Date
        decimal Distance_KM
        decimal Cost
        varchar Reason
        int Model_Run_ID FK
        enum Status
        int Decided_By FK
        datetime Executed_At
    }
    Relocation_Deal {
        int Deal_ID PK
        int Plan_ID FK
        tinyint Discount_Pct
        decimal Normal_Price
        decimal Deal_Price
        decimal Plan_Cost
        datetime Pickup_At
        datetime Drop_By
        enum Status
        int Booking_ID FK,UK
        int Offered_By FK
        datetime Created_At
        int Open_Key UK "generated"
    }
    Service_Request {
        int Request_ID PK
        int Vehicle_ID FK
        enum Part
        int Mentions
        decimal Avg_Sentiment
        varchar Last_Comment
        enum Status
        datetime Created_At
        datetime Resolved_At
        varchar Open_Key UK "generated"
    }
    Demand_Forecast {
        int Branch_ID PK,FK
        enum Vehicle_Class PK
        date Forecast_Date PK
        decimal Predicted_Bookings
        int Model_Run_ID FK
    }
    Price_Factor {
        int Branch_ID PK,FK
        enum Vehicle_Class PK
        date Valid_Date PK
        decimal Utilization_Forecast
        decimal Demand_Multiplier
    }
    Entity_Flag {
        int Flag_ID PK
        enum Entity_Type
        int Entity_ID
        enum Flag_Type
        varchar Reason
        decimal Avg_Score
        int Sample_Size
        enum Status
        varchar Open_Key UK "generated: one Open flag per entity+type"
    }
    ML_Model_Run {
        int Run_ID PK
        varchar Model_Name
        varchar Version
        datetime Trained_At
        json Metrics
        varchar Artifact_Path
        int Rows_Used
    }
```

`Entity_Flag.Entity_ID` points to a Vehicle **or** a Driver depending on `Entity_Type` (a polymorphic
reference), so it cannot have a single foreign key; the rating-rule code is the only writer.

## Format checks (CHECK constraints)

| Constraint | Rule |
|---|---|
| `ck_customer_phone` | `REGEXP_LIKE(Phone, '^([+]91[0-9]{10}|[6-9][0-9]{9})$', 'c')`: dataset form or API form |
| `ck_customer_email` | `REGEXP_LIKE(Email, '^[^@[:space:]]+@[^@[:space:]]+[.][^@[:space:]]+$', 'c')` |
| `ck_customer_licence`, `ck_driver_licence` | `REGEXP_LIKE(Licence_No, '^[A-Z]{2}[0-9A-Z-]{6,16}$', 'c')` |
| `ck_driver_phone` | `Phone IS NULL OR REGEXP_LIKE(Phone, '^[6-9][0-9]{9}$', 'c')` |

Customer.Phone accepts two forms because the dataset stores `+91` followed by 10 digits while the API stores
10 digits starting with 6–9 (see API.md "Input rules"). Branch.Contact_No and Rating.Comment_Ref are UNIQUE (candidate keys; many NULL Comment_Refs
are allowed).

## Derived values (views, not columns)

| View | Derived columns |
|---|---|
| `v_vehicle_status` | `Age_Years` (NULL if the year is unknown), `KMs_To_Service`, `Days_To_Service`, `Seating_Cap` and `Vehicle_Class` (from `Vehicle_Type`) |
| `v_customer_stats` | `Previous_Trips`, `Total_Spent`, `Loyalty_Discount` |
| `v_driver_month_load` | `Trips_This_Month`, `Hours_Booked` |
| `v_branch_stock` | `Total`, `Available_Now` per branch and class |
| `v_profit_monthly` | revenue, costs, `Profit`, `Margin_Pct` per month and branch |

## MongoDB collections (`vehicle_rental_logs`)

| Collection | Linked to MySQL by | Why a document store |
|---|---|---|
| `rating_comments` | `Rating.Comment_Ref` = `_id`; `rating_id` (unique) | free text of any length + sentiment |
| `quote_events` | `Booking.Quote_Ref` = `_id`; `booking_id` | every price shown; shape changes as pricing evolves; ML training data |
| `lost_demand` | `branch_id` | unmet requests, so forecasts are not biased by stock-outs |
| `audit_log` | `entity`, `entity_id` | before/after values of any shape |
| `ml_run_logs` | `run_id` = `ML_Model_Run.Run_ID` | nested training metrics and parameters |
