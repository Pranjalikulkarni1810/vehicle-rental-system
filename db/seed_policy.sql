-- =====================================================================
-- seed_policy.sql : business constants (Policy) and per-type rates
-- (Vehicle_Type). Safe to re-run: an existing Policy value is KEPT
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
 ('RELOCATION_MIN_FREE_DAYS',       '3',     'A car is only lent to another branch if its next booking is at least this many days after the move'),
 ('RELOCATION_UNMET_PENALTY',       '5000',  'Rupees lost per unmet booking (optimizer penalty; about the profit of one booking)'),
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

-- Vehicle types of the dataset. Seats and class are facts about the type
-- (Type -> Seating_Cap, Type -> Vehicle_Class). Base_Rate is the market price
-- per km: the median daily rate of the type in the dataset divided by
-- MIN_KM_PER_DAY_BILLED (80), so a day of up to 80 km costs one day's rate.
-- Operating cost (40 % of the rate) and service reserve (8 %) are ASSUMPTIONS.
INSERT INTO Vehicle_Type (Type, Vehicle_Class, Seating_Cap, Base_Rate, Operating_Cost_Per_KM, Service_Reserve_Per_KM) VALUES
 ('Two-Wheeler', 'TwoWheeler',  2,  8.75,  3.50, 0.70),
 ('Hatchback',   'FourWheeler', 5, 23.15,  9.26, 1.85),
 ('Sedan',       'FourWheeler', 5, 30.00, 12.00, 2.40),
 ('MUV',         'FourWheeler', 7, 40.55, 16.22, 3.24),
 ('SUV',         'FourWheeler', 7, 44.30, 17.72, 3.54)
AS new_row
ON DUPLICATE KEY UPDATE Vehicle_Class = new_row.Vehicle_Class, Seating_Cap = new_row.Seating_Cap,
  Base_Rate = new_row.Base_Rate, Operating_Cost_Per_KM = new_row.Operating_Cost_Per_KM,
  Service_Reserve_Per_KM = new_row.Service_Reserve_Per_KM;
