-- =====================================================================
-- schema.sql : tables, keys, constraints and indexes
-- Applied by `python -m app.db.init`. Safe to re-run (IF NOT EXISTS).
--
-- The first 8 tables (Branch, Customer, Vehicle, Driver, Booking, Trip,
-- Rating, Maintenance) are the BCNF result of our normalization work
-- (see docs/NORMALIZATION.md). The rest are support tables.
--
-- Derived values (vehicle age, km/days to service, previous trips,
-- driver trips this month) are NOT stored; they are computed in views.
-- =====================================================================

-- ---------------------------------------------------------------------
-- Core table 1: Branch
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS Branch (
  Branch_ID            INT AUTO_INCREMENT PRIMARY KEY,
  Branch_Name          VARCHAR(60)  NOT NULL,
  City                 VARCHAR(40)  NOT NULL,
  Address              VARCHAR(200) NOT NULL,
  Latitude             DECIMAL(9,6) NOT NULL,
  Longitude            DECIMAL(9,6) NOT NULL,
  Contact_No           VARCHAR(15)  NOT NULL,
  Capacity_TwoWheeler  INT NOT NULL,
  Capacity_FourWheeler INT NOT NULL,
  Capacity_Driver      INT NOT NULL,
  CONSTRAINT uq_branch_name UNIQUE (Branch_Name),
  CONSTRAINT uq_branch_contact UNIQUE (Contact_No),   -- candidate key (report Table 5.3)
  CONSTRAINT ck_branch_caps CHECK (Capacity_TwoWheeler >= 0 AND Capacity_FourWheeler >= 0 AND Capacity_Driver >= 0),
  CONSTRAINT ck_branch_lat  CHECK (Latitude BETWEEN -90 AND 90),
  CONSTRAINT ck_branch_lng  CHECK (Longitude BETWEEN -180 AND 180)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ---------------------------------------------------------------------
-- Core table 2: Customer
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS Customer (
  Customer_ID    INT AUTO_INCREMENT PRIMARY KEY,
  Name           VARCHAR(80)  NOT NULL,
  Phone          VARCHAR(15)  NOT NULL,
  Email          VARCHAR(120) NOT NULL,
  Password_Hash  VARCHAR(255) NOT NULL,
  Licence_No     VARCHAR(20)  NOT NULL,
  Licence_Expiry DATE         NULL,          -- NULL = not recorded (the dataset has no expiry dates)
  Discount_Flag  BOOLEAN      NOT NULL DEFAULT 0,
  Created_At     DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  CONSTRAINT uq_customer_email   UNIQUE (Email),
  CONSTRAINT uq_customer_licence UNIQUE (Licence_No),
  CONSTRAINT uq_customer_phone   UNIQUE (Phone),
  -- Same formats as the API (app/schemas/api.py) and the browser (zod). 'c' = case-sensitive match.
  -- Phone: the dataset stores +91 followed by 10 digits, the API stores 10 digits starting with 6-9; both are allowed.
  CONSTRAINT ck_customer_phone   CHECK (REGEXP_LIKE(Phone, '^([+]91[0-9]{10}|[6-9][0-9]{9})$', 'c')),
  CONSTRAINT ck_customer_email   CHECK (REGEXP_LIKE(Email, '^[^@[:space:]]+@[^@[:space:]]+[.][^@[:space:]]+$', 'c')),
  CONSTRAINT ck_customer_licence CHECK (REGEXP_LIKE(Licence_No, '^[A-Z]{2}[0-9A-Z-]{6,16}$', 'c'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ---------------------------------------------------------------------
-- Vehicle_Type: facts that belong to the TYPE, not to each vehicle.
-- The normalization of the dataset found Type -> Seating_Cap (a transitive
-- dependency in VEHICLE), so seats live here, together with the class and
-- the per-type rates and cost assumptions. Pricing (Python) and the profit
-- view (SQL) both read this table, so the numbers live in one place.
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS Vehicle_Type (
  Type                   VARCHAR(30) PRIMARY KEY,
  Vehicle_Class          ENUM('TwoWheeler','FourWheeler') NOT NULL,
  Seating_Cap            TINYINT NOT NULL,
  Base_Rate              DECIMAL(8,2) NOT NULL,    -- market price per km for this type
  Operating_Cost_Per_KM  DECIMAL(6,2) NOT NULL,
  Service_Reserve_Per_KM DECIMAL(6,2) NOT NULL,
  CONSTRAINT ck_vt_seats    CHECK (Seating_Cap BETWEEN 1 AND 12),
  CONSTRAINT ck_vt_positive CHECK (Base_Rate > 0 AND Operating_Cost_Per_KM >= 0 AND Service_Reserve_Per_KM >= 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ---------------------------------------------------------------------
-- Core table 3: Vehicle
-- Branch_ID = where the vehicle is now (or where it was last dropped).
-- Seating capacity is not stored here: it depends on Type (see Vehicle_Type).
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS Vehicle (
  Vehicle_ID              INT AUTO_INCREMENT PRIMARY KEY,
  Reg_No                  VARCHAR(12) NOT NULL,
  Type                    VARCHAR(30) NOT NULL,
  Fuel_Type               ENUM('Petrol','Diesel','CNG','Electric') NULL,   -- NULL = not recorded
  Year_Mfg                YEAR NULL,                                       -- NULL = not recorded
  Mileage_KM              INT NOT NULL,
  Next_Service_KM         INT NOT NULL,
  Last_Service_Date       DATE NOT NULL,
  Per_KM_Price_Basic      DECIMAL(8,2) NOT NULL,
  Vehicle_Condition       ENUM('Excellent','Good','Fair','Poor') NOT NULL DEFAULT 'Good',
  Rating_Price_Multiplier DECIMAL(4,3) NOT NULL DEFAULT 1.000,
  Status                  ENUM('Available','Maintenance','Retired') NOT NULL DEFAULT 'Available',
  Branch_ID               INT NOT NULL,
  CONSTRAINT uq_vehicle_reg UNIQUE (Reg_No),
  CONSTRAINT fk_vehicle_branch FOREIGN KEY (Branch_ID) REFERENCES Branch(Branch_ID) ON DELETE RESTRICT,
  CONSTRAINT fk_vehicle_type   FOREIGN KEY (Type) REFERENCES Vehicle_Type(Type) ON UPDATE CASCADE,
  CONSTRAINT ck_vehicle_mileage CHECK (Mileage_KM >= 0),
  CONSTRAINT ck_vehicle_price   CHECK (Per_KM_Price_Basic > 0),
  CONSTRAINT ck_vehicle_mult    CHECK (Rating_Price_Multiplier BETWEEN 0.500 AND 1.500)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ---------------------------------------------------------------------
-- Core table 4: Driver
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS Driver (
  Driver_ID       INT AUTO_INCREMENT PRIMARY KEY,
  Name            VARCHAR(80) NOT NULL,
  Phone           VARCHAR(15) NULL,          -- NULL = not recorded
  Licence_No      VARCHAR(20) NOT NULL,
  Availability    ENUM('Available','OnTrip','OffDuty') NOT NULL DEFAULT 'Available',
  Monthly_Salary  DECIMAL(9,2) NOT NULL,
  Priority_Weight DECIMAL(3,2) NOT NULL DEFAULT 1.00,
  Status          ENUM('Active','Suspended','Terminated') NOT NULL DEFAULT 'Active',
  Joined_On       DATE NOT NULL,
  Branch_ID       INT NOT NULL,
  CONSTRAINT uq_driver_licence UNIQUE (Licence_No),
  CONSTRAINT fk_driver_branch FOREIGN KEY (Branch_ID) REFERENCES Branch(Branch_ID) ON DELETE RESTRICT,
  CONSTRAINT ck_driver_salary CHECK (Monthly_Salary > 0),
  CONSTRAINT ck_driver_weight CHECK (Priority_Weight BETWEEN 0 AND 2),
  -- Same formats as the API; Phone is NULL for imported drivers (not recorded in the dataset).
  CONSTRAINT ck_driver_phone   CHECK (Phone IS NULL OR REGEXP_LIKE(Phone, '^[6-9][0-9]{9}$', 'c')),
  CONSTRAINT ck_driver_licence CHECK (REGEXP_LIKE(Licence_No, '^[A-Z]{2}[0-9A-Z-]{6,16}$', 'c'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ---------------------------------------------------------------------
-- Core table 5: Booking
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS Booking (
  Booking_ID       INT AUTO_INCREMENT PRIMARY KEY,
  Customer_ID      INT NOT NULL,
  Vehicle_ID       INT NOT NULL,
  Pickup_Branch_ID INT NOT NULL,
  Drop_Branch_ID   INT NOT NULL,
  Start_Date       DATETIME NOT NULL,
  End_Date         DATETIME NOT NULL,
  Est_KM           DECIMAL(8,1) NOT NULL,
  Driver_Requested BOOLEAN NOT NULL DEFAULT 0,
  Est_Price        DECIMAL(10,2) NOT NULL,
  Quote_Ref        VARCHAR(24) NULL,
  Status           ENUM('Reserved','Active','Completed','Cancelled') NOT NULL DEFAULT 'Reserved',
  Payment_Status   ENUM('Pending','Paid','Refunded','PartiallyRefunded') NOT NULL DEFAULT 'Pending',
  Created_At       DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  CONSTRAINT fk_booking_customer FOREIGN KEY (Customer_ID)      REFERENCES Customer(Customer_ID) ON DELETE RESTRICT,
  CONSTRAINT fk_booking_vehicle  FOREIGN KEY (Vehicle_ID)       REFERENCES Vehicle(Vehicle_ID)   ON DELETE RESTRICT,
  CONSTRAINT fk_booking_pickup   FOREIGN KEY (Pickup_Branch_ID) REFERENCES Branch(Branch_ID)     ON DELETE RESTRICT,
  CONSTRAINT fk_booking_drop     FOREIGN KEY (Drop_Branch_ID)   REFERENCES Branch(Branch_ID)     ON DELETE RESTRICT,
  CONSTRAINT uq_booking_vehicle_start UNIQUE (Vehicle_ID, Start_Date),
  CONSTRAINT ck_booking_dates CHECK (End_Date > Start_Date),
  CONSTRAINT ck_booking_km    CHECK (Est_KM >= 0),
  CONSTRAINT ck_booking_price CHECK (Est_Price >= 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ---------------------------------------------------------------------
-- Core table 6: Trip (1:1 with Booking; created together with it)
-- Start_Time / End_Time are the ACTUAL times; the booking holds the plan.
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS Trip (
  Trip_ID        INT AUTO_INCREMENT PRIMARY KEY,
  Booking_ID     INT NOT NULL,
  Driver_ID      INT NULL,
  Status         ENUM('Scheduled','InProgress','Completed','Cancelled') NOT NULL DEFAULT 'Scheduled',
  Start_Time     DATETIME NULL,
  End_Time       DATETIME NULL,
  Start_Odometer INT NULL,
  End_Odometer   INT NULL,
  Distance_KM    DECIMAL(8,1) NULL,
  Final_Price    DECIMAL(10,2) NULL,
  -- set when the customer says they have dropped the car off; staff still check the odometer and complete the trip
  Return_Requested_At DATETIME NULL,
  CONSTRAINT uq_trip_booking UNIQUE (Booking_ID),
  CONSTRAINT fk_trip_booking FOREIGN KEY (Booking_ID) REFERENCES Booking(Booking_ID) ON DELETE RESTRICT,
  CONSTRAINT fk_trip_driver  FOREIGN KEY (Driver_ID)  REFERENCES Driver(Driver_ID)   ON DELETE RESTRICT,
  CONSTRAINT ck_trip_odometer CHECK (End_Odometer IS NULL OR Start_Odometer IS NULL OR End_Odometer >= Start_Odometer)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ---------------------------------------------------------------------
-- Core table 7: Rating (at most one per trip)
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS Rating (
  Rating_ID    INT AUTO_INCREMENT PRIMARY KEY,
  Trip_ID      INT NOT NULL,
  Customer_ID  INT NOT NULL,
  Car_Score    TINYINT NOT NULL,
  Driver_Score TINYINT NULL,
  Value_Score  TINYINT NOT NULL,
  Comment_Ref  VARCHAR(24) NULL,
  Created_At   DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  CONSTRAINT uq_rating_trip UNIQUE (Trip_ID),
  CONSTRAINT uq_rating_comment UNIQUE (Comment_Ref),  -- candidate key (FD13); many NULLs are allowed
  CONSTRAINT fk_rating_trip     FOREIGN KEY (Trip_ID)     REFERENCES Trip(Trip_ID)         ON DELETE RESTRICT,
  CONSTRAINT fk_rating_customer FOREIGN KEY (Customer_ID) REFERENCES Customer(Customer_ID) ON DELETE RESTRICT,
  CONSTRAINT ck_rating_car    CHECK (Car_Score BETWEEN 1 AND 5),
  CONSTRAINT ck_rating_driver CHECK (Driver_Score IS NULL OR Driver_Score BETWEEN 1 AND 5),
  CONSTRAINT ck_rating_value  CHECK (Value_Score BETWEEN 1 AND 5)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ---------------------------------------------------------------------
-- Core table 8: Maintenance
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS Maintenance (
  Maint_ID            INT AUTO_INCREMENT PRIMARY KEY,
  Vehicle_ID          INT NOT NULL,
  Service_Date        DATE NOT NULL,
  Service_Type        VARCHAR(30) NOT NULL,
  Cost                DECIMAL(10,2) NOT NULL,
  Odometer_At_Service INT NULL,
  Remarks             VARCHAR(200) NULL,
  CONSTRAINT fk_maint_vehicle FOREIGN KEY (Vehicle_ID) REFERENCES Vehicle(Vehicle_ID) ON DELETE RESTRICT,
  CONSTRAINT ck_maint_cost CHECK (Cost >= 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- =====================================================================
-- Support tables
-- =====================================================================

-- Staff logins. Branch staff are tied to one branch; admins have no branch.
CREATE TABLE IF NOT EXISTS Admin_User (
  Admin_ID      INT AUTO_INCREMENT PRIMARY KEY,
  Username      VARCHAR(40)  NOT NULL,
  Password_Hash VARCHAR(255) NOT NULL,
  Role          ENUM('Admin','BranchStaff') NOT NULL,
  Branch_ID     INT NULL,
  CONSTRAINT uq_admin_username UNIQUE (Username),
  CONSTRAINT fk_admin_branch FOREIGN KEY (Branch_ID) REFERENCES Branch(Branch_ID) ON DELETE RESTRICT,
  -- staff must have a branch; admins must not
  CONSTRAINT ck_admin_branch CHECK ((Role = 'BranchStaff' AND Branch_ID IS NOT NULL) OR (Role = 'Admin' AND Branch_ID IS NULL))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- All business constants (Section 4 of the spec). Code reads them, never hard-codes them.
CREATE TABLE IF NOT EXISTS Policy (
  Policy_Key   VARCHAR(60)  PRIMARY KEY,
  Policy_Value VARCHAR(255) NOT NULL,
  Description  VARCHAR(200) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- One row per model training run (metrics stored as JSON).
CREATE TABLE IF NOT EXISTS ML_Model_Run (
  Run_ID        INT AUTO_INCREMENT PRIMARY KEY,
  Model_Name    VARCHAR(40)  NOT NULL,
  Version       VARCHAR(30)  NOT NULL,
  Trained_At    DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  Metrics       JSON         NULL,
  Artifact_Path VARCHAR(255) NULL,
  Rows_Used     INT          NULL,
  INDEX ix_mlrun_model (Model_Name, Trained_At)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- Proposed moves of a vehicle OR a driver between branches (D9).
CREATE TABLE IF NOT EXISTS Relocation_Plan (
  Plan_ID        INT AUTO_INCREMENT PRIMARY KEY,
  Resource_Type  ENUM('Vehicle','Driver') NOT NULL,
  Vehicle_ID     INT NULL,
  Driver_ID      INT NULL,
  From_Branch_ID INT NOT NULL,
  To_Branch_ID   INT NOT NULL,
  Planned_Date   DATE NOT NULL,
  Distance_KM    DECIMAL(8,1) NOT NULL,
  Cost           DECIMAL(10,2) NOT NULL,
  Reason         VARCHAR(255) NOT NULL,
  Model_Run_ID   INT NULL,
  Status         ENUM('Proposed','Approved','Rejected','Executed','Expired') NOT NULL DEFAULT 'Proposed',
  Created_At     DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  Decided_By     INT NULL,
  Executed_At    DATETIME NULL,
  Booking_ID     INT NULL,   -- set for the return move a one-way booking needs (sp_create_booking)
  CONSTRAINT fk_reloc_vehicle FOREIGN KEY (Vehicle_ID)     REFERENCES Vehicle(Vehicle_ID)   ON DELETE RESTRICT,
  CONSTRAINT fk_reloc_driver  FOREIGN KEY (Driver_ID)      REFERENCES Driver(Driver_ID)     ON DELETE RESTRICT,
  CONSTRAINT fk_reloc_from    FOREIGN KEY (From_Branch_ID) REFERENCES Branch(Branch_ID)     ON DELETE RESTRICT,
  CONSTRAINT fk_reloc_to      FOREIGN KEY (To_Branch_ID)   REFERENCES Branch(Branch_ID)     ON DELETE RESTRICT,
  CONSTRAINT fk_reloc_run     FOREIGN KEY (Model_Run_ID)   REFERENCES ML_Model_Run(Run_ID)  ON DELETE RESTRICT,
  CONSTRAINT fk_reloc_admin   FOREIGN KEY (Decided_By)     REFERENCES Admin_User(Admin_ID)  ON DELETE RESTRICT,
  CONSTRAINT fk_reloc_booking FOREIGN KEY (Booking_ID)     REFERENCES Booking(Booking_ID)   ON DELETE CASCADE,
  -- exactly one of Vehicle_ID / Driver_ID, and it must match Resource_Type
  CONSTRAINT ck_reloc_one_resource CHECK (
       (Resource_Type = 'Vehicle' AND Vehicle_ID IS NOT NULL AND Driver_ID IS NULL)
    OR (Resource_Type = 'Driver'  AND Driver_ID  IS NOT NULL AND Vehicle_ID IS NULL)),
  CONSTRAINT ck_reloc_branches CHECK (From_Branch_ID <> To_Branch_ID),
  CONSTRAINT ck_reloc_cost CHECK (Cost >= 0 AND Distance_KM >= 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- Forecast bookings per branch, class and day (D10).
CREATE TABLE IF NOT EXISTS Demand_Forecast (
  Branch_ID          INT NOT NULL,
  Vehicle_Class      ENUM('TwoWheeler','FourWheeler') NOT NULL,
  Forecast_Date      DATE NOT NULL,
  Predicted_Bookings DECIMAL(6,2) NOT NULL,
  Model_Run_ID       INT NULL,
  Generated_At       DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (Branch_ID, Vehicle_Class, Forecast_Date),
  CONSTRAINT fk_fc_branch FOREIGN KEY (Branch_ID)    REFERENCES Branch(Branch_ID)    ON DELETE RESTRICT,
  CONSTRAINT fk_fc_run    FOREIGN KEY (Model_Run_ID) REFERENCES ML_Model_Run(Run_ID) ON DELETE RESTRICT,
  CONSTRAINT ck_fc_nonneg CHECK (Predicted_Bookings >= 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- Demand multiplier used by pricing, per branch, class and day (D10).
CREATE TABLE IF NOT EXISTS Price_Factor (
  Branch_ID            INT NOT NULL,
  Vehicle_Class        ENUM('TwoWheeler','FourWheeler') NOT NULL,
  Valid_Date           DATE NOT NULL,
  Utilization_Forecast DECIMAL(5,3) NOT NULL,
  Demand_Multiplier    DECIMAL(4,3) NOT NULL,
  Generated_At         DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (Branch_ID, Vehicle_Class, Valid_Date),
  CONSTRAINT fk_pf_branch FOREIGN KEY (Branch_ID) REFERENCES Branch(Branch_ID) ON DELETE RESTRICT,
  CONSTRAINT ck_pf_mult CHECK (Demand_Multiplier BETWEEN 0.500 AND 2.000)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- Flags raised by the rating rules (D10).
-- Open_Key is a generated helper column: it is only filled while the flag is
-- Open, so the UNIQUE index allows at most ONE open flag of a type per entity
-- (MySQL allows many NULLs in a UNIQUE index, so closed flags never clash).
CREATE TABLE IF NOT EXISTS Entity_Flag (
  Flag_ID     INT AUTO_INCREMENT PRIMARY KEY,
  Entity_Type ENUM('Vehicle','Driver') NOT NULL,
  Entity_ID   INT NOT NULL,
  Flag_Type   ENUM('NeedsService','RetireReview','ReducedTrips','TerminationReview','PriceReduction') NOT NULL,
  Reason      VARCHAR(255) NOT NULL,
  Avg_Score   DECIMAL(4,2) NULL,
  Sample_Size INT NULL,
  Status      ENUM('Open','Resolved','Dismissed') NOT NULL DEFAULT 'Open',
  Created_At  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  Resolved_At DATETIME NULL,
  Open_Key    VARCHAR(60) GENERATED ALWAYS AS (
                IF(Status = 'Open', CONCAT(Entity_Type, ':', Entity_ID, ':', Flag_Type), NULL)) STORED,
  CONSTRAINT uq_flag_one_open UNIQUE (Open_Key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ---------------------------------------------------------------------
-- Novelty 1: Relocation Deals. A planned vehicle move (Relocation_Plan) can be
-- offered to customers as a discounted one-way trip instead of paying a
-- company driver. One OPEN deal per plan at most (same generated-column trick
-- as Entity_Flag); a TAKEN deal always points to the booking that took it.
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS Relocation_Deal (
  Deal_ID      INT AUTO_INCREMENT PRIMARY KEY,
  Plan_ID      INT NOT NULL,
  Discount_Pct TINYINT NOT NULL,
  Normal_Price DECIMAL(10,2) NOT NULL,
  Deal_Price   DECIMAL(10,2) NOT NULL,
  Plan_Cost    DECIMAL(10,2) NOT NULL,   -- what a company driver would have cost (the saving)
  Pickup_At    DATETIME NOT NULL,        -- UTC
  Drop_By      DATETIME NOT NULL,
  Status       ENUM('Open','Taken','Withdrawn') NOT NULL DEFAULT 'Open',
  Booking_ID   INT NULL,
  Offered_By   INT NULL,
  Created_At   DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  Open_Key     INT GENERATED ALWAYS AS (IF(Status = 'Open', Plan_ID, NULL)) STORED,
  CONSTRAINT uq_deal_one_open  UNIQUE (Open_Key),
  CONSTRAINT uq_deal_booking   UNIQUE (Booking_ID),
  CONSTRAINT fk_deal_plan    FOREIGN KEY (Plan_ID)    REFERENCES Relocation_Plan(Plan_ID) ON DELETE RESTRICT,
  CONSTRAINT fk_deal_booking FOREIGN KEY (Booking_ID) REFERENCES Booking(Booking_ID)      ON DELETE RESTRICT,
  CONSTRAINT fk_deal_admin   FOREIGN KEY (Offered_By) REFERENCES Admin_User(Admin_ID)    ON DELETE SET NULL,
  CONSTRAINT ck_deal_discount CHECK (Discount_Pct BETWEEN 10 AND 90),
  CONSTRAINT ck_deal_price    CHECK (Deal_Price >= 0 AND Deal_Price <= Normal_Price),
  CONSTRAINT ck_deal_window   CHECK (Drop_By > Pickup_At),
  CONSTRAINT ck_deal_taken    CHECK (Status <> 'Taken' OR Booking_ID IS NOT NULL)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ---------------------------------------------------------------------
-- Novelty 3: Service requests raised from customer reviews. The review
-- analyser finds which PART of a car customers complain about (comment text
-- lives in MongoDB); two complaints about the same part open one request.
-- Logging a service for the car (sp_log_service) closes its open requests.
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS Service_Request (
  Request_ID  INT AUTO_INCREMENT PRIMARY KEY,
  Vehicle_ID  INT NOT NULL,
  Part        ENUM('AC','Brakes','Tyres','Engine','Electrical','Interior','Steering') NOT NULL,
  Mentions    INT NOT NULL,
  Avg_Sentiment DECIMAL(4,3) NOT NULL,
  Last_Comment VARCHAR(255) NOT NULL,
  Status      ENUM('Open','Done','Dismissed') NOT NULL DEFAULT 'Open',
  Created_At  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  Resolved_At DATETIME NULL,
  Open_Key    VARCHAR(40) GENERATED ALWAYS AS (IF(Status = 'Open', CONCAT(Vehicle_ID, ':', Part), NULL)) STORED,
  CONSTRAINT uq_request_one_open UNIQUE (Open_Key),
  CONSTRAINT fk_request_vehicle FOREIGN KEY (Vehicle_ID) REFERENCES Vehicle(Vehicle_ID) ON DELETE RESTRICT,
  CONSTRAINT ck_request_mentions CHECK (Mentions >= 1),
  CONSTRAINT ck_request_sentiment CHECK (Avg_Sentiment BETWEEN -1 AND 1)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- =====================================================================
-- Indexes required by the specification.
-- MySQL 8.4 has no "CREATE INDEX IF NOT EXISTS", so on a re-run
-- app/db/init.py skips the error "Duplicate key name" (code 1061).
-- =====================================================================
CREATE INDEX ix_booking_vehicle_window  ON Booking (Vehicle_ID, Start_Date, End_Date);
CREATE INDEX ix_booking_customer_status ON Booking (Customer_ID, Status);
CREATE INDEX ix_booking_pickup_start    ON Booking (Pickup_Branch_ID, Start_Date);
CREATE INDEX ix_trip_driver             ON Trip (Driver_ID);
CREATE INDEX ix_rating_customer         ON Rating (Customer_ID);
CREATE INDEX ix_vehicle_branch_status   ON Vehicle (Branch_ID, Status);
CREATE INDEX ix_maint_vehicle_date      ON Maintenance (Vehicle_ID, Service_Date);
CREATE INDEX ix_reloc_status_date       ON Relocation_Plan (Status, Planned_Date);
CREATE INDEX ix_flag_entity             ON Entity_Flag (Entity_Type, Entity_ID, Status);
CREATE INDEX ix_deal_status_pickup       ON Relocation_Deal (Status, Pickup_At);
CREATE INDEX ix_request_status          ON Service_Request (Status, Vehicle_ID);
