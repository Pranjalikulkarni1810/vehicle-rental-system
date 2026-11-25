-- =====================================================================
-- views.sql : derived values, computed when read, never stored.
-- Storing them (e.g. Vehicle.Age) would go stale and break 3NF/BCNF,
-- because they depend on other columns plus "today".
-- =====================================================================

-- Vehicle + its type facts (seats, class) + derived service information.
-- Age_Years is NULL when the year of manufacture was not recorded.
CREATE OR REPLACE VIEW v_vehicle_status AS
SELECT v.*,
       vt.Seating_Cap,
       vt.Vehicle_Class,
       YEAR(UTC_DATE()) - v.Year_Mfg                         AS Age_Years,
       v.Next_Service_KM - v.Mileage_KM                      AS KMs_To_Service,
       CAST(fn_policy_num('SERVICE_INTERVAL_DAYS') AS SIGNED)
         - DATEDIFF(UTC_DATE(), v.Last_Service_Date)         AS Days_To_Service
  FROM Vehicle v
  JOIN Vehicle_Type vt ON vt.Type = v.Type;

-- Per customer: completed trips, money spent, current loyalty discount.
CREATE OR REPLACE VIEW v_customer_stats AS
SELECT c.Customer_ID,
       COUNT(t.Trip_ID)                              AS Previous_Trips,
       COALESCE(SUM(t.Final_Price), 0)               AS Total_Spent,
       fn_loyalty_discount(COUNT(t.Trip_ID))         AS Loyalty_Discount
  FROM Customer c
  LEFT JOIN Booking b ON b.Customer_ID = c.Customer_ID AND b.Status = 'Completed'
  LEFT JOIN Trip t    ON t.Booking_ID = b.Booking_ID   AND t.Status = 'Completed'
 GROUP BY c.Customer_ID;

-- Per driver and calendar month: live trips and booked working hours.
-- (Month is that of the booking start, the same rule the trigger uses.)
CREATE OR REPLACE VIEW v_driver_month_load AS
SELECT t.Driver_ID,
       DATE_FORMAT(b.Start_Date, '%Y-%m')                       AS Month,
       COUNT(*)                                                  AS Trips_This_Month,
       SUM(fn_booking_driver_hours(b.Start_Date, b.End_Date))   AS Hours_Booked
  FROM Trip t
  JOIN Booking b ON b.Booking_ID = t.Booking_ID
 WHERE t.Driver_ID IS NOT NULL AND t.Status <> 'Cancelled'
 GROUP BY t.Driver_ID, DATE_FORMAT(b.Start_Date, '%Y-%m');

-- Per branch and class: fleet size and vehicles free right now.
-- The CROSS JOIN makes sure every branch shows both classes, even with 0.
CREATE OR REPLACE VIEW v_branch_stock AS
SELECT br.Branch_ID,
       cls.Vehicle_Class,
       COUNT(vs.Vehicle_ID) AS Total,
       COALESCE(SUM(vs.Status = 'Available' AND NOT EXISTS (
           SELECT 1 FROM Booking b
            WHERE b.Vehicle_ID = vs.Vehicle_ID AND b.Status = 'Active')), 0) AS Available_Now
  FROM Branch br
 CROSS JOIN (SELECT 'TwoWheeler' AS Vehicle_Class UNION ALL SELECT 'FourWheeler') cls
  LEFT JOIN v_vehicle_status vs
         ON vs.Branch_ID = br.Branch_ID AND vs.Vehicle_Class = cls.Vehicle_Class AND vs.Status <> 'Retired'
 GROUP BY br.Branch_ID, cls.Vehicle_Class;

-- Monthly profit per branch.
--  Revenue / operating cost: completed trips, by pickup branch and month of return.
--  Driver cost: salaries of drivers based at the branch who had joined by that month
--               (uses CURRENT branch and salary - a simplification, see DECISIONS.md).
--  Maintenance: by the vehicle's current branch (Maintenance has no branch column).
--  Relocation: executed plans, charged to the source branch.
CREATE OR REPLACE VIEW v_profit_monthly AS
WITH trips AS (
  SELECT DATE_FORMAT(t.End_Time, '%Y-%m') AS Month, b.Pickup_Branch_ID AS Branch_ID,
         SUM(t.Final_Price) AS Revenue,
         SUM(t.Distance_KM * vtc.Operating_Cost_Per_KM) AS Operating_Cost
    FROM Trip t
    JOIN Booking b            ON b.Booking_ID = t.Booking_ID
    JOIN Vehicle v            ON v.Vehicle_ID = b.Vehicle_ID
    JOIN Vehicle_Type vtc ON vtc.Type = v.Type
   WHERE t.Status = 'Completed'
   GROUP BY Month, b.Pickup_Branch_ID
),
maint AS (
  SELECT DATE_FORMAT(m.Service_Date, '%Y-%m') AS Month, v.Branch_ID, SUM(m.Cost) AS Maintenance_Cost
    FROM Maintenance m JOIN Vehicle v ON v.Vehicle_ID = m.Vehicle_ID
   GROUP BY Month, v.Branch_ID
),
reloc AS (
  SELECT DATE_FORMAT(Executed_At, '%Y-%m') AS Month, From_Branch_ID AS Branch_ID, SUM(Cost) AS Relocation_Cost
    FROM Relocation_Plan WHERE Status = 'Executed'
   GROUP BY Month, From_Branch_ID
),
months AS (
  SELECT Month, Branch_ID FROM trips
  UNION SELECT Month, Branch_ID FROM maint
  UNION SELECT Month, Branch_ID FROM reloc
),
drivers AS (
  SELECT mo.Month, mo.Branch_ID, COALESCE(SUM(d.Monthly_Salary), 0) AS Driver_Cost
    FROM months mo
    LEFT JOIN Driver d ON d.Branch_ID = mo.Branch_ID AND d.Status = 'Active'
                      AND DATE_FORMAT(d.Joined_On, '%Y-%m') <= mo.Month
   GROUP BY mo.Month, mo.Branch_ID
)
SELECT mo.Month, mo.Branch_ID,
       ROUND(COALESCE(tr.Revenue, 0), 2)           AS Revenue,
       ROUND(COALESCE(tr.Operating_Cost, 0), 2)    AS Operating_Cost,
       ROUND(dr.Driver_Cost, 2)                    AS Driver_Cost,
       ROUND(COALESCE(ma.Maintenance_Cost, 0), 2)  AS Maintenance_Cost,
       ROUND(COALESCE(re.Relocation_Cost, 0), 2)   AS Relocation_Cost,
       ROUND(COALESCE(tr.Revenue, 0) - COALESCE(tr.Operating_Cost, 0) - dr.Driver_Cost
             - COALESCE(ma.Maintenance_Cost, 0) - COALESCE(re.Relocation_Cost, 0), 2) AS Profit,
       ROUND(100 * (COALESCE(tr.Revenue, 0) - COALESCE(tr.Operating_Cost, 0) - dr.Driver_Cost
             - COALESCE(ma.Maintenance_Cost, 0) - COALESCE(re.Relocation_Cost, 0))
             / NULLIF(tr.Revenue, 0), 2)           AS Margin_Pct
  FROM months mo
  JOIN drivers dr     ON dr.Month = mo.Month AND dr.Branch_ID = mo.Branch_ID
  LEFT JOIN trips tr  ON tr.Month = mo.Month AND tr.Branch_ID = mo.Branch_ID
  LEFT JOIN maint ma  ON ma.Month = mo.Month AND ma.Branch_ID = mo.Branch_ID
  LEFT JOIN reloc re  ON re.Month = mo.Month AND re.Branch_ID = mo.Branch_ID;
