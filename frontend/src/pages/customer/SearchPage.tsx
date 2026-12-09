// "/" - the home page: editorial hero, a map of the branches and the search form.
// On submit the request goes into the URL, so results can be reloaded or shared.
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

/** The branches drawn at their real coordinates, with the selected pickup highlighted. */
function BranchMap({ branches, pickup }: { branches: Branch[]; pickup: number }) {
  const W = 460, H = 380, pad = 28, padRight = 110; // room on the right for city names
  const lats = branches.map((b) => b.lat), lngs = branches.map((b) => b.lng);
  const [minLat, maxLat, minLng, maxLng] = [Math.min(...lats), Math.max(...lats), Math.min(...lngs), Math.max(...lngs)];
  const x = (lng: number) => pad + ((lng - minLng) / (maxLng - minLng || 1)) * (W - pad - padRight);
  const y = (lat: number) => pad + ((maxLat - lat) / (maxLat - minLat || 1)) * (H - 2 * pad);
  const sel = branches.find((b) => b.id === pickup);
  return (
    <figure className="relative overflow-hidden rounded-2xl border border-slate-200 bg-paper">
      <svg viewBox={`0 0 ${W} ${H}`} className="h-auto w-full" role="img" aria-label={`Map of our ${branches.length} branches`}>
        <defs>
          <pattern id="grid" width="28" height="28" patternUnits="userSpaceOnUse">
            <path d="M28 0H0V28" fill="none" stroke="#EDE6D8" strokeWidth="1" />
          </pattern>
        </defs>
        <rect width={W} height={H} fill="url(#grid)" />
        {sel && branches.filter((b) => b.id !== sel.id).map((b) => (
          <line key={b.id} x1={x(sel.lng)} y1={y(sel.lat)} x2={x(b.lng)} y2={y(b.lat)} stroke="#B9A77D" strokeWidth="0.8" strokeDasharray="3 4" />
        ))}
        {branches.map((b) => {
          const on = b.id === pickup;
          return (
            <g key={b.id}>
              {on && <circle cx={x(b.lng)} cy={y(b.lat)} r="13" fill="#C47755" opacity="0.18" />}
              <circle cx={x(b.lng)} cy={y(b.lat)} r={on ? 6 : 4} fill={on ? "#C47755" : "#173F35"} />
              <text x={x(b.lng) + 8} y={y(b.lat) + 4} fontSize="11" fill={on ? "#252B2A" : "#717975"}
                fontFamily="Commissioner, sans-serif" fontWeight={on ? 600 : 400}>{b.city}</text>
            </g>
          );
        })}
      </svg>
      <figcaption className="flex items-center justify-between border-t border-slate-200 px-5 py-3 text-xs text-slate-500">
        <span>{sel ? `Pickup: ${sel.name}` : "Choose a pickup branch below"}</span>
        <span className="font-mono">{branches.length} branches</span>
      </figcaption>
    </figure>
  );
}

const FEATURES = [
  { t: "Fair, explained prices", d: "Prices follow expected demand at each branch, never below cost. Every quote has a “Why this price?” breakdown." },
  { t: "Rewards for coming back", d: "Your third completed trip unlocks a returning-customer discount, applied automatically." },
  { t: "Cars where you need them", d: "An optimiser moves spare vehicles between nearby cities before a busy day, so fewer searches come back empty." },
];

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

  const invalid = (k: keyof SearchForm) => (errors[k] ? { "aria-invalid": true, "aria-describedby": `${k}-error` } : {});
  const chip = (on: boolean) =>
    `cursor-pointer rounded-full border px-4 py-1.5 text-xs font-semibold transition-colors ${on ? "border-indigo-600 bg-indigo-600 text-paper" : "border-slate-300 bg-paper text-slate-800 hover:border-indigo-600"}`;
  const err = (k: keyof SearchForm) =>
    errors[k] && <p className="field-error" id={`${k}-error`} role="alert">{errors[k]?.message as string}</p>;

  return (
    <div className="space-y-14">
      <section className="grid items-center gap-10 lg:grid-cols-12">
        <div className="space-y-6 lg:col-span-6">
          <p className="eyebrow">Intelligent mobility · India</p>
          <h1 className="text-[44px] leading-[48px] text-slate-900 sm:text-[64px] sm:leading-[68px]">The road is yours.</h1>
          <p className="max-w-prose text-[17px] leading-[26px] text-slate-700">
            Well-kept cars and two-wheelers across {branches.data!.length} city branches, matched to your route, seats and
            budget, with transparent pricing and optional drivers.
          </p>
          <div className="flex items-center gap-4">
            <svg width="160" height="18" viewBox="0 0 160 18" fill="none" aria-hidden>
              <circle cx="5" cy="9" r="3.5" fill="#173F35" />
              <path d="M9 9C44 9 54 3 86 9C118 15 128 9 154 9" stroke="#173F35" strokeWidth="1.5" strokeDasharray="4 3" />
              <circle cx="155" cy="9" r="3.5" fill="#C47755" />
            </svg>
            <span className="font-mono text-xs text-slate-600">
              {new Set(branches.data!.map((b) => b.city)).size} cities · {types.data!.length} vehicle types
            </span>
          </div>
        </div>
        <div className="lg:col-span-6">
          <BranchMap branches={branches.data!} pickup={Number(pickup)} />
        </div>
      </section>

      <form onSubmit={handleSubmit(onSubmit)} className="rounded-xl border border-slate-200 bg-paper p-6 lg:p-8" noValidate aria-label="Vehicle search">
        <div className="mb-6 flex flex-wrap items-center justify-between gap-4 border-b border-slate-200 pb-5">
          <fieldset>
            <legend className="sr-only">Vehicle type</legend>
            <div className="flex flex-wrap gap-2">
              <label className={chip(!vehicleType)}>
                <input type="radio" className="sr-only" checked={!vehicleType} onChange={() => setValue("vehicle_type", undefined)} />
                All vehicles
              </label>
              {types.data!.map((t) => (
                <label key={t.type} className={chip(vehicleType === t.type)}>
                  <input type="radio" className="sr-only" value={t.type} {...register("vehicle_type")} />
                  <span aria-hidden>{ICONS[t.type]}</span> {t.type} <span className="opacity-70">· {t.seats} seats</span>
                </label>
              ))}
            </div>
          </fieldset>
          <span className="text-xs text-slate-500">Times are in Indian Standard Time</span>
        </div>

        <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-6">
          <div className="lg:col-span-2">
            <label className="label" htmlFor="pickup">Pickup branch</label>
            <select id="pickup" className="input" {...register("pickup_branch_id")} {...invalid("pickup_branch_id")}>
              <option value={0}>Choose…</option>
              {branches.data!.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
            </select>
            {err("pickup_branch_id")}
          </div>
          <div className="lg:col-span-2">
            <label className="label" htmlFor="drop">Drop branch</label>
            {/* A disabled field is left out of the form values, so while "Same as pickup" is on the shown
                box is display-only and a hidden input carries the pickup branch as the drop branch. */}
            {sameDrop ? (
              <>
                <select id="drop" className="input" disabled value={pickup}>
                  <option value={0}>Choose…</option>
                  {branches.data!.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
                </select>
                <input type="hidden" {...register("drop_branch_id")} />
              </>
            ) : (
              <select id="drop" className="input" {...register("drop_branch_id")} {...invalid("drop_branch_id")}>
                <option value={0}>Choose…</option>
                {branches.data!.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
              </select>
            )}
            <label className="mt-2 flex items-center gap-2 text-xs text-slate-700">
              <input type="checkbox" className="accent-indigo-600" checked={sameDrop} onChange={(e) => setSameDrop(e.target.checked)} /> Same as pickup
            </label>
            {!sameDrop && err("drop_branch_id")}
          </div>
          <div className="lg:col-span-2">
            <label className="label" htmlFor="seats">Minimum seats</label>
            <select id="seats" className="input" {...register("min_seats")}>
              {[1, 2, 4, 5, 7].map((n) => <option key={n} value={n}>{n}+</option>)}
            </select>
          </div>

          <div className="lg:col-span-2">
            <label className="label" htmlFor="start">Start (IST)</label>
            <input id="start" type="datetime-local" className="input" {...register("start")} {...invalid("start")} />
            {err("start")}
          </div>
          <div className="lg:col-span-2">
            <label className="label" htmlFor="end">End (IST)</label>
            <input id="end" type="datetime-local" className="input" {...register("end")} {...invalid("end")} />
            {err("end")}
          </div>
          <div className="lg:col-span-2">
            <label className="label" htmlFor="km">Estimated km</label>
            <div className="flex gap-2">
              <input id="km" type="number" min={1} className="input font-mono" {...register("est_km")} {...invalid("est_km")} />
              <button type="button" className="btn-secondary whitespace-nowrap"
                onClick={() => setValue("est_km", suggestKm(watch("start"), watch("end"), twoWheeler))}>
                Suggest
              </button>
            </div>
            {err("est_km")}
          </div>

          <div className="lg:col-span-3">
            <label className={`flex items-center gap-3 text-sm ${twoWheeler ? "text-slate-400" : "text-slate-800"}`}>
              <input type="checkbox" role="switch" disabled={twoWheeler} className="h-5 w-5 accent-indigo-600" {...register("driver_requested")} {...invalid("driver_requested")} />
              I need a driver <span className="text-slate-500">(four-wheelers only, ₹1,200/day)</span>
            </label>
            {err("driver_requested")}
          </div>
          <div className="lg:col-span-3">
            <label className="label" htmlFor="max">
              Maximum price: <span className="font-mono">{Number(maxPrice) >= PRICE_MAX ? "any" : rupees(Number(maxPrice))}</span>
            </label>
            <input id="max" type="range" min={500} max={PRICE_MAX} step={500} className="w-full accent-indigo-600" {...register("max_price")} />
          </div>
        </div>

        <div className="mt-7 flex flex-wrap items-center justify-between gap-4 border-t border-slate-200 pt-6">
          <p className="text-xs text-slate-500">The price you see is a quote for your estimated km; the final price is set at drop-off from the actual distance.</p>
          <button type="submit" className="btn-primary px-8 py-3 text-base">Search vehicles</button>
        </div>
      </form>

      <section className="grid gap-6 border-t border-slate-200 pt-10 md:grid-cols-3">
        {FEATURES.map((f, i) => (
          <div key={f.t} className="space-y-2">
            <p className="font-mono text-xs text-terracotta">0{i + 1}</p>
            <h2 className="text-[22px] font-semibold text-slate-900">{f.t}</h2>
            <p className="text-sm leading-relaxed text-slate-600">{f.d}</p>
          </div>
        ))}
      </section>
    </div>
  );
}
