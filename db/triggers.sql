-- =====================================================================
-- triggers.sql : integrity rules the database enforces by itself,
-- no matter which program writes the data (API, seed script, SQL console).
-- Safe to re-run: every trigger is dropped and re-created.
-- =====================================================================

DELIMITER $$

-- ---------------------------------------------------------------------
-- A vehicle can never have two live bookings whose time windows overlap.
-- Two windows [s1,e1) and [s2,e2) overlap when s1 < e2 AND e1 > s2.
-- ---------------------------------------------------------------------
DROP TRIGGER IF EXISTS trg_booking_no_overlap_ins $$
CREATE TRIGGER trg_booking_no_overlap_ins BEFORE INSERT ON Booking
FOR EACH ROW
BEGIN
  IF NEW.Status IN ('Reserved','Active') AND EXISTS (
       SELECT 1 FROM Booking b
        WHERE b.Vehicle_ID = NEW.Vehicle_ID
          AND b.Status IN ('Reserved','Active')
          AND b.Start_Date < NEW.End_Date AND b.End_Date > NEW.Start_Date) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'VEHICLE_OVERLAP';
  END IF;
END $$

DROP TRIGGER IF EXISTS trg_booking_no_overlap_upd $$
CREATE TRIGGER trg_booking_no_overlap_upd BEFORE UPDATE ON Booking
FOR EACH ROW
BEGIN
  IF NEW.Status IN ('Reserved','Active') AND EXISTS (
       SELECT 1 FROM Booking b
        WHERE b.Vehicle_ID = NEW.Vehicle_ID
          AND b.Booking_ID <> NEW.Booking_ID          -- ignore the row itself
          AND b.Status IN ('Reserved','Active')
          AND b.Start_Date < NEW.End_Date AND b.End_Date > NEW.Start_Date) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'VEHICLE_OVERLAP';
  END IF;
END $$

-- ---------------------------------------------------------------------
-- Driver rules on Trip. The four checks are shared by the INSERT and
-- UPDATE triggers through this helper procedure (p_self = the trip being
-- updated, so it is not counted against itself; NULL on insert).
-- ---------------------------------------------------------------------
DROP PROCEDURE IF EXISTS sp_check_driver_for_trip $$
CREATE PROCEDURE sp_check_driver_for_trip(IN p_driver INT, IN p_booking INT, IN p_self INT)
BEGIN
  DECLARE v_start, v_end, v_month_start DATETIME;
  DECLARE v_trips INT;
  DECLARE v_hours DECIMAL(10,2);

  SELECT Start_Date, End_Date INTO v_start, v_end FROM Booking WHERE Booking_ID = p_booking;
  SET v_month_start = TIMESTAMP(DATE_FORMAT(v_start, '%Y-%m-01'));

  -- 1) driver must be Active
  IF NOT EXISTS (SELECT 1 FROM Driver WHERE Driver_ID = p_driver AND Status = 'Active') THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'DRIVER_NOT_ACTIVE';
  END IF;

  -- 2) no other live trip of this driver overlaps this booking window
  IF EXISTS (SELECT 1 FROM Trip t JOIN Booking b ON b.Booking_ID = t.Booking_ID
              WHERE t.Driver_ID = p_driver AND t.Status <> 'Cancelled'
                AND t.Trip_ID <> COALESCE(p_self, -1)
                AND b.Start_Date < v_end AND b.End_Date > v_start) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'DRIVER_OVERLAP';
  END IF;

  -- 3) and 4) monthly caps, counted in the calendar month of the booking start
  SELECT COUNT(*), COALESCE(SUM(fn_booking_driver_hours(b.Start_Date, b.End_Date)), 0)
    INTO v_trips, v_hours
    FROM Trip t JOIN Booking b ON b.Booking_ID = t.Booking_ID
   WHERE t.Driver_ID = p_driver AND t.Status <> 'Cancelled'
     AND t.Trip_ID <> COALESCE(p_self, -1)
     AND b.Start_Date >= v_month_start AND b.Start_Date < v_month_start + INTERVAL 1 MONTH;

  IF v_trips >= fn_policy_num('MAX_TRIPS_PER_MONTH_DRIVER') THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'DRIVER_MONTH_LIMIT';
  END IF;
  IF v_hours + fn_booking_driver_hours(v_start, v_end) > fn_policy_num('MAX_DRIVER_HOURS_PER_MONTH') THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'DRIVER_HOURS_LIMIT';
  END IF;
END $$

-- Legacy import: the teammates' dataset contains COMPLETED trips that break
-- these driver rules (a driver on two trips at once, months over the hour
-- cap). They are recorded history, so the importer loads them with the
-- session variable @legacy_import = 1. Every new trip is always checked.
DROP TRIGGER IF EXISTS trg_trip_driver_checks_ins $$
CREATE TRIGGER trg_trip_driver_checks_ins BEFORE INSERT ON Trip
FOR EACH ROW
BEGIN
  IF NEW.Driver_ID IS NOT NULL AND NEW.Status <> 'Cancelled' AND COALESCE(@legacy_import, 0) = 0 THEN
    CALL sp_check_driver_for_trip(NEW.Driver_ID, NEW.Booking_ID, NULL);
  END IF;
END $$

-- On UPDATE we re-check only when a driver is (re)assigned or a cancelled
-- trip is revived. Starting or completing a trip with the SAME driver must
-- not fail just because, say, the driver was suspended during the trip.
DROP TRIGGER IF EXISTS trg_trip_driver_checks_upd $$
CREATE TRIGGER trg_trip_driver_checks_upd BEFORE UPDATE ON Trip
FOR EACH ROW
BEGIN
  IF NEW.Driver_ID IS NOT NULL AND NEW.Status <> 'Cancelled'
     AND (NOT (OLD.Driver_ID <=> NEW.Driver_ID) OR OLD.Status = 'Cancelled') THEN
    CALL sp_check_driver_for_trip(NEW.Driver_ID, NEW.Booking_ID, NEW.Trip_ID);
  END IF;
END $$

-- ---------------------------------------------------------------------
-- A rating is only allowed for a completed trip, only by the customer
-- who booked it, and only with a driver score if there was a driver.
-- ---------------------------------------------------------------------
DROP TRIGGER IF EXISTS trg_rating_only_after_completion $$
CREATE TRIGGER trg_rating_only_after_completion BEFORE INSERT ON Rating
FOR EACH ROW
BEGIN
  DECLARE v_status VARCHAR(20);
  DECLARE v_customer, v_driver INT;

  SELECT t.Status, b.Customer_ID, t.Driver_ID INTO v_status, v_customer, v_driver
    FROM Trip t JOIN Booking b ON b.Booking_ID = t.Booking_ID
   WHERE t.Trip_ID = NEW.Trip_ID;

  IF v_status IS NULL OR v_status <> 'Completed' OR v_customer <> NEW.Customer_ID THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'RATING_NOT_ALLOWED';
  END IF;
  IF v_driver IS NULL AND NEW.Driver_Score IS NOT NULL THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'RATING_NOT_ALLOWED';
  END IF;
END $$

-- ---------------------------------------------------------------------
-- Retirement is final: a Retired vehicle can never come back into service.
-- ---------------------------------------------------------------------
DROP TRIGGER IF EXISTS trg_vehicle_status_guard $$
CREATE TRIGGER trg_vehicle_status_guard BEFORE UPDATE ON Vehicle
FOR EACH ROW
BEGIN
  IF OLD.Status = 'Retired' AND NEW.Status <> 'Retired' THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'VEHICLE_RETIRED';
  END IF;
END $$

-- ---------------------------------------------------------------------
-- Novelty 1: if a customer cancels a booking that took a Relocation Deal,
-- the deal opens again and the move goes back to the admins (with its
-- original company-driver cost), so the car still gets where it is needed.
-- ---------------------------------------------------------------------
DROP TRIGGER IF EXISTS trg_deal_reopen_on_cancel $$
CREATE TRIGGER trg_deal_reopen_on_cancel AFTER UPDATE ON Booking
FOR EACH ROW
BEGIN
  DECLARE v_plan INT;
  DECLARE v_cost DECIMAL(10,2);
  IF NEW.Status = 'Cancelled' AND OLD.Status <> 'Cancelled' THEN
    SELECT Plan_ID, Plan_Cost INTO v_plan, v_cost FROM Relocation_Deal
     WHERE Booking_ID = NEW.Booking_ID AND Status = 'Taken';
    IF v_plan IS NOT NULL THEN
      UPDATE Relocation_Deal SET Status = 'Open', Booking_ID = NULL WHERE Booking_ID = NEW.Booking_ID;
      UPDATE Relocation_Plan SET Status = 'Approved', Executed_At = NULL, Cost = v_cost WHERE Plan_ID = v_plan;
    END IF;
  END IF;
END $$

DELIMITER ;
