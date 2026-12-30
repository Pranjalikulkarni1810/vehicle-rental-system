-- =====================================================================
-- routines.sql : stored FUNCTIONS and PROCEDURES
-- Applied by `python -m app.db.init` (which understands DELIMITER lines).
-- Every routine is dropped and re-created, so the file is safe to re-run.
--
-- Error convention: SIGNAL SQLSTATE '45000' with a short CODE as the
-- message (for example VEHICLE_NOT_AVAILABLE). The API turns the code
-- into HTTP 409 (conflict) or 422 (invalid input).
--
-- The server clock is UTC (docker-compose sets --default-time-zone=+00:00),
-- and we use UTC_TIMESTAMP() to make that explicit.
-- =====================================================================

DELIMITER $$

-- ---------------------------------------------------------------------
-- fn_policy_num: read a numeric constant from the Policy table.
-- Keeps every business number in one table instead of in code.
-- ---------------------------------------------------------------------
DROP FUNCTION IF EXISTS fn_policy_num $$
CREATE FUNCTION fn_policy_num(p_key VARCHAR(60)) RETURNS DECIMAL(12,4)
READS SQL DATA
BEGIN
  RETURN (SELECT CAST(Policy_Value AS DECIMAL(12,4)) FROM Policy WHERE Policy_Key = p_key);
END $$

-- ---------------------------------------------------------------------
-- fn_loyalty_discount: the highest discount whose trip threshold is
-- <= the customer's completed trips. LOYALTY_TIERS is a JSON list of
-- [threshold, discount] pairs, so we unpack it with JSON_TABLE.
-- ---------------------------------------------------------------------
DROP FUNCTION IF EXISTS fn_loyalty_discount $$
CREATE FUNCTION fn_loyalty_discount(p_trips INT) RETURNS DECIMAL(4,3)
READS SQL DATA
BEGIN
  DECLARE v_disc DECIMAL(4,3);
  -- JSON_TABLE cannot take a subquery directly, so read the JSON text first.
  DECLARE v_tiers JSON DEFAULT (SELECT Policy_Value FROM Policy WHERE Policy_Key = 'LOYALTY_TIERS');
  SELECT COALESCE(MAX(t.disc), 0) INTO v_disc
    FROM JSON_TABLE(
           v_tiers,
           '$[*]' COLUMNS (thr INT PATH '$[0]', disc DECIMAL(4,3) PATH '$[1]')) AS t
   WHERE t.thr <= COALESCE(p_trips, 0);
  RETURN v_disc;
END $$

-- ---------------------------------------------------------------------
-- fn_vehicle_branch_at: where will the vehicle be at time p_ts?
-- = drop branch of its latest LIVE (Reserved/Active) booking that ends by p_ts,
--   otherwise its current Vehicle.Branch_ID.
-- Why only live bookings (a deliberate change from the spec's version, which
-- also looked at Completed ones): a completed trip has already moved
-- Vehicle.Branch_ID to its drop branch (sp_complete_trip), and LATER moves -
-- an executed relocation or an admin edit - also change Vehicle.Branch_ID.
-- Reading the old completed booking would ignore those later moves and report
-- a relocated car at its previous branch. Future (Reserved/Active) bookings
-- have not moved the car yet, so for them the booking row is the only source.
-- ---------------------------------------------------------------------
DROP FUNCTION IF EXISTS fn_vehicle_branch_at $$
CREATE FUNCTION fn_vehicle_branch_at(p_vehicle INT, p_ts DATETIME) RETURNS INT
READS SQL DATA
BEGIN
  RETURN COALESCE(
    (SELECT b.Drop_Branch_ID FROM Booking b
      WHERE b.Vehicle_ID = p_vehicle AND b.Status IN ('Reserved','Active')
        AND b.End_Date <= p_ts
      ORDER BY b.End_Date DESC LIMIT 1),
    (SELECT v.Branch_ID FROM Vehicle v WHERE v.Vehicle_ID = p_vehicle));
END $$

-- ---------------------------------------------------------------------
-- fn_driver_branch_at: same idea for drivers. A driver travels with the
-- car, so after a live trip the driver will be at that booking's drop
-- branch; completed trips and relocations already updated Driver.Branch_ID.
-- ---------------------------------------------------------------------
DROP FUNCTION IF EXISTS fn_driver_branch_at $$
CREATE FUNCTION fn_driver_branch_at(p_driver INT, p_ts DATETIME) RETURNS INT
READS SQL DATA
BEGIN
  RETURN COALESCE(
    (SELECT b.Drop_Branch_ID FROM Trip t JOIN Booking b ON b.Booking_ID = t.Booking_ID
      WHERE t.Driver_ID = p_driver AND t.Status IN ('Scheduled','InProgress')
        AND b.End_Date <= p_ts
      ORDER BY b.End_Date DESC LIMIT 1),
    (SELECT d.Branch_ID FROM Driver d WHERE d.Driver_ID = p_driver));
END $$

-- ---------------------------------------------------------------------
-- fn_booking_driver_hours: driver working hours a booking uses.
-- A driver works at most MAX_DRIVER_HOURS_PER_DAY per booked day, so a
-- 3-day booking counts as at most 30 hours, not 72.
-- ---------------------------------------------------------------------
DROP FUNCTION IF EXISTS fn_booking_driver_hours $$
CREATE FUNCTION fn_booking_driver_hours(p_start DATETIME, p_end DATETIME) RETURNS DECIMAL(8,2)
READS SQL DATA
BEGIN
  DECLARE v_minutes INT DEFAULT TIMESTAMPDIFF(MINUTE, p_start, p_end);
  DECLARE v_days INT DEFAULT GREATEST(1, CEIL(v_minutes / 1440));
  RETURN LEAST(v_minutes / 60, v_days * fn_policy_num('MAX_DRIVER_HOURS_PER_DAY'));
END $$

-- ---------------------------------------------------------------------
-- fn_road_km: road distance between two branches = haversine distance x
-- ROAD_DISTANCE_FACTOR (same formula as backend/app/services/geo.py).
-- ---------------------------------------------------------------------
DROP FUNCTION IF EXISTS fn_road_km $$
CREATE FUNCTION fn_road_km(p_from INT, p_to INT) RETURNS DECIMAL(8,1)
READS SQL DATA
BEGIN
  DECLARE v_lat1, v_lng1, v_lat2, v_lng2 DOUBLE;
  IF p_from = p_to THEN RETURN 0; END IF;
  SELECT RADIANS(Latitude), RADIANS(Longitude) INTO v_lat1, v_lng1 FROM Branch WHERE Branch_ID = p_from;
  SELECT RADIANS(Latitude), RADIANS(Longitude) INTO v_lat2, v_lng2 FROM Branch WHERE Branch_ID = p_to;
  RETURN ROUND(2 * 6371.0088 * ASIN(SQRT(POW(SIN((v_lat2 - v_lat1) / 2), 2)
               + COS(v_lat1) * COS(v_lat2) * POW(SIN((v_lng2 - v_lng1) / 2), 2)))
               * fn_policy_num('ROAD_DISTANCE_FACTOR'), 1);
END $$

-- ---------------------------------------------------------------------
-- fn_return_ready_by: a one-way trip ending at p_end may strand the car
-- away from its next booking's branch only if that next booking starts at
-- or after this time. The return move is then planned for the day after
-- the trip ends, and sp_execute_relocation needs 06:00-18:00 of that day
-- free, so the next booking must start at 18:00 of that day or later.
-- ---------------------------------------------------------------------
DROP FUNCTION IF EXISTS fn_return_ready_by $$
CREATE FUNCTION fn_return_ready_by(p_end DATETIME) RETURNS DATETIME
DETERMINISTIC
BEGIN
  RETURN TIMESTAMP(DATE(p_end) + INTERVAL 1 DAY, '18:00:00');
END $$

-- =====================================================================
-- PROCEDURES
-- =====================================================================

-- ---------------------------------------------------------------------
-- sp_create_booking: the only way a booking is created by the app.
-- The SELECT ... FOR UPDATE on the vehicle row is the key idea: two
-- customers booking the same car at the same moment queue up on this
-- lock, so the second one sees the first one's booking and fails.
-- ---------------------------------------------------------------------
DROP PROCEDURE IF EXISTS sp_create_booking $$
CREATE PROCEDURE sp_create_booking(
  IN p_customer INT, IN p_vehicle INT, IN p_pickup INT, IN p_drop INT,
  IN p_start DATETIME, IN p_end DATETIME, IN p_est_km DECIMAL(8,1),
  IN p_driver_requested BOOL, IN p_driver_id INT, IN p_est_price DECIMAL(10,2),
  IN p_quote_ref VARCHAR(24), OUT p_booking_id INT)
BEGIN
  DECLARE v_status VARCHAR(20);
  DECLARE v_km_left INT;
  DECLARE v_expiry DATE;
  DECLARE v_next_pickup INT;
  DECLARE v_next_start DATETIME;
  DECLARE v_return_needed BOOL DEFAULT FALSE;
  DECLARE v_km DECIMAL(8,1);
  DECLARE v_buffer DECIMAL(12,4) DEFAULT fn_policy_num('SERVICE_BUFFER_KM');

  -- UNIQUE(Vehicle_ID, Start_Date) clash = someone booked this exact slot.
  DECLARE EXIT HANDLER FOR 1062
  BEGIN
    ROLLBACK;
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'VEHICLE_OVERLAP';
  END;
  -- Any other error: undo everything and pass the original message on.
  DECLARE EXIT HANDLER FOR SQLEXCEPTION
  BEGIN
    ROLLBACK;
    RESIGNAL;
  END;

  START TRANSACTION;

  -- 1) Lock the vehicle row first (before any other read in this transaction).
  SELECT Status, Next_Service_KM - Mileage_KM INTO v_status, v_km_left
    FROM Vehicle WHERE Vehicle_ID = p_vehicle FOR UPDATE;

  -- 2) Customer exists and licence valid until the end of the trip.
  --    (Customers imported from the dataset have no recorded expiry: NULL is not checked.)
  IF NOT EXISTS (SELECT 1 FROM Customer WHERE Customer_ID = p_customer) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'CUSTOMER_NOT_FOUND';
  END IF;
  SELECT Licence_Expiry INTO v_expiry FROM Customer WHERE Customer_ID = p_customer;
  IF v_expiry IS NOT NULL AND v_expiry < DATE(p_end) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'LICENCE_EXPIRED';
  END IF;

  -- 3) Vehicle exists and is in service.
  IF v_status IS NULL OR v_status <> 'Available' THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'VEHICLE_NOT_AVAILABLE';
  END IF;

  -- 4) Vehicle will be at the pickup branch when the trip starts.
  IF fn_vehicle_branch_at(p_vehicle, p_start) <> p_pickup THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'VEHICLE_NOT_AT_PICKUP';
  END IF;

  -- 5) Enough kilometres left before the next service.
  IF v_km_left < p_est_km + v_buffer THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'SERVICE_DUE';
  END IF;

  -- 6) No bookings in the past.
  IF p_start <= UTC_TIMESTAMP() THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'START_IN_PAST';
  END IF;

  -- 7) A later booking of this car must start where this one ends, otherwise this trip
  --    would leave the car at the wrong branch - unless an approved return move already
  --    takes it back from the drop branch after this trip, or there is a free day after
  --    this trip to drive it back (then step 9 plans that return move).
  SELECT b.Pickup_Branch_ID, b.Start_Date INTO v_next_pickup, v_next_start FROM Booking b
   WHERE b.Vehicle_ID = p_vehicle AND b.Status IN ('Reserved','Active')
     AND b.Start_Date >= p_end
   ORDER BY b.Start_Date LIMIT 1;
  IF v_next_pickup IS NOT NULL AND v_next_pickup <> p_drop
     AND NOT EXISTS (SELECT 1 FROM Relocation_Plan rp WHERE rp.Vehicle_ID = p_vehicle AND rp.Status = 'Approved'
                       AND rp.From_Branch_ID = p_drop AND rp.Planned_Date > DATE(p_end)) THEN
    IF v_next_start < fn_return_ready_by(p_end) THEN
      SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'VEHICLE_NOT_AVAILABLE';
    END IF;
    SET v_return_needed = TRUE;
  END IF;

  -- 8) Driver hard rules (the Trip triggers check overlap and monthly caps).
  IF p_driver_requested AND p_driver_id IS NULL THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'DRIVER_REQUIRED';
  END IF;
  IF NOT p_driver_requested AND p_driver_id IS NOT NULL THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'DRIVER_NOT_REQUESTED';
  END IF;
  IF p_driver_id IS NOT NULL AND fn_driver_branch_at(p_driver_id, p_start) <> p_pickup THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'DRIVER_NOT_AT_PICKUP';
  END IF;

  INSERT INTO Booking (Customer_ID, Vehicle_ID, Pickup_Branch_ID, Drop_Branch_ID, Start_Date, End_Date,
                       Est_KM, Driver_Requested, Est_Price, Quote_Ref, Status, Payment_Status)
  VALUES (p_customer, p_vehicle, p_pickup, p_drop, p_start, p_end,
          p_est_km, p_driver_requested, p_est_price, p_quote_ref, 'Reserved', 'Pending');
  SET p_booking_id = LAST_INSERT_ID();

  INSERT INTO Trip (Booking_ID, Driver_ID, Status) VALUES (p_booking_id, p_driver_id, 'Scheduled');

  -- 9) One-way trip before another booking elsewhere: plan (already approved) the move that
  --    brings the car back the day after this trip. Admin marks it done on the Relocation page.
  --    Cost = road km x (the type's running cost + the cost of the person who drives it).
  IF v_return_needed THEN
    SET v_km = fn_road_km(p_drop, v_next_pickup);
    INSERT INTO Relocation_Plan (Resource_Type, Vehicle_ID, From_Branch_ID, To_Branch_ID, Planned_Date,
                                 Distance_KM, Cost, Reason, Status, Booking_ID)
    SELECT 'Vehicle', p_vehicle, p_drop, v_next_pickup, DATE(p_end) + INTERVAL 1 DAY, v_km,
           ROUND(v_km * (vt.Operating_Cost_Per_KM + fn_policy_num('DRIVER_TRAVEL_COST_PER_KM')), 2),
           CONCAT('One-way return after booking #', p_booking_id), 'Approved', p_booking_id
      FROM Vehicle v JOIN Vehicle_Type vt ON vt.Type = v.Type WHERE v.Vehicle_ID = p_vehicle;
  END IF;

  COMMIT;
END $$

-- ---------------------------------------------------------------------
-- sp_start_trip: staff hand over the vehicle at the pickup counter.
-- ---------------------------------------------------------------------
DROP PROCEDURE IF EXISTS sp_start_trip $$
CREATE PROCEDURE sp_start_trip(IN p_trip INT, IN p_odometer INT, IN p_staff INT)
BEGIN
  DECLARE v_trip_status, v_booking_status, v_vehicle_status VARCHAR(20);
  DECLARE v_booking, v_vehicle, v_driver, v_pickup, v_vehicle_branch, v_mileage INT;
  DECLARE v_start DATETIME;
  DECLARE v_staff_role VARCHAR(20);
  DECLARE v_staff_branch INT;
  DECLARE v_staff_found INT DEFAULT 0;

  DECLARE EXIT HANDLER FOR SQLEXCEPTION
  BEGIN
    ROLLBACK;
    RESIGNAL;
  END;

  START TRANSACTION;

  SELECT t.Status, t.Booking_ID, t.Driver_ID, b.Status, b.Vehicle_ID, b.Pickup_Branch_ID, b.Start_Date
    INTO v_trip_status, v_booking, v_driver, v_booking_status, v_vehicle, v_pickup, v_start
    FROM Trip t JOIN Booking b ON b.Booking_ID = t.Booking_ID
   WHERE t.Trip_ID = p_trip FOR UPDATE;

  IF v_trip_status IS NULL THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'TRIP_NOT_FOUND';
  END IF;
  IF v_trip_status <> 'Scheduled' OR v_booking_status <> 'Reserved' THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'TRIP_NOT_SCHEDULED';
  END IF;

  -- Staff member must exist; branch staff may only act at their own branch.
  SELECT COUNT(*), MAX(Role), MAX(Branch_ID) INTO v_staff_found, v_staff_role, v_staff_branch
    FROM Admin_User WHERE Admin_ID = p_staff;
  IF v_staff_found = 0 THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'STAFF_NOT_FOUND';
  END IF;
  IF v_staff_role = 'BranchStaff' AND v_staff_branch <> v_pickup THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'WRONG_BRANCH';
  END IF;

  -- Hand-over may start at most 2 hours before the booked start.
  IF UTC_TIMESTAMP() < v_start - INTERVAL 2 HOUR THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'TOO_EARLY_TO_START';
  END IF;

  SELECT Status, Branch_ID, Mileage_KM INTO v_vehicle_status, v_vehicle_branch, v_mileage
    FROM Vehicle WHERE Vehicle_ID = v_vehicle FOR UPDATE;
  IF v_vehicle_status <> 'Available' THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'VEHICLE_NOT_AVAILABLE';
  END IF;
  IF v_vehicle_branch <> v_pickup THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'VEHICLE_NOT_AT_PICKUP';
  END IF;
  -- The odometer reading must match our records (small tolerance for typos/rounding).
  IF ABS(p_odometer - v_mileage) > 5 THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'ODOMETER_MISMATCH';
  END IF;

  UPDATE Trip SET Status = 'InProgress', Start_Time = UTC_TIMESTAMP(), Start_Odometer = p_odometer
   WHERE Trip_ID = p_trip;
  UPDATE Booking SET Status = 'Active' WHERE Booking_ID = v_booking;
  IF v_driver IS NOT NULL THEN
    UPDATE Driver SET Availability = 'OnTrip' WHERE Driver_ID = v_driver;
  END IF;

  COMMIT;
END $$

-- ---------------------------------------------------------------------
-- sp_complete_trip: vehicle returned. Moves the vehicle and driver to the
-- drop branch, updates mileage, loyalty flag and service status.
-- ---------------------------------------------------------------------
DROP PROCEDURE IF EXISTS sp_complete_trip $$
CREATE PROCEDURE sp_complete_trip(IN p_trip INT, IN p_end_odometer INT, IN p_drop_branch INT,
                                  IN p_final_price DECIMAL(10,2))
BEGIN
  DECLARE v_trip_status VARCHAR(20);
  DECLARE v_booking, v_vehicle, v_driver, v_customer, v_start_odo, v_km_left, v_days_left INT;
  DECLARE v_first_tier INT;

  DECLARE EXIT HANDLER FOR SQLEXCEPTION
  BEGIN
    ROLLBACK;
    RESIGNAL;
  END;

  START TRANSACTION;

  SELECT t.Status, t.Booking_ID, t.Driver_ID, t.Start_Odometer, b.Vehicle_ID, b.Customer_ID
    INTO v_trip_status, v_booking, v_driver, v_start_odo, v_vehicle, v_customer
    FROM Trip t JOIN Booking b ON b.Booking_ID = t.Booking_ID
   WHERE t.Trip_ID = p_trip FOR UPDATE;

  IF v_trip_status IS NULL OR v_trip_status <> 'InProgress' THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'TRIP_NOT_IN_PROGRESS';
  END IF;
  IF p_end_odometer < v_start_odo THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'ODOMETER_INVALID';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM Branch WHERE Branch_ID = p_drop_branch) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'BRANCH_NOT_FOUND';
  END IF;

  UPDATE Trip
     SET Status = 'Completed', End_Time = UTC_TIMESTAMP(), End_Odometer = p_end_odometer,
         Distance_KM = p_end_odometer - v_start_odo, Final_Price = p_final_price
   WHERE Trip_ID = p_trip;

  -- Record where the car really ended up, and release the rest of the booked
  -- window if it came back early (so fn_vehicle_branch_at stays correct).
  UPDATE Booking
     SET Status = 'Completed', Payment_Status = 'Paid', Drop_Branch_ID = p_drop_branch,
         End_Date = GREATEST(Start_Date + INTERVAL 1 MINUTE, LEAST(End_Date, UTC_TIMESTAMP()))
   WHERE Booking_ID = v_booking;

  UPDATE Vehicle SET Mileage_KM = p_end_odometer, Branch_ID = p_drop_branch WHERE Vehicle_ID = v_vehicle;

  IF v_driver IS NOT NULL THEN
    UPDATE Driver SET Availability = 'Available', Branch_ID = p_drop_branch WHERE Driver_ID = v_driver;
  END IF;

  -- Loyalty flag = customer has reached the first loyalty tier.
  SELECT MIN(t.thr) INTO v_first_tier
    FROM Policy p,
         JSON_TABLE(p.Policy_Value, '$[*]' COLUMNS (thr INT PATH '$[0]')) AS t
   WHERE p.Policy_Key = 'LOYALTY_TIERS';
  UPDATE Customer
     SET Discount_Flag = ((SELECT COUNT(*) FROM Booking
                            WHERE Customer_ID = v_customer AND Status = 'Completed') >= v_first_tier)
   WHERE Customer_ID = v_customer;

  -- Service due? Then take the vehicle out of service and raise a flag.
  SELECT Next_Service_KM - Mileage_KM,
         fn_policy_num('SERVICE_INTERVAL_DAYS') - DATEDIFF(UTC_DATE(), Last_Service_Date)
    INTO v_km_left, v_days_left
    FROM Vehicle WHERE Vehicle_ID = v_vehicle;
  IF v_km_left <= 0 OR v_days_left <= 0 THEN
    UPDATE Vehicle SET Status = 'Maintenance' WHERE Vehicle_ID = v_vehicle AND Status = 'Available';
    IF NOT EXISTS (SELECT 1 FROM Entity_Flag WHERE Entity_Type = 'Vehicle' AND Entity_ID = v_vehicle
                     AND Flag_Type = 'NeedsService' AND Status = 'Open') THEN
      INSERT INTO Entity_Flag (Entity_Type, Entity_ID, Flag_Type, Reason)
      VALUES ('Vehicle', v_vehicle, 'NeedsService', 'Service interval reached');
    END IF;
  END IF;

  COMMIT;
END $$

-- ---------------------------------------------------------------------
-- sp_request_return: customer says "I've returned the vehicle". Only
-- marks the trip; the bill is made when staff complete it.
-- ---------------------------------------------------------------------
DROP PROCEDURE IF EXISTS sp_request_return $$
CREATE PROCEDURE sp_request_return(IN p_booking INT, IN p_customer INT)
BEGIN
  DECLARE v_owner INT;
  DECLARE v_trip_status VARCHAR(20);
  DECLARE v_requested DATETIME;

  DECLARE EXIT HANDLER FOR SQLEXCEPTION
  BEGIN
    ROLLBACK;
    RESIGNAL;
  END;

  START TRANSACTION;

  SELECT b.Customer_ID, t.Status, t.Return_Requested_At INTO v_owner, v_trip_status, v_requested
    FROM Booking b JOIN Trip t ON t.Booking_ID = b.Booking_ID
   WHERE b.Booking_ID = p_booking FOR UPDATE;

  IF v_owner IS NULL THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'BOOKING_NOT_FOUND';
  END IF;
  IF v_owner <> p_customer THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'NOT_OWNER';
  END IF;
  IF v_trip_status <> 'InProgress' THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'TRIP_NOT_IN_PROGRESS';
  END IF;
  IF v_requested IS NOT NULL THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'RETURN_ALREADY_REQUESTED';
  END IF;

  UPDATE Trip SET Return_Requested_At = UTC_TIMESTAMP() WHERE Booking_ID = p_booking;

  COMMIT;
END $$

-- ---------------------------------------------------------------------
-- sp_cancel_booking: customer cancels. Free up to CANCEL_FREE_HOURS
-- before start, otherwise a fee of CANCEL_FEE_PCT of the estimate.
-- ---------------------------------------------------------------------
DROP PROCEDURE IF EXISTS sp_cancel_booking $$
CREATE PROCEDURE sp_cancel_booking(IN p_booking INT, IN p_customer INT, OUT p_fee DECIMAL(10,2))
BEGIN
  DECLARE v_owner INT;
  DECLARE v_status VARCHAR(20);
  DECLARE v_start DATETIME;
  DECLARE v_price DECIMAL(10,2);

  DECLARE EXIT HANDLER FOR SQLEXCEPTION
  BEGIN
    ROLLBACK;
    RESIGNAL;
  END;

  START TRANSACTION;

  SELECT Customer_ID, Status, Start_Date, Est_Price INTO v_owner, v_status, v_start, v_price
    FROM Booking WHERE Booking_ID = p_booking FOR UPDATE;

  IF v_owner IS NULL THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'BOOKING_NOT_FOUND';
  END IF;
  IF v_owner <> p_customer THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'NOT_OWNER';
  END IF;
  IF v_status <> 'Reserved' THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'NOT_CANCELLABLE';
  END IF;

  IF TIMESTAMPDIFF(MINUTE, UTC_TIMESTAMP(), v_start) >= fn_policy_num('CANCEL_FREE_HOURS') * 60 THEN
    SET p_fee = 0;
    UPDATE Booking SET Status = 'Cancelled', Payment_Status = 'Refunded' WHERE Booking_ID = p_booking;
  ELSE
    SET p_fee = ROUND(fn_policy_num('CANCEL_FEE_PCT') * v_price, 2);
    UPDATE Booking SET Status = 'Cancelled', Payment_Status = 'PartiallyRefunded' WHERE Booking_ID = p_booking;
  END IF;
  UPDATE Trip SET Status = 'Cancelled' WHERE Booking_ID = p_booking;
  -- a one-way return move planned for this booking is no longer needed
  UPDATE Relocation_Plan SET Status = 'Rejected' WHERE Booking_ID = p_booking AND Status = 'Approved';

  COMMIT;
END $$

-- ---------------------------------------------------------------------
-- sp_log_service: record a service and put the vehicle back in service.
-- ---------------------------------------------------------------------
DROP PROCEDURE IF EXISTS sp_log_service $$
CREATE PROCEDURE sp_log_service(IN p_vehicle INT, IN p_type VARCHAR(30), IN p_cost DECIMAL(10,2),
                                IN p_odometer INT, IN p_remarks VARCHAR(200))
BEGIN
  DECLARE v_status VARCHAR(20);
  DECLARE v_mileage INT;
  DECLARE v_odo INT;

  DECLARE EXIT HANDLER FOR SQLEXCEPTION
  BEGIN
    ROLLBACK;
    RESIGNAL;
  END;

  START TRANSACTION;

  SELECT Status, Mileage_KM INTO v_status, v_mileage FROM Vehicle WHERE Vehicle_ID = p_vehicle FOR UPDATE;
  IF v_status IS NULL THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'VEHICLE_NOT_FOUND';
  END IF;
  IF v_status = 'Retired' THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'VEHICLE_RETIRED';
  END IF;
  SET v_odo = COALESCE(p_odometer, v_mileage);
  IF v_odo < v_mileage THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'ODOMETER_INVALID';
  END IF;

  INSERT INTO Maintenance (Vehicle_ID, Service_Date, Service_Type, Cost, Odometer_At_Service, Remarks)
  VALUES (p_vehicle, UTC_DATE(), p_type, p_cost, v_odo, p_remarks);

  UPDATE Vehicle
     SET Last_Service_Date = UTC_DATE(),
         Mileage_KM = v_odo,
         Next_Service_KM = v_odo + fn_policy_num('SERVICE_INTERVAL_KM'),
         -- one step better, never above Excellent
         Vehicle_Condition = CASE Vehicle_Condition
                               WHEN 'Poor' THEN 'Fair' WHEN 'Fair' THEN 'Good' ELSE 'Excellent' END,
         Status = 'Available'
   WHERE Vehicle_ID = p_vehicle;

  UPDATE Entity_Flag SET Status = 'Resolved', Resolved_At = UTC_TIMESTAMP()
   WHERE Entity_Type = 'Vehicle' AND Entity_ID = p_vehicle AND Flag_Type = 'NeedsService' AND Status = 'Open';
  UPDATE Service_Request SET Status = 'Done', Resolved_At = UTC_TIMESTAMP()
   WHERE Vehicle_ID = p_vehicle AND Status = 'Open';

  COMMIT;
END $$

-- ---------------------------------------------------------------------
-- sp_execute_relocation: carry out an approved move of a car or driver.
-- ---------------------------------------------------------------------
DROP PROCEDURE IF EXISTS sp_execute_relocation $$
CREATE PROCEDURE sp_execute_relocation(IN p_plan INT, IN p_admin INT)
BEGIN
  DECLARE v_status, v_type, v_res_status, v_avail VARCHAR(20);
  DECLARE v_vehicle, v_driver, v_from, v_to, v_res_branch INT;
  DECLARE v_date DATE;
  DECLARE v_km DECIMAL(8,1);
  DECLARE v_mid, v_next_start DATETIME;
  DECLARE v_next_pickup, v_run INT;
  DECLARE v_cost DECIMAL(10,2);

  DECLARE EXIT HANDLER FOR SQLEXCEPTION
  BEGIN
    ROLLBACK;
    RESIGNAL;
  END;

  START TRANSACTION;

  SELECT Status, Resource_Type, Vehicle_ID, Driver_ID, From_Branch_ID, To_Branch_ID, Planned_Date, Distance_KM,
         Cost, Model_Run_ID
    INTO v_status, v_type, v_vehicle, v_driver, v_from, v_to, v_date, v_km, v_cost, v_run
    FROM Relocation_Plan WHERE Plan_ID = p_plan FOR UPDATE;

  IF v_status IS NULL THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'PLAN_NOT_FOUND';
  END IF;
  IF v_status <> 'Approved' THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'PLAN_NOT_APPROVED';
  END IF;

  SET v_mid = TIMESTAMP(v_date, '12:00:00');

  IF v_type = 'Vehicle' THEN
    SELECT Status, Branch_ID INTO v_res_status, v_res_branch FROM Vehicle WHERE Vehicle_ID = v_vehicle FOR UPDATE;
    IF v_res_branch <> v_from THEN
      SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'VEHICLE_NOT_AT_SOURCE';
    END IF;
    IF v_res_status <> 'Available' THEN
      SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'VEHICLE_NOT_AVAILABLE';
    END IF;
    -- A LENT car (moved here by an executed plan) stays until its return date: bringing it back early would
    -- undo the move it was lent for, and the optimizer would only propose the same move again.
    IF v_date > DATE(CONVERT_TZ(UTC_TIMESTAMP(), '+00:00', '+05:30'))
       AND EXISTS (SELECT 1 FROM Relocation_Plan rp
                    WHERE rp.Vehicle_ID = v_vehicle AND rp.Status = 'Executed' AND rp.To_Branch_ID = v_from
                      AND rp.Planned_Date < v_date) THEN
      SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'RETURN_NOT_DUE';
    END IF;
    -- The car must not be booked within 6 hours of the planned midday (the spec's rule) ...
    IF EXISTS (SELECT 1 FROM Booking WHERE Vehicle_ID = v_vehicle AND Status IN ('Reserved','Active')
                 AND Start_Date < v_mid + INTERVAL 6 HOUR AND End_Date > v_mid - INTERVAL 6 HOUR) THEN
      SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'VEHICLE_HAS_BOOKINGS';
    END IF;
    -- ... and its next booking must be either far enough away (RELOCATION_MIN_FREE_DAYS, so the car can be
    -- brought back in time) or start at the destination (then this move is what makes it possible).
    SELECT Start_Date, Pickup_Branch_ID INTO v_next_start, v_next_pickup FROM Booking
     WHERE Vehicle_ID = v_vehicle AND Status IN ('Reserved','Active') AND End_Date > v_mid - INTERVAL 6 HOUR
     ORDER BY Start_Date LIMIT 1;
    IF v_next_start IS NOT NULL AND v_next_pickup <> v_to
       AND v_next_start < TIMESTAMP(v_date) + INTERVAL fn_policy_num('RELOCATION_MIN_FREE_DAYS') DAY THEN
      SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'VEHICLE_HAS_BOOKINGS';
    END IF;
    UPDATE Vehicle SET Branch_ID = v_to, Mileage_KM = Mileage_KM + ROUND(v_km) WHERE Vehicle_ID = v_vehicle;
    -- The car is only lent: plan (already approved) its return for the day before its next booking.
    IF v_next_start IS NOT NULL AND v_next_pickup <> v_to THEN
      INSERT INTO Relocation_Plan (Resource_Type, Vehicle_ID, From_Branch_ID, To_Branch_ID, Planned_Date,
                                   Distance_KM, Cost, Reason, Model_Run_ID, Status, Decided_By)
      VALUES ('Vehicle', v_vehicle, v_to, v_next_pickup, DATE(v_next_start - INTERVAL 1 DAY), v_km, v_cost,
              CONCAT('Return before its booking on ', DATE_FORMAT(v_next_start, '%d %b %Y')), v_run, 'Approved', p_admin);
    END IF;
  ELSE
    SELECT Status, Availability, Branch_ID INTO v_res_status, v_avail, v_res_branch
      FROM Driver WHERE Driver_ID = v_driver FOR UPDATE;
    IF v_res_status <> 'Active' OR v_avail <> 'Available' OR v_res_branch <> v_from THEN
      SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'DRIVER_NOT_AVAILABLE';
    END IF;
    IF EXISTS (SELECT 1 FROM Trip t JOIN Booking b ON b.Booking_ID = t.Booking_ID
                WHERE t.Driver_ID = v_driver AND t.Status IN ('Scheduled','InProgress')
                  AND b.End_Date > v_mid - INTERVAL 6 HOUR) THEN
      SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'DRIVER_HAS_TRIPS';
    END IF;
    UPDATE Driver SET Branch_ID = v_to WHERE Driver_ID = v_driver;
  END IF;

  -- the company moved it itself, so the customer deal for this move (if any) is off
  UPDATE Relocation_Deal SET Status = 'Withdrawn' WHERE Plan_ID = p_plan AND Status = 'Open';

  UPDATE Relocation_Plan
     SET Status = 'Executed', Executed_At = UTC_TIMESTAMP(), Decided_By = COALESCE(Decided_By, p_admin)
   WHERE Plan_ID = p_plan;

  COMMIT;
END $$

-- ---------------------------------------------------------------------
-- Novelty 1: a customer takes a Relocation Deal. The booking itself goes
-- through sp_create_booking (all its checks, the vehicle row lock and the
-- overlap trigger), so two customers can never take the same move. Then the
-- deal is marked Taken and the plan Executed in one transaction; if an admin
-- withdrew the deal meanwhile, the new booking is cancelled again.
-- ---------------------------------------------------------------------
DROP PROCEDURE IF EXISTS sp_take_relocation_deal $$
CREATE PROCEDURE sp_take_relocation_deal(IN p_deal INT, IN p_customer INT, OUT p_booking_id INT)
BEGIN
  DECLARE v_status, v_plan_status VARCHAR(20);
  DECLARE v_plan, v_vehicle, v_from, v_to INT;
  DECLARE v_start, v_end DATETIME;
  DECLARE v_km DECIMAL(8,1);
  DECLARE v_price DECIMAL(10,2);

  DECLARE EXIT HANDLER FOR SQLEXCEPTION
  BEGIN
    ROLLBACK;
    RESIGNAL;
  END;

  SELECT d.Status, d.Plan_ID, d.Pickup_At, d.Drop_By, d.Deal_Price, rp.Status, rp.Vehicle_ID,
         rp.From_Branch_ID, rp.To_Branch_ID, rp.Distance_KM
    INTO v_status, v_plan, v_start, v_end, v_price, v_plan_status, v_vehicle, v_from, v_to, v_km
    FROM Relocation_Deal d JOIN Relocation_Plan rp ON rp.Plan_ID = d.Plan_ID
   WHERE d.Deal_ID = p_deal;

  IF v_status IS NULL THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'DEAL_NOT_FOUND';
  END IF;
  IF v_status <> 'Open' OR v_plan_status <> 'Approved' OR v_start <= UTC_TIMESTAMP() THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'DEAL_NOT_OPEN';
  END IF;

  -- one-way booking From -> To at the deal price (commits on its own)
  CALL sp_create_booking(p_customer, v_vehicle, v_from, v_to, v_start, v_end, v_km, FALSE, NULL, v_price,
                         CONCAT('DEAL-', p_deal), p_booking_id);

  START TRANSACTION;
  UPDATE Relocation_Deal SET Status = 'Taken', Booking_ID = p_booking_id
   WHERE Deal_ID = p_deal AND Status = 'Open';
  IF ROW_COUNT() = 0 THEN
    -- withdrawn between our check and the booking: undo the booking
    UPDATE Booking SET Status = 'Cancelled', Payment_Status = 'Refunded' WHERE Booking_ID = p_booking_id;
    UPDATE Trip SET Status = 'Cancelled' WHERE Booking_ID = p_booking_id;
    COMMIT;
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'DEAL_NOT_OPEN';
  END IF;
  -- the customer drives it: no company driver, no relocation cost
  UPDATE Relocation_Plan SET Status = 'Executed', Executed_At = UTC_TIMESTAMP(), Cost = 0
   WHERE Plan_ID = v_plan;
  COMMIT;
END $$

DELIMITER ;
