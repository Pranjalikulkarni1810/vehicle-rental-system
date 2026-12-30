// "/" - the home page: a night-road hero and the search as a four-step journey
// (route -> when -> vehicle -> extras), with a live trip summary beside it.
// On submit the request goes into the URL, so results can be reloaded or shared.
import { zodResolver } from "@hookform/resolvers/zod";
import { useQuery } from "@tanstack/react-query";
import { type FormEvent, type ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { useForm } from "react-hook-form";
import { useNavigate } from "react-router-dom";
import { api } from "../../api/client";
import type { Branch, VehicleType } from "../../api/types";
import { VehicleIcon } from "../../components/VehicleIcon";
import { ErrorState, Spinner } from "../../components/ui";
import { INDIA, INDIA_ISLANDS, placeLabels } from "../../lib/indiaMap";
import { localInputToUtc, rupees, toLocalInput } from "../../lib/format";
import { type SearchForm, searchSchemaFor, suggestKm } from "../../lib/validation";

const PRICE_MAX = 50000;
const STEPS = [
  { key: "route", title: "Route", hint: "Where do you pick up and drop?" },
  { key: "when", title: "When", hint: "Pick your dates" },
  { key: "vehicle", title: "Vehicle", hint: "What will you drive?" },
  { key: "extras", title: "Extras", hint: "Distance, driver and budget" },
] as const;
const STEP_FIELDS: (keyof SearchForm)[][] = [
  ["pickup_branch_id", "drop_branch_id"], ["start", "end"], ["vehicle_type", "min_seats"],
  ["est_km", "driver_requested", "max_price"],
];

function defaultTimes(): { start: string; end: string } {
  const start = new Date(Date.now() + 3 * 3600_000);
  start.setMinutes(start.getMinutes() < 30 ? 30 : 60, 0, 0);
  return { start: toLocalInput(start), end: toLocalInput(new Date(start.getTime() + 24 * 3600_000)) };
}

/** Quick date choices: each returns [start, end] in local time. */
function presets(): { label: string; range: [Date, Date] }[] {
  const at = (days: number, hour: number) => { const d = new Date(); d.setDate(d.getDate() + days); d.setHours(hour, 0, 0, 0); return d; };
  const soon = new Date(Date.now() + 2 * 3600_000); soon.setMinutes(0, 0, 0); soon.setHours(soon.getHours() + 1);
  const toSat = (6 - new Date().getDay() + 7) % 7 || 7;
  return [
    { label: "Few hours today", range: [soon, new Date(soon.getTime() + 4 * 3600_000)] },
    { label: "Tomorrow, 1 day", range: [at(1, 9), at(2, 9)] },
    { label: "This weekend", range: [at(toSat, 9), at(toSat + 2, 9)] },
    { label: "3-day trip", range: [at(1, 8), at(4, 8)] },
    { label: "A week away", range: [at(2, 9), at(9, 9)] },
  ];
}

function duration(startLocal: string, endLocal: string): string {
  const ms = new Date(endLocal).getTime() - new Date(startLocal).getTime();
  if (!(ms > 0)) return "-";
  const h = Math.round(ms / 3600_000), d = Math.floor(h / 24), r = h % 24;
  return [d ? `${d} day${d > 1 ? "s" : ""}` : "", r ? `${r} h` : ""].filter(Boolean).join(" ");
}

const pretty = (local: string) =>
  local ? new Date(local).toLocaleString("en-IN", { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "-";

/** Branches at their real coordinates on an outline of India. Click a city to choose it; the route animates. */
function BranchMap({ branches, pickup, drop, roundTrip, onPick }: {
  branches: Branch[]; pickup: number; drop: number; roundTrip: boolean; onPick: (id: number) => void;
}) {
  const [hover, setHover] = useState<number | null>(null);
  // equirectangular projection; longitudes shrunk by cos(22°) so the country keeps its real shape
  // frame: 67.6°E-97.5°E, 37.6°N (top of Ladakh) to 6.4°N (Indira Point, Great Nicobar)
  const LNG0 = 67.6, LAT1 = 37.6, SCALE = 16.6, KX = 0.93, W = 520, H = 540;
  const x = (lng: number) => 28 + (lng - LNG0) * KX * SCALE;
  const y = (lat: number) => 10 + (LAT1 - lat) * SCALE;
  const outline = (pts: [number, number][]) => pts.map(([lng, lat], i) => `${i ? "L" : "M"}${x(lng).toFixed(1)} ${y(lat).toFixed(1)}`).join(" ") + "Z";
  const labels = useMemo(
    () => placeLabels(branches.map((b) => ({ id: b.id, x: x(b.lng), y: y(b.lat), text: b.city })), W, H, 6.6),
    [branches],
  );
  const p = branches.find((b) => b.id === pickup), d = branches.find((b) => b.id === drop);
  const route = p && d && p.id !== d.id
    ? `M${x(p.lng)} ${y(p.lat)} Q ${(x(p.lng) + x(d.lng)) / 2 + 30} ${(y(p.lat) + y(d.lat)) / 2 - 40} ${x(d.lng)} ${y(d.lat)}`
    : null;
  return (
    <figure className="relative overflow-hidden rounded-2xl border border-slate-200 bg-gradient-to-b from-indigo-50 to-paper">
      <svg viewBox={`0 0 ${W} ${H}`} className="h-auto w-full" role="group" aria-label={`Map of India with our ${branches.length} branches`}>
        <defs>
          <pattern id="sea" width="14" height="14" patternUnits="userSpaceOnUse" patternTransform="rotate(30)">
            <path d="M0 7h14" stroke="#DCD3F2" strokeWidth="1" />
          </pattern>
          <linearGradient id="land" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="#FFFDF8" />
            <stop offset="1" stopColor="#F4EFFC" />
          </linearGradient>
        </defs>
        <rect width={W} height={H} fill="url(#sea)" opacity=".7" />
        <text x={x(85.5)} y={y(14)} fontSize="11" letterSpacing="4" fill="#A79CC4" fontFamily="Manrope, sans-serif" fontWeight={700}>BAY OF BENGAL</text>
        <text x={x(67.8)} y={y(9)} fontSize="11" letterSpacing="2.5" fill="#A79CC4" fontFamily="Manrope, sans-serif" fontWeight={700}>ARABIAN SEA</text>
        {INDIA_ISLANDS.map((isl, i) => (
          <path key={i} d={outline(isl)} fill="url(#land)" stroke="#8F7FC4" strokeWidth="0.8" strokeLinejoin="round" />
        ))}
        <path d={outline(INDIA)} fill="url(#land)" stroke="#8F7FC4" strokeWidth="1.2" strokeLinejoin="round"
          style={{ filter: "drop-shadow(0 4px 10px rgba(67,40,130,.12))" }} />
        {route && (
          <g>
            <path d={route} fill="none" stroke="#432882" strokeWidth="3" strokeDasharray="7 5" className="animate-dash" />
            <g>
              <animateMotion dur="2.6s" repeatCount="indefinite" path={route} rotate="auto" />
              <circle r="9" fill="#FFB31F" opacity=".35" />
              <rect x="-7" y="-4" width="14" height="8" rx="3" fill="#FFB31F" />
            </g>
          </g>
        )}
        {branches.map((b) => {
          const isP = b.id === pickup, isD = !roundTrip && b.id === drop && b.id !== pickup, on = isP || isD;
          const bx = x(b.lng), by = y(b.lat), l = labels.get(b.id);
          return (
            <g key={b.id} role="button" tabIndex={0} aria-label={`${b.city}: ${b.name}`} className="cursor-pointer outline-none"
              onClick={() => onPick(b.id)} onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && (e.preventDefault(), onPick(b.id))}
              onMouseEnter={() => setHover(b.id)} onMouseLeave={() => setHover(null)} onFocus={() => setHover(b.id)} onBlur={() => setHover(null)}>
              <circle cx={bx} cy={by} r="12" fill="transparent" />
              {l?.leader && (
                <line x1={bx} y1={by} x2={l.anchor === "start" ? l.box.x + 2 : l.anchor === "end" ? l.box.x + l.box.w - 2 : l.x}
                  y2={l.box.y + l.box.h / 2} stroke="#B9AEDA" strokeWidth="1" />
              )}
              {on && <circle cx={bx} cy={by} r="8" fill={isP ? "#432882" : "#FF5A3C"} opacity=".4"
                className="animate-ping2" style={{ transformBox: "fill-box", transformOrigin: "center" }} />}
              <circle cx={bx} cy={by} r={on ? 6.5 : hover === b.id ? 5.5 : 4}
                fill={isP ? "#432882" : isD ? "#FF5A3C" : hover === b.id ? "#6A47B8" : "#7E7594"}
                stroke="#fff" strokeWidth={on ? 2.5 : 1.5} className="transition-all duration-200" />
              {l && (
                <text x={l.x} y={l.y} textAnchor={l.anchor} fontSize="11.5" fill={on || hover === b.id ? "#1E1A26" : "#5E5770"}
                  fontFamily="Manrope, sans-serif" fontWeight={on ? 800 : hover === b.id ? 700 : 600}
                  paintOrder="stroke" stroke="#FFFDF8" strokeWidth="3" strokeLinejoin="round">{b.city}</text>
              )}
            </g>
          );
        })}
      </svg>
      <figcaption className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 bg-paper px-5 py-3 text-xs text-slate-600">
        <span className="flex items-center gap-3">
          <span className="inline-flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full bg-indigo-600" />Pickup</span>
          {!roundTrip && <span className="inline-flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full bg-coral" />Drop</span>}
        </span>
        <span className="font-mono">{hover ? branches.find((b) => b.id === hover)?.name : "Tap a city on the map"}</span>
      </figcaption>
    </figure>
  );
}

/** The progress road: one milestone per step and a car that drives to the current one. */
function ProgressRoad({ step, done, onJump }: { step: number; done: boolean[]; onJump: (i: number) => void }) {
  const pct = (step / (STEPS.length - 1)) * 100;
  return (
    <div className="px-2">
      <div className="relative mx-6 mb-2 h-9">
        <div className="road absolute inset-x-0 top-1/2 h-2 -translate-y-1/2 rounded-full" />
        <div className="absolute top-1/2 h-2 -translate-y-1/2 rounded-full bg-gradient-to-r from-marigold to-coral transition-all duration-700"
          style={{ width: `${pct}%` }} />
        <div className="absolute -top-3 w-16 -translate-x-1/2 text-indigo-600 transition-all duration-700 ease-out"
          style={{ left: `${pct}%` }}>
          <VehicleIcon type="Hatchback" moving />
        </div>
      </div>
      <ol className="flex justify-between">
        {STEPS.map((s, i) => (
          <li key={s.key} className="w-1/4 text-center">
            <button type="button" onClick={() => onJump(i)} disabled={i > step && !done.slice(0, i).every(Boolean)}
              className="group inline-flex flex-col items-center gap-1 disabled:cursor-not-allowed" aria-current={i === step ? "step" : undefined}>
              <span className={`flex h-7 w-7 items-center justify-center rounded-full text-xs font-extrabold transition-all duration-300 ${i === step ? "scale-110 bg-indigo-600 text-paper ring-4 ring-indigo-200" : i < step ? "bg-marigold text-slate-950" : "bg-slate-200 text-slate-500"}`}>
                {i < step ? "✓" : i + 1}
              </span>
              <span className={`text-xs font-bold ${i === step ? "text-indigo-600" : "text-slate-500 group-hover:text-slate-800"}`}>{s.title}</span>
            </button>
          </li>
        ))}
      </ol>
    </div>
  );
}

function SummaryRow({ label, children, onEdit }: { label: string; children: ReactNode; onEdit: () => void }) {
  return (
    <div className="flex items-start justify-between gap-3 border-t border-dashed border-indigo-400/40 py-3 first:border-t-0">
      <div>
        <p className="text-[10px] font-bold uppercase tracking-[.18em] text-indigo-300">{label}</p>
        <div className="mt-0.5 text-sm font-semibold text-paper">{children}</div>
      </div>
      <button type="button" onClick={onEdit} className="text-xs font-bold text-marigold hover:underline">Edit</button>
    </div>
  );
}

const FEATURES = [
  { t: "Fair, explained prices", d: "Prices follow expected demand at each branch, never below cost. Every quote has a “Why this price?” breakdown.", icon: "₹" },
  { t: "Rewards for coming back", d: "Your third completed trip unlocks a returning-customer discount, applied automatically.", icon: "★" },
  { t: "One-way, done right", d: "Drop the car in another city: we plan its trip home so the next customer still gets their car.", icon: "⇄" },
];

export default function SearchPage() {
  const navigate = useNavigate();
  const branches = useQuery({ queryKey: ["branches"], queryFn: () => api.get<Branch[]>("/api/branches") });
  const types = useQuery({ queryKey: ["vehicle-types"], queryFn: () => api.get<VehicleType[]>("/api/vehicle-types") });
  const [roundTrip, setRoundTrip] = useState(true);
  const [step, setStep] = useState(0);
  const [done, setDone] = useState([false, false, false, false]);
  const times = useMemo(defaultTimes, []);
  const twoWheelerTypes = useMemo(
    () => new Set((types.data ?? []).filter((t) => t.vehicle_class === "TwoWheeler").map((t) => t.type)),
    [types.data],
  );
  const { register, handleSubmit, watch, setValue, trigger, formState: { errors } } = useForm<SearchForm>({
    resolver: zodResolver(searchSchemaFor(twoWheelerTypes)),
    defaultValues: { min_seats: 1, start: times.start, end: times.end, est_km: 100, driver_requested: false,
      max_price: PRICE_MAX, pickup_branch_id: 0, drop_branch_id: 0 },
  });
  const v = watch();
  const pickup = Number(v.pickup_branch_id), drop = Number(v.drop_branch_id);
  const twoWheeler = Boolean(v.vehicle_type && twoWheelerTypes.has(v.vehicle_type));

  useEffect(() => {
    if (roundTrip) setValue("drop_branch_id", pickup);
  }, [roundTrip, pickup, setValue]);
  useEffect(() => {
    if (twoWheeler) setValue("driver_requested", false);
  }, [twoWheeler, setValue]);
  // a new step starts at the top of the form, not wherever the page was scrolled
  const formRef = useRef<HTMLFormElement>(null);
  const firstRender = useRef(true);
  useEffect(() => {
    if (firstRender.current) { firstRender.current = false; return; }
    const top = formRef.current?.getBoundingClientRect().top ?? 0;
    if (top < 70) window.scrollBy({ top: top - 90, behavior: "smooth" });
  }, [step]);

  if (branches.isLoading || types.isLoading) return <Spinner label="Warming up the engines" />;
  if (branches.error || types.error) return <ErrorState error={branches.error ?? types.error} onRetry={() => { branches.refetch(); types.refetch(); }} />;
  const branchList = branches.data!, typeList = types.data!;
  const branchName = (id: number) => branchList.find((b) => b.id === id)?.city;

  // a map click fills pickup first, then (for a one-way trip) the drop
  const pickOnMap = (id: number) => {
    if (roundTrip || !pickup || (pickup && drop && drop !== pickup)) {
      setValue("pickup_branch_id", id, { shouldValidate: true });
      if (!roundTrip) setValue("drop_branch_id", 0);
    } else {
      setValue("drop_branch_id", id, { shouldValidate: true });
    }
  };

  const go = async (to: number) => {
    if (to > step) {
      const ok = await trigger(STEP_FIELDS[step]);
      if (!ok) return;
      setDone((d) => d.map((x, i) => (i === step ? true : x)));
    }
    setStep(Math.max(0, Math.min(STEPS.length - 1, to)));
  };

  const onSubmit = (f: SearchForm) => {
    const p = new URLSearchParams({
      pickup: String(f.pickup_branch_id), drop: String(roundTrip ? f.pickup_branch_id : f.drop_branch_id),
      start: localInputToUtc(f.start), end: localInputToUtc(f.end), km: String(f.est_km), seats: String(f.min_seats),
      driver: f.driver_requested ? "1" : "0", sort: "best_value",
    });
    if (f.vehicle_type) p.set("type", f.vehicle_type);
    if (f.max_price < PRICE_MAX) p.set("max", String(f.max_price));
    navigate(`/results?${p.toString()}`);
  };
  // Enter on a step moves to the next one; only the last step searches.
  const onFormSubmit = (e: FormEvent) => {
    if (step < STEPS.length - 1) { e.preventDefault(); void go(step + 1); return; }
    void handleSubmit(onSubmit, (errs) => {
      const bad = STEP_FIELDS.findIndex((fs) => fs.some((k) => k in errs));
      if (bad >= 0) setStep(bad);
    })(e);
  };

  const invalid = (k: keyof SearchForm) => (errors[k] ? { "aria-invalid": true, "aria-describedby": `${k}-error` } : {});
  const err = (k: keyof SearchForm) =>
    errors[k] && <p className="field-error" id={`${k}-error`} role="alert">{errors[k]?.message as string}</p>;
  const chip = (on: boolean) =>
    `cursor-pointer rounded-full border-2 px-4 py-2 text-xs font-bold transition-all duration-200 ${on ? "border-indigo-600 bg-indigo-600 text-paper shadow-md" : "border-slate-200 bg-paper text-slate-700 hover:-translate-y-0.5 hover:border-indigo-300"}`;

  return (
    <div className="space-y-12">
      {/* ---------- hero: a night road with traffic ---------- */}
      <section className="relative -mt-4 overflow-hidden rounded-3xl bg-gradient-to-br from-indigo-950 via-indigo-900 to-indigo-700 px-6 pb-24 pt-12 text-paper sm:px-12">
        {[[8, 14], [22, 32], [48, 10], [64, 26], [78, 12], [90, 34], [35, 22]].map(([x, y], i) => (
          <span key={i} aria-hidden className="absolute h-1 w-1 animate-twinkle rounded-full bg-paper"
            style={{ left: `${x}%`, top: `${y}%`, animationDelay: `${i * 0.4}s` }} />
        ))}
        <div aria-hidden className="absolute -right-16 -top-16 h-64 w-64 rounded-full bg-marigold/20 blur-3xl" />
        <div className="relative max-w-2xl animate-rise space-y-5">
          <p className="inline-flex items-center gap-2.5 text-xs font-bold uppercase tracking-[.2em] text-marigold">
            <span className="h-1 w-6 rounded-full bg-coral" />Intelligent mobility · India
          </p>
          <h1 className="text-[44px] font-extrabold leading-[1.02] sm:text-[72px]">
            Where to <span className="bg-gradient-to-r from-marigold to-coral bg-clip-text text-transparent">next?</span>
          </h1>
          <p className="max-w-prose text-[17px] leading-[27px] text-indigo-100">
            Cars and two-wheelers across {branchList.length} cities. Plan it in four quick steps, see an honest price,
            and drop it anywhere we are.
          </p>
          <div className="flex flex-wrap gap-2 text-xs font-bold">
            {[`${new Set(branchList.map((b) => b.city)).size} cities`, `${typeList.length} vehicle types`, "Optional driver", "One-way trips"].map((t) => (
              <span key={t} className="rounded-full border border-indigo-400/40 bg-indigo-950/40 px-3 py-1.5 text-indigo-100">{t}</span>
            ))}
          </div>
        </div>
        {/* the road with traffic */}
        <div aria-hidden className="absolute inset-x-0 bottom-0 h-20 bg-slate-950/60">
          <div className="road absolute inset-x-0 top-1/2 h-[3px] animate-lane" />
          <div className="absolute bottom-[46px] left-0 w-28 animate-drive text-marigold"><VehicleIcon type="SUV" moving /></div>
          <div className="absolute bottom-[46px] left-0 w-16 animate-drive text-coral [animation-delay:-4s] [animation-duration:7s]"><VehicleIcon type="Two-Wheeler" moving /></div>
          <div className="absolute bottom-2 left-0 w-24 animate-drive-slow text-indigo-300 [animation-delay:-6s]"><VehicleIcon type="Sedan" moving /></div>
          <div className="absolute bottom-2 left-0 w-28 animate-drive-slow text-paper [animation-delay:-13s]"><VehicleIcon type="MUV" moving /></div>
        </div>
      </section>

      {/* ---------- the four-step search ---------- */}
      <div className="relative -mt-24 grid gap-6 lg:grid-cols-12">
        <form ref={formRef} onSubmit={onFormSubmit} noValidate aria-label="Vehicle search"
          className="rounded-3xl border border-slate-200 bg-paper p-5 shadow-[0_30px_60px_-30px_rgba(28,16,58,.45)] sm:p-8 lg:col-span-8">
          <ProgressRoad step={step} done={done} onJump={(i) => void go(i)} />

          <div key={step} className="mt-8 min-h-[360px] animate-rise">
            <p className="eyebrow">Step {step + 1} of {STEPS.length}</p>
            <h2 className="mt-2 text-[28px] leading-tight text-slate-900">{STEPS[step].hint}</h2>
            <p className="mt-1 text-xs text-slate-500">Times are in Indian Standard Time</p>

            {step === 0 && (
              <div className="mt-6 grid gap-6 md:grid-cols-5">
                <div className="space-y-5 md:col-span-2">
                  <div className="inline-flex rounded-full bg-slate-100 p-1 text-xs font-bold" role="radiogroup" aria-label="Trip type">
                    {[["Round trip", true], ["One-way", false]].map(([label, val]) => (
                      <button key={String(label)} type="button" role="radio" aria-checked={roundTrip === val}
                        onClick={() => setRoundTrip(val as boolean)}
                        className={`rounded-full px-4 py-2 transition-all ${roundTrip === val ? "bg-indigo-600 text-paper shadow" : "text-slate-600 hover:text-slate-900"}`}>
                        {label as string}
                      </button>
                    ))}
                  </div>
                  <div>
                    <label className="label" htmlFor="pickup">Pickup branch</label>
                    <select id="pickup" className="input" {...register("pickup_branch_id")} {...invalid("pickup_branch_id")}>
                      <option value={0}>Choose…</option>
                      {branchList.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
                    </select>
                    {err("pickup_branch_id")}
                  </div>
                  <div>
                    <label className="label" htmlFor="drop">Drop branch</label>
                    {/* A disabled field is left out of the form values, so for a round trip the shown box is
                        display-only and a hidden input carries the pickup branch as the drop branch. */}
                    {roundTrip ? (
                      <>
                        <select id="drop" className="input" disabled value={pickup}>
                          <option value={0}>Same as pickup</option>
                          {branchList.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
                        </select>
                        <input type="hidden" {...register("drop_branch_id")} />
                      </>
                    ) : (
                      <select id="drop" className="input" {...register("drop_branch_id")} {...invalid("drop_branch_id")}>
                        <option value={0}>Choose…</option>
                        {branchList.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
                      </select>
                    )}
                    {!roundTrip && err("drop_branch_id")}
                  </div>
                  <p className="rounded-xl bg-indigo-50 p-3 text-xs leading-relaxed text-indigo-800">
                    {roundTrip ? "Tip: tap a city on the map to choose it." : "Tap the pickup city, then the drop city. Watch the route appear."}
                  </p>
                </div>
                <div className="md:col-span-3">
                  <BranchMap branches={branchList} pickup={pickup} drop={drop} roundTrip={roundTrip} onPick={pickOnMap} />
                </div>
              </div>
            )}

            {step === 1 && (
              <div className="mt-6 space-y-6">
                <div className="flex flex-wrap gap-2">
                  {presets().map((pr) => {
                    const [s, e] = pr.range.map(toLocalInput);
                    return (
                      <button key={pr.label} type="button" className={chip(v.start === s && v.end === e)}
                        onClick={() => { setValue("start", s, { shouldValidate: true }); setValue("end", e, { shouldValidate: true }); }}>
                        {pr.label}
                      </button>
                    );
                  })}
                </div>
                <div className="grid gap-5 sm:grid-cols-2">
                  <div>
                    <label className="label" htmlFor="start">Start (IST)</label>
                    <input id="start" type="datetime-local" className="input" {...register("start")} {...invalid("start")} />
                    {err("start")}
                  </div>
                  <div>
                    <label className="label" htmlFor="end">End (IST)</label>
                    <input id="end" type="datetime-local" className="input" {...register("end")} {...invalid("end")} />
                    {err("end")}
                  </div>
                </div>
                <div className="flex items-center gap-4 rounded-2xl bg-slate-950 p-5 text-paper">
                  <div className="w-20 text-marigold"><VehicleIcon type={v.vehicle_type ?? "Sedan"} moving /></div>
                  <div>
                    <p className="text-[10px] font-bold uppercase tracking-[.18em] text-indigo-300">Trip length</p>
                    <p className="font-headline text-3xl font-extrabold">{duration(v.start, v.end)}</p>
                    <p className="text-xs text-indigo-200">{pretty(v.start)} → {pretty(v.end)}</p>
                  </div>
                </div>
              </div>
            )}

            {step === 2 && (
              <div className="mt-6 space-y-6">
                <fieldset>
                  <legend className="sr-only">Vehicle type</legend>
                  <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
                    <label className={`tile group ${!v.vehicle_type ? "tile-on" : ""}`}>
                      <input type="radio" className="sr-only" checked={!v.vehicle_type} onChange={() => setValue("vehicle_type", undefined)} />
                      <div className="flex h-16 items-end justify-center -space-x-8">
                        <div className="w-16 text-indigo-300"><VehicleIcon type="Two-Wheeler" /></div>
                        <div className="w-20 text-indigo-600"><VehicleIcon type="SUV" /></div>
                      </div>
                      <p className="mt-2 font-headline text-lg font-bold">All vehicles</p>
                      <p className="text-xs text-slate-500">Show me everything</p>
                    </label>
                    {typeList.map((t, i) => {
                      const on = v.vehicle_type === t.type;
                      return (
                        <label key={t.type} className={`tile group animate-rise ${on ? "tile-on" : ""}`} style={{ animationDelay: `${i * 60}ms` }}>
                          <input type="radio" className="sr-only" value={t.type} {...register("vehicle_type")} />
                          <div className={`mx-auto h-16 w-28 transition-transform duration-500 group-hover:translate-x-2 ${on ? "text-indigo-600" : "text-slate-700"}`}>
                            <VehicleIcon type={t.type} moving={on} />
                          </div>
                          <p className="mt-2 font-headline text-lg font-bold">{t.type}</p>
                          <p className="text-xs text-slate-500">{t.seats} seats · from {rupees(t.base_rate_per_km)}/km</p>
                          {on && <span className="absolute right-3 top-3 flex h-6 w-6 animate-pop items-center justify-center rounded-full bg-indigo-600 text-xs text-paper">✓</span>}
                        </label>
                      );
                    })}
                  </div>
                </fieldset>
                <div>
                  <label className="label" htmlFor="seats">Minimum seats</label>
                  <select id="seats" className="input max-w-[200px]" {...register("min_seats")}>
                    {[1, 2, 4, 5, 7].map((n) => <option key={n} value={n}>{n}+</option>)}
                  </select>
                </div>
              </div>
            )}

            {step === 3 && (
              <div className="mt-6 space-y-7">
                <div>
                  <label className="label" htmlFor="km">Estimated km</label>
                  <div className="flex flex-wrap items-center gap-3">
                    <input type="range" min={10} max={2000} step={10} aria-label="Estimated km slider" className="min-w-[200px] flex-1 accent-indigo-600"
                      value={Number(v.est_km) || 10} onChange={(e) => setValue("est_km", Number(e.target.value), { shouldValidate: true })} />
                    <input id="km" type="number" min={1} className="input w-28 font-mono" {...register("est_km")} {...invalid("est_km")} />
                    <button type="button" className="btn-secondary whitespace-nowrap"
                      onClick={() => setValue("est_km", suggestKm(v.start, v.end, twoWheeler), { shouldValidate: true })}>
                      Suggest
                    </button>
                  </div>
                  {err("est_km")}
                </div>

                <label className={`flex cursor-pointer items-center justify-between gap-4 rounded-2xl border-2 p-4 transition-all ${v.driver_requested ? "border-indigo-600 bg-indigo-50" : "border-slate-200"} ${twoWheeler ? "cursor-not-allowed opacity-50" : "hover:border-indigo-300"}`}>
                  <span>
                    <span className="block text-sm font-bold text-slate-900">I need a driver</span>
                    <span className="text-xs text-slate-500">Four-wheelers only, ₹1,200/day. Sit back and enjoy the ride.</span>
                  </span>
                  <span className="relative inline-flex">
                    <input type="checkbox" role="switch" disabled={twoWheeler} className="peer sr-only" {...register("driver_requested")} {...invalid("driver_requested")} />
                    <span className="h-7 w-12 rounded-full bg-slate-300 transition-colors peer-checked:bg-indigo-600 peer-focus-visible:ring-2 peer-focus-visible:ring-indigo-400" />
                    <span className="absolute left-1 top-1 h-5 w-5 rounded-full bg-paper shadow transition-transform duration-300 peer-checked:translate-x-5" />
                  </span>
                </label>
                {err("driver_requested")}

                <div>
                  <label className="label" htmlFor="max">
                    Maximum price: <span className="font-mono text-indigo-600">{Number(v.max_price) >= PRICE_MAX ? "any" : rupees(Number(v.max_price))}</span>
                  </label>
                  <input id="max" type="range" min={500} max={PRICE_MAX} step={500} className="w-full accent-indigo-600" {...register("max_price")} />
                </div>
                <p className="text-xs text-slate-500">The price you see is a quote for your estimated km; the final price is set at drop-off from the actual distance.</p>
              </div>
            )}
          </div>

          <div className="mt-8 flex items-center justify-between gap-3 border-t border-slate-200 pt-6">
            <button type="button" className="btn-secondary" onClick={() => void go(step - 1)} disabled={step === 0}>← Back</button>
            {step < STEPS.length - 1 ? (
              <button type="submit" className="btn-primary px-7 py-3">Next: {STEPS[step + 1].title} →</button>
            ) : (
              <button type="submit" className="btn-accent px-8 py-3 text-base">Search vehicles</button>
            )}
          </div>
        </form>

        {/* ---------- live trip ticket ---------- */}
        <aside className="lg:col-span-4">
          <div className="sticky top-24 overflow-hidden rounded-3xl bg-gradient-to-b from-indigo-900 to-indigo-950 p-6 text-paper shadow-[0_30px_60px_-30px_rgba(28,16,58,.6)]">
            <p className="text-[10px] font-bold uppercase tracking-[.2em] text-marigold">Your trip</p>
            <div className="my-4 flex h-20 items-end justify-center">
              <div key={v.vehicle_type ?? "all"} className="w-40 animate-pop text-marigold"><VehicleIcon type={v.vehicle_type ?? "Sedan"} /></div>
            </div>
            <div className="road mb-4 h-[3px] rounded-full" />
            <SummaryRow label="Route" onEdit={() => void go(0)}>
              {pickup ? <>{branchName(pickup)} {roundTrip ? "↺ round trip" : <>→ {drop && drop !== pickup ? branchName(drop) : "…"}</>}</> : <span className="text-indigo-300">Choose a city</span>}
            </SummaryRow>
            <SummaryRow label="When" onEdit={() => void go(1)}>
              {duration(v.start, v.end)} <span className="block text-xs font-medium text-indigo-200">{pretty(v.start)}</span>
            </SummaryRow>
            <SummaryRow label="Vehicle" onEdit={() => void go(2)}>
              {v.vehicle_type ?? "Any"} · {v.min_seats}+ seats
            </SummaryRow>
            <SummaryRow label="Extras" onEdit={() => void go(3)}>
              {v.est_km} km{v.driver_requested ? " · with driver" : ""}
              {Number(v.max_price) < PRICE_MAX ? ` · up to ${rupees(Number(v.max_price))}` : ""}
            </SummaryRow>
          </div>
        </aside>
      </div>

      <section className="grid gap-5 md:grid-cols-3">
        {FEATURES.map((f, i) => (
          <div key={f.t} className="card card-hover group animate-rise space-y-3" style={{ animationDelay: `${i * 100}ms` }}>
            <span className="flex h-11 w-11 items-center justify-center rounded-xl bg-indigo-600 text-lg font-bold text-marigold transition-transform duration-300 group-hover:-rotate-6 group-hover:scale-110">{f.icon}</span>
            <h2 className="text-[21px] text-slate-900">{f.t}</h2>
            <p className="text-sm leading-relaxed text-slate-600">{f.d}</p>
          </div>
        ))}
      </section>
    </div>
  );
}
