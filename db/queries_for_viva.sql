-- =====================================================================
-- queries_for_viva.sql : 20 example queries a lecturer may ask for.
-- Run them in any MySQL client connected to `vehicle_rental` after seeding.
-- Each query has a name (Q1..Q20) and one line saying what it shows.
-- =====================================================================

-- Q1  4-table JOIN: full booking details (customer, vehicle, both branches).
SELECT b.Booking_ID, c.Name AS Customer, v.Reg_No, v.Type,
       pb.Branch_Name AS Pickup, db.Branch_Name AS Dropoff, b.Start_Date, b.End_Date, b.Status
  FROM Booking b
  JOIN Customer c ON c.Customer_ID = b.Customer_ID
  JOIN Vehicle  v ON v.Vehicle_ID  = b.Vehicle_ID
  JOIN Branch  pb ON pb.Branch_ID  = b.Pickup_Branch_ID
  JOIN Branch  db ON db.Branch_ID  = b.Drop_Branch_ID
 ORDER BY b.Start_Date DESC
 LIMIT 20;

-- Q2  GROUP BY: total revenue of completed trips per pickup branch.
SELECT br.Branch_Name, COUNT(*) AS Trips, ROUND(SUM(t.Final_Price), 2) AS Revenue
  FROM Trip t
  JOIN Booking b ON b.Booking_ID = t.Booking_ID
  JOIN Branch br ON br.Branch_ID = b.Pickup_Branch_ID
 WHERE t.Status = 'Completed'
 GROUP BY br.Branch_Name
 ORDER BY Revenue DESC;

-- Q3  HAVING: vehicle types whose average trip distance is above 150 km.
SELECT v.Type, ROUND(AVG(t.Distance_KM), 1) AS Avg_KM, COUNT(*) AS Trips
  FROM Trip t JOIN Booking b ON b.Booking_ID = t.Booking_ID JOIN Vehicle v ON v.Vehicle_ID = b.Vehicle_ID
 WHERE t.Status = 'Completed'
 GROUP BY v.Type
HAVING AVG(t.Distance_KM) > 150;

-- Q4  Correlated subquery: customers who booked more often than the average customer.
SELECT c.Customer_ID, c.Name,
       (SELECT COUNT(*) FROM Booking b WHERE b.Customer_ID = c.Customer_ID) AS Bookings
  FROM Customer c
 WHERE (SELECT COUNT(*) FROM Booking b WHERE b.Customer_ID = c.Customer_ID) >
       (SELECT COUNT(*) / COUNT(DISTINCT Customer_ID) FROM Booking)
 ORDER BY Bookings DESC
 LIMIT 20;

-- Q5  NOT EXISTS: vehicles that have never been booked.
SELECT v.Vehicle_ID, v.Reg_No, v.Type
  FROM Vehicle v
 WHERE NOT EXISTS (SELECT 1 FROM Booking b WHERE b.Vehicle_ID = v.Vehicle_ID);

-- Q6  Window function: rank vehicles by average car rating inside each branch.
SELECT Branch_Name, Reg_No, Type, Avg_Car_Score,
       RANK() OVER (PARTITION BY Branch_Name ORDER BY Avg_Car_Score DESC) AS Rank_In_Branch
  FROM (SELECT br.Branch_Name, v.Reg_No, v.Type, ROUND(AVG(r.Car_Score), 2) AS Avg_Car_Score
          FROM Rating r
          JOIN Trip t    ON t.Trip_ID = r.Trip_ID
          JOIN Booking b ON b.Booking_ID = t.Booking_ID
          JOIN Vehicle v ON v.Vehicle_ID = b.Vehicle_ID
          JOIN Branch br ON br.Branch_ID = v.Branch_ID
         GROUP BY br.Branch_Name, v.Reg_No, v.Type) AS per_vehicle
 ORDER BY Branch_Name, Rank_In_Branch;

-- Q7  CTE: company-wide monthly profit and margin from the profit view.
WITH monthly AS (
  SELECT Month, SUM(Revenue) AS Revenue, SUM(Profit) AS Profit
    FROM v_profit_monthly GROUP BY Month
)
SELECT Month, Revenue, Profit, ROUND(100 * Profit / NULLIF(Revenue, 0), 1) AS Margin_Pct
  FROM monthly ORDER BY Month;

-- Q8  Recursive CTE: list the next 7 calendar days and the forecast for each (0 if none).
WITH RECURSIVE days AS (
  SELECT UTC_DATE() AS d
  UNION ALL SELECT d + INTERVAL 1 DAY FROM days WHERE d < UTC_DATE() + INTERVAL 6 DAY
)
SELECT days.d AS Day, COALESCE(SUM(f.Predicted_Bookings), 0) AS Predicted_Bookings
  FROM days LEFT JOIN Demand_Forecast f ON f.Forecast_Date = days.d
 GROUP BY days.d ORDER BY days.d;

-- Q9  UNION: one list of every open problem (flags) with a readable name.
SELECT 'Vehicle' AS Kind, v.Reg_No AS Name, f.Flag_Type, f.Reason
  FROM Entity_Flag f JOIN Vehicle v ON v.Vehicle_ID = f.Entity_ID
 WHERE f.Entity_Type = 'Vehicle' AND f.Status = 'Open'
UNION
SELECT 'Driver', d.Name, f.Flag_Type, f.Reason
  FROM Entity_Flag f JOIN Driver d ON d.Driver_ID = f.Entity_ID
 WHERE f.Entity_Type = 'Driver' AND f.Status = 'Open';

-- Q10 View usage: vehicles close to their next service (derived columns come from the view).
SELECT Reg_No, Type, Mileage_KM, KMs_To_Service, Days_To_Service
  FROM v_vehicle_status
 WHERE Status <> 'Retired' AND (KMs_To_Service < 500 OR Days_To_Service < 15)
 ORDER BY KMs_To_Service;

-- Q11 EXPLAIN: the overlap check uses the index ix_booking_vehicle_window (see the "key" column).
EXPLAIN
SELECT 1 FROM Booking b
 WHERE b.Vehicle_ID = 1 AND b.Status IN ('Reserved','Active')
   AND b.Start_Date < '2026-12-05 10:00:00' AND b.End_Date > '2026-12-04 10:00:00';

-- Q12 LEFT JOIN + COALESCE: every driver with trips this month (0 if none).
SELECT d.Driver_ID, d.Name, COALESCE(l.Trips_This_Month, 0) AS Trips_This_Month,
       COALESCE(l.Hours_Booked, 0) AS Hours_Booked
  FROM Driver d
  LEFT JOIN v_driver_month_load l ON l.Driver_ID = d.Driver_ID AND l.Month = DATE_FORMAT(UTC_DATE(), '%Y-%m')
 ORDER BY Trips_This_Month;

-- Q13 Stored function in a query: where each vehicle will be tomorrow at noon.
SELECT v.Reg_No, b1.Branch_Name AS Now_At,
       b2.Branch_Name AS Tomorrow_Noon_At
  FROM Vehicle v
  JOIN Branch b1 ON b1.Branch_ID = v.Branch_ID
  JOIN Branch b2 ON b2.Branch_ID = fn_vehicle_branch_at(v.Vehicle_ID, TIMESTAMP(UTC_DATE() + INTERVAL 1 DAY, '12:00:00'))
 WHERE v.Branch_ID <> fn_vehicle_branch_at(v.Vehicle_ID, TIMESTAMP(UTC_DATE() + INTERVAL 1 DAY, '12:00:00'));

-- Q14 Loyalty: customers and their discount via the view (uses fn_loyalty_discount).
SELECT c.Name, s.Previous_Trips, s.Loyalty_Discount, s.Total_Spent
  FROM v_customer_stats s JOIN Customer c ON c.Customer_ID = s.Customer_ID
 ORDER BY s.Previous_Trips DESC
 LIMIT 15;

-- Q15 Self join: pairs of bookings by the same customer on the same day (possible group trips).
SELECT a.Customer_ID, DATE(a.Start_Date) AS Day, a.Booking_ID AS Booking_1, b.Booking_ID AS Booking_2
  FROM Booking a JOIN Booking b
    ON a.Customer_ID = b.Customer_ID AND DATE(a.Start_Date) = DATE(b.Start_Date) AND a.Booking_ID < b.Booking_ID
 LIMIT 20;

-- Q16 CASE + GROUP BY: share of one-way trips per pickup branch.
SELECT br.Branch_Name,
       ROUND(100 * AVG(CASE WHEN b.Pickup_Branch_ID <> b.Drop_Branch_ID THEN 1 ELSE 0 END), 1) AS One_Way_Pct
  FROM Booking b JOIN Branch br ON br.Branch_ID = b.Pickup_Branch_ID
 GROUP BY br.Branch_Name;

-- Q17 Net flow of cars: completed trips ending minus starting at each branch (shows the imbalance).
SELECT br.Branch_Name,
       SUM(b.Drop_Branch_ID = br.Branch_ID) - SUM(b.Pickup_Branch_ID = br.Branch_ID) AS Net_Inflow
  FROM Branch br JOIN Booking b ON br.Branch_ID IN (b.Pickup_Branch_ID, b.Drop_Branch_ID)
 WHERE b.Status = 'Completed'
 GROUP BY br.Branch_Name
 ORDER BY Net_Inflow DESC;

-- Q18 Window LAG: month-over-month change in bookings.
SELECT Month, Bookings, Bookings - LAG(Bookings) OVER (ORDER BY Month) AS Change_From_Last_Month
  FROM (SELECT DATE_FORMAT(Start_Date, '%Y-%m') AS Month, COUNT(*) AS Bookings
          FROM Booking GROUP BY Month) m
 ORDER BY Month;

-- Q19 IN subquery: maintenance cost of vehicles that currently have an open flag.
SELECT v.Reg_No, ROUND(SUM(m.Cost), 2) AS Maintenance_Cost
  FROM Maintenance m JOIN Vehicle v ON v.Vehicle_ID = m.Vehicle_ID
 WHERE v.Vehicle_ID IN (SELECT Entity_ID FROM Entity_Flag WHERE Entity_Type = 'Vehicle' AND Status = 'Open')
 GROUP BY v.Reg_No;

-- Q20 Supply vs stock: branches where the free fleet is below the forecast for tomorrow.
SELECT br.Branch_Name, s.Vehicle_Class, s.Available_Now, f.Predicted_Bookings
  FROM v_branch_stock s
  JOIN Branch br ON br.Branch_ID = s.Branch_ID
  JOIN Demand_Forecast f ON f.Branch_ID = s.Branch_ID AND f.Vehicle_Class = s.Vehicle_Class
                        AND f.Forecast_Date = UTC_DATE() + INTERVAL 1 DAY
 WHERE s.Available_Now < f.Predicted_Bookings;
