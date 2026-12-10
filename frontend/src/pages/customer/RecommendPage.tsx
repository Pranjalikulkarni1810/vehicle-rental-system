// "/for-you" - Picked for you: describe the trip, get the free cars ranked by trip fit, taste
// (a collaborative-filtering model trained on past trips), price and rating, each with its reasons.
import { useMutation, useQuery } from "@tanstack/react-query";
import { type ReactNode, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../../api/client";
import type { Branch, Recommendation, RecommendResponse } from "../../api/types";
import { VehicleIcon } from "../../components/VehicleIcon";
import { ErrorState } from "../../components/ui";
import { localInputToUtc, rupees, toLocalInput } from "../../lib/format";

type Luggage = "none" | "light" | "heavy";
interface Needs { pickup: string; start: string; end: string; people: number; luggage: Luggage; km: number; budget: string }

const at = (days: number, hour: number) => { const d = new Date(); d.setDate(d.getDate() + days); d.setHours(hour, 0, 0, 0); return d; };
const STYLES: { label: string; icon: string; hint: string; set: (n: Needs) => Needs }[] = [
  { label: "Solo city run", icon: "Two-Wheeler", hint: "1 person · no bags · 40 km",
    set: (n) => ({ ...n, people: 1, luggage: "none", km: 40, start: toLocalInput(at(1, 10)), end: toLocalInput(at(1, 18)) }) },
  { label: "Weekend with friends", icon: "Hatchback", hint: "4 people · light bags · 350 km",
    set: (n) => ({ ...n, people: 4, luggage: "light", km: 350, start: toLocalInput(at(2, 8)), end: toLocalInput(at(4, 8)) }) },
  { label: "Family holiday", icon: "SUV", hint: "5 people · heavy bags · 900 km",
    set: (n) => ({ ...n, people: 5, luggage: "heavy", km: 900, start: toLocalInput(at(3, 7)), end: toLocalInput(at(7, 7)) }) },
  { label: "Business trip", icon: "Sedan", hint: "2 people · light bags · 600 km",
    set: (n) => ({ ...n, people: 2, luggage: "light", km: 600, start: toLocalInput(at(1, 7)), end: toLocalInput(at(3, 19)) }) },
];
const LUGGAGE: { key: Luggage; label: string }[] = [
  { key: "none", label: "None" }, { key: "light", label: "Backpacks" }, { key: "heavy", label: "Suitcases" },
];
const SCORE_LABEL = { fit: "Trip fit", taste: "Your taste (ML)", price: "Price", rating: "Car rating" } as const;
const SHARE_NOTE = { fit: "multiplies the rest", taste: "", price: "", rating: "" } as const;

function MatchRing({ value, size = 64 }: { value: number; size?: number }) {
  const r = 26, c = 2 * Math.PI * r;
  return (
    <div className="relative shrink-0" style={{ width: size, height: size }}>
      <svg viewBox="0 0 64 64" className="h-full w-full -rotate-90" aria-hidden>
        <circle cx="32" cy="32" r={r} stroke="#EDE8F7" strokeWidth="6" fill="none" />
        <circle cx="32" cy="32" r={r} stroke="url(#matchGrad)" strokeWidth="6" fill="none" strokeLinecap="round"
          strokeDasharray={c} strokeDashoffset={c * (1 - value / 100)} className="transition-[stroke-dashoffset] duration-1000 ease-out" />
        <defs><linearGradient id="matchGrad" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stopColor="#FFB31F" /><stop offset="1" stopColor="#FF5A3C" /></linearGradient></defs>
      </svg>
      <span className="absolute inset-0 flex flex-col items-center justify-center leading-none">
        <span className="font-headline text-lg font-extrabold">{value}%</span>
        <span className="text-[9px] font-bold uppercase tracking-wider text-slate-500">match</span>
      </span>
    </div>
  );
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return <div><p className="mb-1.5 text-xs font-bold uppercase tracking-wider text-slate-500">{label}</p>{children}</div>;
}

function PickCard({ p, i, weights, onBook }: { p: Recommendation; i: number; weights: RecommendResponse["weights"]; onBook: () => void }) {
  const [open, setOpen] = useState(false);
  const best = i === 0 && !p.over_budget;
  return (
    <li className={`card card-hover group relative animate-rise overflow-hidden ${best ? "ring-2 ring-marigold" : ""}`} style={{ animationDelay: `${i * 90}ms` }}>
      {best && <span className="absolute right-0 top-0 rounded-bl-2xl bg-gradient-to-r from-marigold to-coral px-3 py-1 text-[11px] font-extrabold uppercase tracking-wider text-indigo-950">Best match</span>}
      <div className="flex flex-wrap items-center gap-4">
        <MatchRing value={p.match} />
        <div className="w-24 shrink-0 text-indigo-600 transition-transform duration-500 group-hover:translate-x-2"><VehicleIcon type={p.vehicle.type} /></div>
        <div className="min-w-0 flex-1">
          <p className="font-headline text-xl font-extrabold">{p.vehicle.type}</p>
          <p className="text-sm text-slate-500">
            <span className="font-mono">{p.vehicle.reg_no}</span> · {p.vehicle.seats} seats · {p.vehicle.condition}
            {p.avg_car_score !== null && <> · <span className="font-bold text-amber-700">★ {p.avg_car_score.toFixed(1)}</span></>}
          </p>
        </div>
        <div className="text-right">
          <p className="font-headline text-2xl font-extrabold">{rupees(p.price)}</p>
          <button className="btn-accent mt-1" onClick={onBook}>Book this <span aria-hidden>→</span></button>
        </div>
      </div>
      <ul className="mt-4 flex flex-wrap gap-2">
        {p.reasons.map((r) => (
          <li key={r} className="inline-flex items-center gap-1.5 rounded-full bg-indigo-50 px-3 py-1 text-xs font-bold text-indigo-800">
            <svg viewBox="0 0 16 16" className="h-3.5 w-3.5 text-indigo-500" fill="none" stroke="currentColor" strokeWidth="2.4" aria-hidden><path d="M3 8.5l3 3 7-7" /></svg>{r}
          </li>
        ))}
        {p.warnings.map((w) => (
          <li key={w} className="inline-flex items-center gap-1.5 rounded-full bg-rose-50 px-3 py-1 text-xs font-bold text-rose-700">! {w}</li>
        ))}
      </ul>
      <button className="mt-3 text-xs font-bold text-indigo-600 hover:underline" onClick={() => setOpen(!open)} aria-expanded={open}>
        {open ? "Hide" : "Why"} this score
      </button>
      {open && (
        <div className="mt-3 grid animate-rise gap-2 sm:grid-cols-2">
          {(Object.keys(SCORE_LABEL) as (keyof typeof SCORE_LABEL)[]).map((k) => (
            <div key={k}>
              <div className="flex justify-between text-xs"><span className="font-semibold">{SCORE_LABEL[k]} <span className="text-slate-400">{SHARE_NOTE[k] || `${Math.round(weights[k] * 100)}% share`}</span></span>
                <span className="font-mono">{Math.round(p.scores[k] * 100)}</span></div>
              <div className="mt-1 h-2 overflow-hidden rounded-full bg-slate-100">
                <div className="h-full rounded-full bg-gradient-to-r from-indigo-400 to-indigo-600 transition-[width] duration-700" style={{ width: `${p.scores[k] * 100}%` }} />
              </div>
            </div>
          ))}
        </div>
      )}
    </li>
  );
}

function HowItWorks({ data }: { data: RecommendResponse }) {
  const m = data.model.metrics;
  const pct = (x: number) => `${(x * 100).toFixed(1)}%`;
  return (
    <section className="card mt-8 animate-rise">
      <p className="eyebrow">How this works</p>
      <h2 className="mt-1 text-xl">Four signals, one score</h2>
      <p className="mt-3 rounded-2xl bg-ivory p-4 text-center font-mono text-sm font-semibold text-slate-800">
        match = <span className="text-indigo-700">trip fit</span> × ({Math.round(data.weights.fit * 100)}% + {Math.round(data.weights.taste * 100)}% taste
        + {Math.round(data.weights.price * 100)}% price + {Math.round(data.weights.rating * 100)}% rating)
      </p>
      <p className="mt-2 text-xs text-slate-500">Fit multiplies everything else, so a car without room for your bags can't win just by being cheap.</p>
      <p className="mt-4 text-sm text-slate-600">
        <strong>Trip fit</strong> checks seats, boot space, long-drive comfort, city parking and your budget.{" "}
        <strong>Your taste</strong> comes from an item-based collaborative-filtering model ("customers who rented your past cars
        also chose…") trained on {m ? m.trips.toLocaleString("en-IN") : "all"} completed trips
        {data.taste_source === "popularity" && " - you have no trips yet (or no model is trained), so it uses the most popular cars"}.
      </p>
      {m && (
        <div className="mt-4 rounded-2xl bg-gradient-to-br from-indigo-950 to-indigo-800 p-4 text-sm text-indigo-100">
          <p className="text-[11px] font-bold uppercase tracking-[.2em] text-marigold">Model check · hide each customer's last trip, predict it</p>
          <div className="mt-3 grid grid-cols-3 gap-3 text-center">
            {[["Our model", m.hit_rate], ["Most popular", m.popularity_hit_rate], ["Random", m.random_hit_rate]].map(([l, v]) => (
              <div key={l as string}><p className="font-headline text-2xl font-extrabold text-paper">{pct(v as number)}</p><p className="text-xs">{l} · top {m.k}</p></div>
            ))}
          </div>
          <p className="mt-3 text-xs text-indigo-200">
            Tested on {m.customers_tested.toLocaleString("en-IN")} customers. The sample data is synthetic and its customers picked cars at
            random, so taste can only add a little here; with real customers it would learn more. That is why trip fit carries the most weight.
          </p>
        </div>
      )}
    </section>
  );
}

export default function RecommendPage() {
  const navigate = useNavigate();
  const branches = useQuery({ queryKey: ["branches"], queryFn: () => api.get<Branch[]>("/api/branches") });
  const [n, setN] = useState<Needs>(() => STYLES[1].set({ pickup: "1001", start: "", end: "", people: 1, luggage: "light", km: 100, budget: "" }));
  const [style, setStyle] = useState(1);
  const m = useMutation({
    mutationFn: (x: Needs) => api.post<RecommendResponse>("/api/recommendations", {
      pickup_branch_id: Number(x.pickup), start: localInputToUtc(x.start), end: localInputToUtc(x.end), est_km: x.km,
      people: x.people, luggage: x.luggage, budget: x.budget ? Number(x.budget) : null,
    }),
  });
  const set = <K extends keyof Needs>(k: K, v: Needs[K]) => { setN({ ...n, [k]: v }); setStyle(-1); };
  const bad = !n.start || !n.end || new Date(n.end) <= new Date(n.start) ? "The end must be after the start." : null;
  const d = m.data;

  return (
    <div>
      <section className="relative mb-8 animate-rise overflow-hidden rounded-3xl bg-gradient-to-br from-indigo-950 via-indigo-900 to-indigo-700 px-6 py-10 text-paper sm:px-10">
        <div aria-hidden className="absolute -right-16 -top-16 h-64 w-64 rounded-full bg-marigold/20 blur-3xl" />
        <div className="relative">
          <p className="inline-flex items-center gap-2 text-[11px] font-bold uppercase tracking-[.2em] text-marigold">
            <span className="h-2 w-2 animate-glow rounded-full bg-marigold" /> ROVE smart picks
          </p>
          <h1 className="mt-2 text-[44px] font-extrabold leading-[48px] text-paper">Picked for you.</h1>
          <p className="mt-2 max-w-xl text-indigo-200">Tell us about the trip. We rank every free car by how well it fits, what customers like you chose, its price and its rating.</p>
          <div aria-hidden className="relative mt-6 h-10 overflow-hidden">
            <div className="road absolute inset-x-0 bottom-2 h-[3px] animate-lane opacity-60" />
            <div className="absolute bottom-2 w-20 animate-cross text-marigold [animation-duration:9s]"><VehicleIcon type="SUV" moving /></div>
          </div>
        </div>
      </section>

      <div className="grid gap-8 lg:grid-cols-[360px_1fr]">
        <form className="card h-max space-y-5 lg:sticky lg:top-24" onSubmit={(e) => { e.preventDefault(); if (!bad) m.mutate(n); }}>
          <Field label="Trip style">
            <div className="grid grid-cols-2 gap-2">
              {STYLES.map((s, i) => (
                <button type="button" key={s.label} onClick={() => { setN(s.set(n)); setStyle(i); }}
                  className={`tile flex flex-col items-start gap-1 p-2.5 text-left ${style === i ? "tile-on" : ""}`}>
                  <span className="w-12 text-indigo-600"><VehicleIcon type={s.icon} /></span>
                  <span className="text-xs font-extrabold">{s.label}</span>
                  <span className="text-[10px] text-slate-500">{s.hint}</span>
                </button>
              ))}
            </div>
          </Field>
          <Field label="Pick up and return at">
            <select aria-label="Branch" className="input" value={n.pickup} onChange={(e) => set("pickup", e.target.value)}>
              {branches.data?.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
            </select>
          </Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="From (IST)"><input aria-label="From" type="datetime-local" className="input px-2 text-sm" value={n.start} onChange={(e) => set("start", e.target.value)} /></Field>
            <Field label="To (IST)"><input aria-label="To" type="datetime-local" className="input px-2 text-sm" value={n.end} onChange={(e) => set("end", e.target.value)} /></Field>
          </div>
          <Field label="People">
            <div className="flex items-center gap-3">
              <button type="button" className="btn-secondary h-10 w-10 p-0" aria-label="Fewer people" onClick={() => set("people", Math.max(1, n.people - 1))}>−</button>
              <span className="w-8 text-center font-headline text-2xl font-extrabold" aria-live="polite">{n.people}</span>
              <button type="button" className="btn-secondary h-10 w-10 p-0" aria-label="More people" onClick={() => set("people", Math.min(8, n.people + 1))}>+</button>
              <span className="flex gap-0.5 text-indigo-400" aria-hidden>{Array.from({ length: n.people }, (_, i) => <span key={i} className="h-3 w-3 animate-pop rounded-full bg-current" />)}</span>
            </div>
          </Field>
          <Field label="Luggage">
            <div className="grid grid-cols-3 gap-2" role="radiogroup" aria-label="Luggage">
              {LUGGAGE.map((l) => (
                <button type="button" role="radio" aria-checked={n.luggage === l.key} key={l.key} onClick={() => set("luggage", l.key)}
                  className={`tile py-2 text-xs font-bold ${n.luggage === l.key ? "tile-on" : ""}`}>{l.label}</button>
              ))}
            </div>
          </Field>
          <Field label={`Distance · ${n.km.toLocaleString("en-IN")} km`}>
            <input aria-label="Distance in km" type="range" min={10} max={2000} step={10} value={n.km} onChange={(e) => set("km", Number(e.target.value))} className="w-full accent-indigo-600" />
          </Field>
          <Field label="Budget (optional)">
            <input aria-label="Budget" type="number" min={1} className="input" placeholder="e.g. 5000" value={n.budget} onChange={(e) => set("budget", e.target.value)} />
          </Field>
          {bad && <p className="text-sm font-semibold text-rose-600">{bad}</p>}
          <button className="btn-accent w-full py-3" disabled={!!bad || m.isPending}>{m.isPending ? "Matching…" : "Find my matches"}</button>
        </form>

        <div>
          {m.isIdle && (
            <div className="card flex flex-col items-center py-16 text-center">
              <div className="w-40 animate-bob text-indigo-300"><VehicleIcon type="Sedan" /></div>
              <p className="mt-4 font-headline text-xl font-extrabold">Your matches will appear here</p>
              <p className="mt-1 text-sm text-slate-500">Pick a trip style or fill in the details, then press Find my matches.</p>
            </div>
          )}
          {m.isPending && (
            <div className="card py-12 text-center">
              <p className="font-headline text-lg font-extrabold">Matching cars to your trip…</p>
              <div className="relative mx-auto mt-6 h-16 max-w-md overflow-hidden" aria-hidden>
                <div className="road absolute inset-x-0 bottom-3 h-[3px] animate-lane" />
                <div className="absolute bottom-3 w-20 animate-cross text-coral [animation-duration:2.2s]"><VehicleIcon type="Hatchback" moving /></div>
              </div>
              <p className="mt-3 text-xs text-slate-500">Checking which cars are free, pricing them and scoring each one</p>
            </div>
          )}
          {m.error && <ErrorState error={m.error} onRetry={() => m.mutate(n)} />}
          {d && d.results.length === 0 && (
            <div className="card py-12 text-center">
              <p className="font-headline text-xl font-extrabold">No car is free for these dates here</p>
              <p className="mt-1 text-sm text-slate-500">Try other dates, fewer people or another branch.</p>
            </div>
          )}
          {d && d.results.length > 0 && (
            <>
              <div className="mb-4 flex flex-wrap items-end justify-between gap-2">
                <div>
                  <p className="eyebrow">{d.results.length} of {d.considered} free cars</p>
                  <h2 className="mt-1 text-2xl">Your top matches</h2>
                </div>
                {d.profile.trips > 0 && (
                  <p className="rounded-full bg-paper px-3 py-1.5 text-xs font-bold text-slate-600 ring-1 ring-slate-200">
                    From your {d.profile.trips} trip{d.profile.trips > 1 ? "s" : ""}{d.profile.favourite_type && `, mostly ${d.profile.favourite_type}`}
                  </p>
                )}
              </div>
              {d.within_budget !== null && d.within_budget < d.results.length && (
                <div role="status" className="mb-4 rounded-2xl bg-coral/10 px-4 py-3 text-sm text-slate-800 ring-1 ring-coral/30">
                  {d.within_budget === 0
                    ? "No free car fits your budget for this trip, so these are the cheapest options above it. Try a higher budget, fewer km or a shorter trip."
                    : `Only ${d.within_budget} car${d.within_budget > 1 ? "s fit" : " fits"} your budget; the rest of the list is the cheapest options above it.`}
                </div>
              )}
              <ul className="space-y-4">
                {d.results.map((p, i) => (
                  <PickCard key={p.quote_ref} p={p} i={i} weights={d.weights} onBook={() => navigate(`/book/${encodeURIComponent(p.quote_ref)}`)} />
                ))}
              </ul>
              <HowItWorks data={d} />
            </>
          )}
        </div>
      </div>
    </div>
  );
}
