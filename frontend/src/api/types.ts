// Shapes of the JSON the API returns (snake_case, datetimes as ISO strings ending in "Z").

export type Role = "customer" | "admin" | "branch_staff";

export interface User {
  id: number;
  role: Role;
  name?: string;
  email?: string;
  username?: string;
  branch_id?: number | null;
  branch_name?: string | null;
  phone?: string;
  licence_no?: string;
  licence_expiry?: string;
}

export interface AuthResponse {
  token: string;
  user: User;
}

export interface Branch {
  id: number;
  name: string;
  city: string;
  address: string;
  lat: number;
  lng: number;
  contact_no: string;
}

export interface VehicleType {
  type: string;
  seats: number;
  base_rate_per_km: number;
  vehicle_class: "TwoWheeler" | "FourWheeler";
}

export type Breakdown = Record<string, number | boolean | null>;

export interface SearchResult {
  vehicle: {
    id: number;
    reg_no: string;
    type: string;
    seats: number;
    fuel: string | null;      // not recorded for the team dataset's vehicles
    age_years: number | null; // unknown when the year of manufacture is not recorded
    condition: string;
    km_to_service: number;
    vehicle_class: string;
  };
  expected_value_score: number;
  avg_car_score: number | null;
  rating_count: number;
  price: number;
  price_breakdown: Breakdown;
  explanation: string;
  quote_ref: string;
  valid_until: string;
  driver_included: boolean;
  driver_name: string | null;
}

export interface SearchResponse {
  results: SearchResult[];
  lost_reason: string | null;
  loyalty_rate?: number;
  previous_trips?: number;
}

export interface Recommendation extends SearchResult {
  match: number; // 0-100
  reasons: string[];
  warnings: string[];
  scores: { fit: number; taste: number; price: number; rating: number };
  over_budget?: boolean;
}

export interface RecommendResponse {
  results: Recommendation[];
  considered: number;
  within_budget: number | null; // cars at or under the budget; null when no budget was given
  lost_reason: string | null;
  profile: { trips: number; favourite_type: string | null; types: Record<string, number> };
  taste_source: "model" | "popularity";
  weights: { fit: number; taste: number; price: number; rating: number };
  model: {
    available: boolean;
    version?: string;
    trained_at?: string;
    metrics?: { k: number; customers_tested: number; hit_rate: number; popularity_hit_rate: number;
      random_hit_rate: number; customers: number; vehicles: number; trips: number };
  };
}

export interface Quote {
  quote_ref: string | null;
  vehicle_id: number;
  vehicle: { Type: string; Seating_Cap: number; Fuel_Type: string | null; Vehicle_Condition: string; Age_Years: number | null };
  price: number;
  price_breakdown: Breakdown;
  explanation: string | null;
  expected_value_score: number;
  valid_until: string;
  expired: boolean;
  request: {
    pickup_branch_id: number;
    drop_branch_id: number;
    pickup_branch_name: string;
    drop_branch_name: string;
    start: string;
    end: string;
    est_km: number;
    driver: boolean;
  };
  driver_name: string | null;
  converted: boolean;
}

export interface Booking {
  booking_id: number;
  customer_id: number;
  customer_name: string;
  vehicle_id: number;
  reg_no: string;
  type: string;
  seating_cap: number;
  fuel_type: string;
  mileage_km: number;
  pickup_branch_id: number;
  pickup_branch_name: string;
  drop_branch_id: number;
  drop_branch_name: string;
  start_date: string;
  end_date: string;
  est_km: number;
  driver_requested: number | boolean;
  est_price: number;
  status: "Reserved" | "Active" | "Completed" | "Cancelled";
  payment_status: string;
  created_at: string;
  trip_id: number;
  trip_status: string;
  driver_id: number | null;
  driver_name: string | null;
  start_time: string | null;
  end_time: string | null;
  start_odometer: number | null;
  end_odometer: number | null;
  distance_km: number | null;
  final_price: number | null;
  rating_id: number | null;
  rated: boolean;
  can_rate: boolean;
  can_cancel: boolean;
  can_request_return: boolean;
  return_requested_at: string | null;
  cancel_fee_if_now?: number;
  cancellation_fee?: number;
  price_breakdown?: Breakdown;
  explanation?: string;
}

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

export interface MyStats {
  previous_trips: number;
  total_spent: number;
  loyalty_discount: number;
  next_tier: { trips_needed: number; discount: number; trips_to_go: number } | null;
  tiers: { trips: number; discount: number }[];
}
