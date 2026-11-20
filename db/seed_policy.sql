-- =====================================================================
-- seed_policy.sql : business constants (Policy) and per-type rates
-- (Vehicle_Type_Cost). Safe to re-run: an existing Policy value is KEPT
-- (an admin may have changed it); only the description is refreshed.
-- All numbers are our own assumptions for a student project.
-- =====================================================================

INSERT INTO Policy (Policy_Key, Policy_Value, Description) VALUES
 ('MIN_KM_PER_DAY_BILLED',          '80',    'A booking is billed for at least this many km per day'),
 ('TARGET_MARGIN_FLOOR',            '0.12',  'A quote is never priced below cost / (1 - this)'),
 ('ROAD_DISTANCE_FACTOR',           '1.30',  'Road distance = straight-line distance x this'),
 ('AVG_SPEED_KMPH',                 '30',    'Average city speed used to estimate hours'),
 ('SERVICE_INTERVAL_KM',            '5000',  'Kilometres between services'),
 ('SERVICE_INTERVAL_DAYS',          '180',   'Days between services'),
 ('SERVICE_BUFFER_KM',              '50',    'Hide a vehicle if km to service < trip km + this'),
 ('DRIVER_CHARGE_PER_DAY',          '1200',  'Customer charge per driver day (up to 10 hours)'),
 ('DRIVER_EXTRA_HOUR_CHARGE',       '150',   'Customer charge per driver hour over 10 per day'),
 ('MIN_TRIPS_PER_MONTH_DRIVER',     '8',     'Drivers below this get assignment priority'),
 ('MAX_TRIPS_PER_MONTH_DRIVER',     '22',    'Hard cap on driver trips per month (enforced by trigger)'),
 ('MAX_DRIVER_HOURS_PER_MONTH',     '208',   'Hard cap on driver booked hours per month (trigger)'),
 ('MAX_DRIVER_HOURS_PER_DAY',       '10',    'Driver working hours per booked day'),
 ('DEMAND_SAFETY_FACTOR',           '1.15',  'Plan stock for this much above forecast'),
 ('RELOCATION_LOOKAHEAD_DAYS',      '2',     'Relocation planning window in days'),
 ('RELOCATION_UNMET_PENALTY',       '1500',  'Rupees lost per unmet booking (optimizer penalty)'),
 ('DRIVER_TRAVEL_COST_PER_KM',      '6',     'Rupees per km to move a driver between branches'),
 ('ONE_WAY_BASE_PREMIUM',           '0.10',  'One-way trips cost this much more ...'),
 ('ONE_WAY_DISTANCE_PREMIUM_PER_KM','0.002', '... plus this per road km (total factor capped at 1.25)'),
 ('ONE_WAY_RELOCATION_DISCOUNT',    '0.92',  'One-way factor when the trip moves a car from surplus to deficit'),
 ('CANCEL_FREE_HOURS',              '24',    'Free cancellation up to this many hours before start'),
 ('CANCEL_FEE_PCT',                 '0.20',  'Cancellation fee (share of estimated price) after the free window'),
 ('LOYALTY_TIERS',                  '[[3,0.03],[6,0.05],[10,0.08],[20,0.12]]', 'Pairs of (completed trips, discount)'),
 ('RATING_WINDOW',                  '10',    'Last N ratings used by the rating rules'),
 ('RATING_MIN_SAMPLES',             '5',     'Minimum ratings before any rating rule fires'),
 ('VEHICLE_SERVICE_THRESHOLD',      '3.0',   'Average car score below this -> NeedsService'),
 ('VEHICLE_RETIRE_THRESHOLD',       '2.5',   'Average car score below this within 90 days of service -> RetireReview'),
 ('DRIVER_REDUCE_THRESHOLD',        '3.0',   'Average driver score below this -> priority weight 0.5'),
 ('DRIVER_TERMINATION_THRESHOLD',   '2.5',   'Average driver score below this with >= 10 ratings -> TerminationReview'),
 ('VALUE_PRICE_CUT_THRESHOLD',      '3.0',   'Average value score below this -> cut vehicle price multiplier'),
 ('PRICE_CUT_STEP',                 '0.05',  'Each rating-based price cut is this big'),
 ('MIN_VEHICLE_PRICE_MULTIPLIER',   '0.85',  'Floor for the rating-based price multiplier'),
 ('DEMAND_MULT_MIN',                '0.85',  'Lowest demand multiplier the pricing model may choose'),
 ('DEMAND_MULT_MAX',                '1.40',  'Highest demand multiplier the pricing model may choose'),
 ('DEMAND_MULT_STEP',               '0.05',  'Grid step for the demand multiplier search')
AS new_row
ON DUPLICATE KEY UPDATE Description = new_row.Description;

-- Per-type reference rates (Section 4.1). Operating cost and service reserve
-- per km are ASSUMPTIONS. Pricing (Python) and the profit view (SQL) both read
-- this table, so the numbers live in exactly one place.
INSERT INTO Vehicle_Type_Cost (Type, Default_Seats, Base_Rate, Operating_Cost_Per_KM, Service_Reserve_Per_KM) VALUES
 ('Scooter',   2,  4.00, 1.50, 0.40),
 ('Bike',      2,  5.00, 2.00, 0.50),
 ('Hatchback', 5,  9.00, 4.00, 0.80),
 ('Sedan',     5, 11.00, 4.80, 0.90),
 ('SUV',       7, 15.00, 7.00, 1.30),
 ('Jeep',      5, 16.00, 7.50, 1.40)
AS new_row
ON DUPLICATE KEY UPDATE Default_Seats = new_row.Default_Seats, Base_Rate = new_row.Base_Rate,
  Operating_Cost_Per_KM = new_row.Operating_Cost_Per_KM, Service_Reserve_Per_KM = new_row.Service_Reserve_Per_KM;
