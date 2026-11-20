"""Fixed reference data for the synthetic world: branches, fleet mix, demand shape.

Coordinates are APPROXIMATE and street addresses / phone numbers are made up.
All demand numbers are our own assumptions, chosen to look plausible.
"""
from __future__ import annotations

# name, lat, lng, two-wheeler cap, four-wheeler cap, driver cap, made-up address
BRANCHES: list[tuple[str, float, float, int, int, int, str]] = [
    ("Indiranagar", 12.9784, 77.6408, 30, 40, 12, "No. 14, 5th Cross, HAL 2nd Stage, Indiranagar, Bengaluru 560038"),
    ("Koramangala", 12.9352, 77.6245, 30, 40, 12, "No. 221, 6th Block, Koramangala, Bengaluru 560095"),
    ("Whitefield", 12.9698, 77.7500, 28, 36, 10, "No. 9, Main Road, Whitefield, Bengaluru 560066"),
    ("Electronic City", 12.8452, 77.6602, 30, 38, 10, "No. 31, Phase 1, Electronic City, Bengaluru 560100"),
    ("Jayanagar", 12.9250, 77.5938, 25, 32, 9, "No. 47, 4th Block, Jayanagar, Bengaluru 560011"),
    ("Hebbal", 13.0358, 77.5970, 25, 34, 9, "No. 12, Outer Ring Road, Hebbal, Bengaluru 560024"),
    ("Majestic (City Railway Station)", 12.9767, 77.5713, 35, 45, 14,
     "No. 3, Station Road, Gandhi Nagar, Bengaluru 560009"),
    ("Kempegowda Airport", 13.1989, 77.7068, 20, 50, 15, "Arrival Plaza Counter 4, KIA, Devanahalli, Bengaluru 560300"),
]
BRANCH_INDEX = {b[0]: i for i, b in enumerate(BRANCHES)}  # 0-based position; Branch_ID = index + 1

FLEET = {"Scooter": 25, "Bike": 20, "Hatchback": 35, "Sedan": 25, "SUV": 25, "Jeep": 10}
TWO_WHEELERS = ("Scooter", "Bike")
SEATS = {"Scooter": 2, "Bike": 2, "Hatchback": 5, "Sedan": 5, "SUV": 7, "Jeep": 5}
FUEL = {
    "Scooter": [("Petrol", 0.7), ("Electric", 0.3)],
    "Bike": [("Petrol", 1.0)],
    "Hatchback": [("Petrol", 0.6), ("CNG", 0.25), ("Electric", 0.15)],
    "Sedan": [("Petrol", 0.5), ("Diesel", 0.35), ("CNG", 0.15)],
    "SUV": [("Diesel", 0.75), ("Petrol", 0.25)],
    "Jeep": [("Diesel", 0.8), ("Petrol", 0.2)],
}
DRIVERS_PER_BRANCH = [5, 5, 4, 4, 4, 4, 5, 5]  # sums to 36

# Base daily requests per branch (two-wheeler, four-wheeler) before the factors below.
BASE_DEMAND = {
    "Indiranagar": (2.6, 3.0), "Koramangala": (2.6, 3.0), "Whitefield": (1.5, 2.6),
    "Electronic City": (1.5, 2.4), "Jayanagar": (1.6, 2.2), "Hebbal": (1.3, 2.4),
    "Majestic (City Railway Station)": (3.0, 3.6), "Kempegowda Airport": (0.8, 5.0),
}
COMMUTER_BRANCHES = {"Whitefield", "Electronic City"}  # busier on weekdays

# Four-wheeler type mix per branch (Hatchback, Sedan, SUV, Jeep).
FOUR_MIX_DEFAULT = (0.38, 0.27, 0.25, 0.10)
FOUR_MIX = {
    "Kempegowda Airport": (0.15, 0.40, 0.38, 0.07),
    "Whitefield": (0.45, 0.30, 0.18, 0.07),
    "Electronic City": (0.45, 0.30, 0.18, 0.07),
}
TWO_MIX = (0.55, 0.45)  # Scooter, Bike

# Where one-way trips end: deliberately unbalanced (Airport and Majestic attract cars,
# Electronic City loses them). Weight per destination branch.
DROP_ATTRACTION = {
    "Kempegowda Airport": 3.0, "Majestic (City Railway Station)": 2.5, "Koramangala": 1.2, "Indiranagar": 1.2,
    "Whitefield": 1.0, "Hebbal": 1.0, "Jayanagar": 0.8, "Electronic City": 0.4,
}
ONE_WAY_SHARE = {"Electronic City": 0.35, "Kempegowda Airport": 0.30}  # default 0.22
ONE_WAY_SHARE_DEFAULT = 0.22

MAINT_COST = {  # (min, max) rupees for a periodic service
    "Scooter": (1200, 2500), "Bike": (1500, 3000), "Hatchback": (3000, 5000),
    "Sedan": (3500, 6000), "SUV": (5000, 9000), "Jeep": (5000, 9000),
}

# ~30 sentence templates per sentiment; {vtype} and {branch} are filled in.
COMMENTS = {
    "good": [
        "Very clean {vtype}, pickup at {branch} took five minutes.", "Smooth ride, would rent this {vtype} again.",
        "Excellent condition and fair price.", "Staff at {branch} were friendly and quick.",
        "The {vtype} drove like new. Great experience!", "Good value for money, no hidden charges.",
        "Perfect for our weekend trip, thank you.", "Booking was easy and the car was ready on time.",
        "Comfortable seats and good mileage.", "Loved it, the {vtype} was spotless.",
        "Driver was polite and knew the routes well.", "Hassle-free return at {branch}.",
        "Great service, highly recommended.", "AC worked perfectly even in traffic.",
        "Fantastic, everything as promised.", "Fuel efficient {vtype}, saved a lot.",
        "Will definitely book again from {branch}.", "Pleasant trip, vehicle in top shape.",
        "Quick handover and helpful staff.", "Really good experience overall.",
        "The {vtype} was well maintained.", "Affordable and reliable.", "Super smooth booking and drop.",
        "Clean interiors, nice music system.", "Happy with the price and the car.",
        "Very professional service at {branch}.", "No issues at all, great ride.",
        "Best rental I have used in Bengaluru.", "Car was comfortable for the whole family.",
        "Prompt support and a great {vtype}.",
    ],
    "neutral": [
        "The {vtype} was okay, nothing special.", "Average experience at {branch}.",
        "Decent car but pickup took a while.", "Fine for a short trip.", "It did the job.",
        "Price was a bit high but the {vtype} was fine.", "Some scratches but drove okay.",
        "Okay service, could be faster.", "Average mileage for a {vtype}.", "Nothing to complain about, nothing great.",
        "Handover at {branch} was slow but fine.", "Car was acceptable.", "Interior could be cleaner.",
        "Reasonable, though the AC was weak.", "Standard rental experience.", "Fair enough for the price.",
        "Mixed feelings, the drop was easy though.", "It was alright.", "Vehicle was usable, a little old.",
        "Not bad, not great.", "The {vtype} had a small rattle.", "Acceptable value.",
        "Booking fine, car average.", "Staff were okay at {branch}.", "Could improve cleanliness.",
        "Trip was fine overall.", "Normal experience.", "The ride was average.",
        "Bit expensive for an older {vtype}.", "Average, might try another branch next time.",
    ],
    "bad": [
        "The {vtype} was dirty and smelled bad.", "Brakes felt weak, not safe.",
        "Too expensive for what we got.", "Pickup at {branch} took over an hour.",
        "AC did not work at all.", "Car broke down on the way, terrible.", "Very poor condition, worn tyres.",
        "Overpriced and badly maintained.", "Driver was rude and late.", "Would not recommend this {vtype}.",
        "Engine warning light came on during the trip.", "Not worth the money.",
        "Staff at {branch} were unhelpful.", "Seats were torn and dirty.", "The {vtype} kept stalling.",
        "Terrible experience, asked for a refund.", "Hidden charges, very disappointed.",
        "Driver drove rashly, felt unsafe.", "Fuel gauge was broken.", "Poor value for money.",
        "Suspension was bad, uncomfortable ride.", "Car was not ready on time.", "Worst rental experience.",
        "Smelled of smoke inside.", "Windows did not close properly.", "Very noisy {vtype}.",
        "Price too high for such an old vehicle.", "Driver did not know the way.",
        "Battery died twice.", "Disappointed with {branch} service.",
    ],
}
