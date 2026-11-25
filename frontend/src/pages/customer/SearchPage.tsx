// "/" - the search form. On submit the request goes into the URL, so results can be reloaded or shared.
import { zodResolver } from "@hookform/resolvers/zod";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { useForm } from "react-hook-form";
import { useNavigate } from "react-router-dom";
import { api } from "../../api/client";
import type { Branch, VehicleType } from "../../api/types";
import { ErrorState, Spinner } from "../../components/ui";
import { localInputToUtc, rupees, toLocalInput } from "../../lib/format";
import { type SearchForm, searchSchemaFor, suggestKm } from "../../lib/validation";

const ICONS: Record<string, string> = { "Two-Wheeler": "🛵", Hatchback: "🚗", Sedan: "🚘", SUV: "🚙", MUV: "🚐" };
const PRICE_MAX = 50000;

function defaultTimes(): { start: string; end: string } {
  const start = new Date(Date.now() + 3 * 3600_000);
  start.setMinutes(start.getMinutes() < 30 ? 30 : 60, 0, 0);
  return { start: toLocalInput(start), end: toLocalInput(new Date(start.getTime() + 24 * 3600_000)) };
}

export default function SearchPage() {
  const navigate = useNavigate();
  const branches = useQuery({ queryKey: ["branches"], queryFn: () => api.get<Branch[]>("/api/branches") });
  const types = useQuery({ queryKey: ["vehicle-types"], queryFn: () => api.get<VehicleType[]>("/api/vehicle-types") });
  const [sameDrop, setSameDrop] = useState(true);
  const times = defaultTimes();
  const twoWheelerTypes = useMemo(
    () => new Set((types.data ?? []).filter((t) => t.vehicle_class === "TwoWheeler").map((t) => t.type)),
    [types.data],
  );
  const { register, handleSubmit, watch, setValue, formState: { errors } } = useForm<SearchForm>({
    resolver: zodResolver(searchSchemaFor(twoWheelerTypes)),
    defaultValues: { min_seats: 1, start: times.start, end: times.end, est_km: 100, driver_requested: false,
      max_price: PRICE_MAX, pickup_branch_id: 0, drop_branch_id: 0 },
  });
  const vehicleType = watch("vehicle_type");
  const pickup = watch("pickup_branch_id");
  const maxPrice = watch("max_price");
  const twoWheeler = Boolean(vehicleType && twoWheelerTypes.has(vehicleType));

  useEffect(() => {
    if (sameDrop) setValue("drop_branch_id", Number(pickup));
  }, [sameDrop, pickup, setValue]);
  useEffect(() => {
    if (twoWheeler) setValue("driver_requested", false);
  }, [twoWheeler, setValue]);

  const onSubmit = (v: SearchForm) => {
    const p = new URLSearchParams({
      pickup: String(v.pickup_branch_id), drop: String(sameDrop ? v.pickup_branch_id : v.drop_branch_id),
      start: localInputToUtc(v.start), end: localInputToUtc(v.end), km: String(v.est_km), seats: String(v.min_seats),
      driver: v.driver_requested ? "1" : "0", sort: "best_value",
    });
    if (v.vehicle_type) p.set("type", v.vehicle_type);
    if (v.max_price < PRICE_MAX) p.set("max", String(v.max_price));
    navigate(`/results?${p.toString()}`);
  };

  if (branches.isLoading || types.isLoading) return <Spinner label="Loading branches" />;
  if (branches.error || types.error) return <ErrorState error={branches.error ?? types.error} onRetry={() => { branches.refetch(); types.refetch(); }} />;

  return (
    <div className="mx-auto max-w-3xl">
      <h1 className="text-3xl font-semibold text-slate-900">Rent a vehicle across India</h1>
      <p className="mt-2 text-slate-600">20 branches in 20 cities, from two-wheelers to SUVs. Prices adjust to demand, and returning customers save more.</p>

      <form onSubmit={handleSubmit(onSubmit)} className="card mt-6 space-y-5" noValidate>
        <fieldset>
          <legend className="label">Vehicle type</legend>
          <div className="flex flex-wrap gap-2">
            <label className={`cursor-pointer rounded-full border px-3 py-1.5 text-sm ${!vehicleType ? "border-indigo-600 bg-indigo-50 text-indigo-700" : "border-slate-300"}`}>
              <input type="radio" className="sr-only" checked={!vehicleType} onChange={() => setValue("vehicle_type", undefined)} />
              Any
            </label>
            {types.data!.map((t) => (
              <label key={t.type} className={`cursor-pointer rounded-full border px-3 py-1.5 text-sm ${vehicleType === t.type ? "border-indigo-600 bg-indigo-50 text-indigo-700" : "border-slate-300"}`}>
                <input type="radio" className="sr-only" value={t.type} {...register("vehicle_type")} />
                <span aria-hidden>{ICONS[t.type]}</span> {t.type} <span className="text-slate-400">· {t.seats} seats</span>
              </label>
            ))}
          </div>
        </fieldset>

        <div className="grid gap-4 sm:grid-cols-3">
          <div>
            <label className="label" htmlFor="pickup">Pickup branch</label>
            <select id="pickup" className="input" {...register("pickup_branch_id")}>
              <option value={0}>Choose…</option>
              {branches.data!.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
            </select>
            {errors.pickup_branch_id && <p className="field-error">{errors.pickup_branch_id.message}</p>}
          </div>
          <div>
            <label className="label" htmlFor="drop">Drop branch</label>
            <select id="drop" className="input" disabled={sameDrop} {...register("drop_branch_id")}>
              <option value={0}>Choose…</option>
              {branches.data!.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
            </select>
            <label className="mt-1 flex items-center gap-2 text-sm text-slate-600">
              <input type="checkbox" checked={sameDrop} onChange={(e) => setSameDrop(e.target.checked)} /> Same as pickup
            </label>
            {errors.drop_branch_id && <p className="field-error">{errors.drop_branch_id.message}</p>}
          </div>
          <div>
            <label className="label" htmlFor="seats">Minimum seats</label>
            <select id="seats" className="input" {...register("min_seats")}>
              {[1, 2, 4, 5, 7].map((n) => <option key={n} value={n}>{n}+</option>)}
            </select>
          </div>
        </div>

        <div className="grid gap-4 sm:grid-cols-3">
          <div>
            <label className="label" htmlFor="start">Start (IST)</label>
            <input id="start" type="datetime-local" className="input" {...register("start")} />
            {errors.start && <p className="field-error">{errors.start.message}</p>}
          </div>
          <div>
            <label className="label" htmlFor="end">End (IST)</label>
            <input id="end" type="datetime-local" className="input" {...register("end")} />
            {errors.end && <p className="field-error">{errors.end.message}</p>}
          </div>
          <div>
            <label className="label" htmlFor="km">Estimated km</label>
            <div className="flex gap-2">
              <input id="km" type="number" min={1} className="input" {...register("est_km")} />
              <button type="button" className="btn-secondary whitespace-nowrap"
                onClick={() => setValue("est_km", suggestKm(watch("start"), watch("end"), twoWheeler))}>
                Suggest
              </button>
            </div>
            {errors.est_km && <p className="field-error">{errors.est_km.message}</p>}
          </div>
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <label className={`flex items-center gap-3 text-sm ${twoWheeler ? "text-slate-400" : "text-slate-700"}`}>
            <input type="checkbox" role="switch" disabled={twoWheeler} className="h-5 w-5" {...register("driver_requested")} />
            I need a driver <span className="text-slate-400">(four-wheelers only, ₹1,200/day)</span>
          </label>
          {errors.driver_requested && <p className="field-error">{errors.driver_requested.message}</p>}
          <div>
            <label className="label" htmlFor="max">
              Maximum price: {Number(maxPrice) >= PRICE_MAX ? "any" : rupees(Number(maxPrice))}
            </label>
            <input id="max" type="range" min={500} max={PRICE_MAX} step={500} className="w-full accent-indigo-600" {...register("max_price")} />
          </div>
        </div>

        <button type="submit" className="btn-primary w-full py-3 text-base">Search vehicles</button>
      </form>
    </div>
  );
}
