// Shared data hooks and types for the admin pages.
import { useQuery } from "@tanstack/react-query";
import { api } from "../../api/client";
import type { Branch } from "../../api/types";

export function useBranches() {
  return useQuery({ queryKey: ["branches"], queryFn: () => api.get<Branch[]>("/api/branches"), staleTime: 300_000 });
}

// ROVE palette: night violet, sea teal, marigold, coral-red, soft violet; grid = hairline
export const CHART = { indigo: "#432882", emerald: "#14A08A", amber: "#FFB31F", rose: "#E5383B", slate: "#B39DE3", grid: "#E4E0EC" };

export interface Vehicle {
  vehicle_id: number;
  reg_no: string;
  type: string;
  seating_cap: number;
  fuel_type: string | null;
  year_mfg: number | null;
  age_years: number | null;
  mileage_km: number;
  next_service_km: number;
  kms_to_service: number;
  days_to_service: number;
  per_km_price_basic: number;
  vehicle_condition: string;
  rating_price_multiplier: number;
  status: string;
  branch_id: number;
  branch_name: string;
  open_flags: string[];
  avg_car_score: number | null;
  avg_value_score: number | null;
}

export interface Driver {
  driver_id: number;
  name: string;
  phone: string;
  branch_id: number;
  branch_name: string;
  availability: string;
  status: string;
  priority_weight: number;
  monthly_salary: number;
  trips_this_month: number;
  hours_booked: number;
  avg_driver_score: number | null;
  rating_count: number;
  predicted_driver_score: number | null;
  open_flags: string[];
}

export interface Flag {
  flag_id: number;
  entity_type: "Vehicle" | "Driver";
  entity_id: number;
  entity_name: string;
  flag_type: string;
  reason: string;
  avg_score: number | null;
  sample_size: number | null;
  status: string;
  created_at: string;
  rating_price_multiplier: number | null;
  priority_weight: number | null;
}

export interface Plan {
  plan_id: number;
  resource_type: "Vehicle" | "Driver";
  vehicle_id: number | null;
  driver_id: number | null;
  reg_no: string | null;
  vehicle_type: string | null;
  driver_name: string | null;
  from_branch_name: string;
  to_branch_name: string;
  planned_date: string;
  distance_km: number;
  cost: number;
  reason: string;
  status: string;
}

export interface RelocationSummary {
  unmet_before: number;
  unmet_after: number;
  total_cost: number;
  estimated_value: number;
  plans: number;
  unmet_penalty?: number;  // missing in summaries saved before it was added
  methods: string[];
  chart: { class: string; date: string; branch_id: number; branch_name: string; supply_before: number;
    supply_after: number; demand: number; capacity: number }[];
}

export function shortBranch(name: string): string {
  return name.replace(" Central Branch", "");
}
