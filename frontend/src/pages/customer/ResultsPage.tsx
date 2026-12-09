// "/results" - priced vehicles for the request in the URL.
import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api } from "../../api/client";
import type { SearchResponse, SearchResult } from "../../api/types";
import { useAuth } from "../../auth/AuthContext";
import { WhyThisPrice } from "../../components/PriceBreakdown";
import { VehicleIcon } from "../../components/VehicleIcon";
import { EmptyState, ErrorState, Spinner, StatusBadge } from "../../components/ui";
import { istDateTime, rupees } from "../../lib/format";

const LOST: Record<string, string> = {
  NO_VEHICLE: "No vehicles match. Try another branch or date.",
  NO_DRIVER: "No driver is free for that time. Try without a driver or another time.",
  PRICE_FILTER: "Vehicles are available, but none within your price limit. Try a higher maximum price.",
};

export default function ResultsPage() {
  const [params, setParams] = useSearchParams();
  const { user } = useAuth();
  const navigate = useNavigate();
  const body = {
    vehicle_type: params.get("type") ?? undefined,
    pickup_branch_id: Number(params.get("pickup")),
    drop_branch_id: Number(params.get("drop")),
    start: params.get("start"),
    end: params.get("end"),
    est_km: Number(params.get("km")),
    min_seats: Number(params.get("seats") ?? 1),
    driver_requested: params.get("driver") === "1",
    max_price: params.get("max") ? Number(params.get("max")) : undefined,
    sort: params.get("sort") ?? "best_value",
  };
  const q = useQuery({
    queryKey: ["search", body, user?.id],
    queryFn: () => api.post<SearchResponse>("/api/search", body, true),
    staleTime: 60_000,
    retry: false,
  });

  const book = (r: SearchResult) => {
    const target = `/book/${encodeURIComponent(r.quote_ref)}`;
    if (user?.role === "customer") navigate(target);
    else navigate("/login", { state: { from: target } });
  };

  return (
    <div>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div className="animate-rise">
          <p className="eyebrow">{q.data ? `${q.data.results.length} ready to roll` : "Searching"}</p>
          <h1 className="mt-1 text-[34px] leading-tight">Available vehicles</h1>
          <p className="text-sm text-slate-500">
            {istDateTime(body.start)} → {istDateTime(body.end)} · {body.est_km} km{body.driver_requested ? " · with driver" : ""}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <label htmlFor="sort" className="text-sm text-slate-600">Sort by</label>
          <select id="sort" className="input w-44" value={body.sort}
            onChange={(e) => { params.set("sort", e.target.value); setParams(params); }}>
            <option value="best_value">Best value</option>
            <option value="price_asc">Price: low to high</option>
            <option value="price_desc">Price: high to low</option>
            <option value="rating_desc">Rating</option>
          </select>
          <Link to="/" className="btn-secondary">New search</Link>
        </div>
      </div>

      {q.isLoading && <Spinner label="Finding and pricing vehicles" />}
      {q.error && <ErrorState error={q.error} onRetry={() => q.refetch()} />}
      {q.data && <Banners data={q.data} />}
      {q.data && q.data.results.length === 0 && (
        <EmptyState title={LOST[q.data.lost_reason ?? "NO_VEHICLE"] ?? LOST.NO_VEHICLE}
          action={<Link to="/" className="btn-primary">Change search</Link>} />
      )}
      <div className="grid gap-5 md:grid-cols-2">
        {q.data?.results.map((r, i) => <ResultCard key={r.quote_ref} r={r} i={i} onBook={() => book(r)} />)}
      </div>
    </div>
  );
}

function Banners({ data }: { data: SearchResponse }) {
  const oneWayDiscount = data.results.some((r) => Number(r.price_breakdown.oneway_factor) < 1);
  return (
    <div className="mb-4 space-y-2">
      {(data.loyalty_rate ?? 0) > 0 && (
        <p className="rounded-lg bg-emerald-50 px-4 py-2 text-sm text-emerald-800">
          Welcome back! Your returning-customer discount of {Math.round((data.loyalty_rate ?? 0) * 100)}% is included.
        </p>
      )}
      {oneWayDiscount && (
        <p className="rounded-lg bg-indigo-50 px-4 py-2 text-sm text-indigo-800">
          One-way discount applied: this trip helps us move vehicles to where they are needed.
        </p>
      )}
    </div>
  );
}

function ResultCard({ r, i, onBook }: { r: SearchResult; i: number; onBook: () => void }) {
  const v = r.vehicle;
  return (
    <article className="card card-hover group flex animate-rise flex-col gap-4 overflow-hidden" style={{ animationDelay: `${Math.min(i, 10) * 70}ms` }}
      aria-label={`${v.type} ${v.reg_no}`}>
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-center gap-4">
          <span className="relative flex h-16 w-24 shrink-0 items-end justify-center overflow-hidden rounded-xl bg-gradient-to-b from-indigo-50 to-indigo-100 pb-1" aria-hidden>
            <span className="road absolute inset-x-0 bottom-1 h-[2px] opacity-0 transition-opacity group-hover:animate-lane group-hover:opacity-100" />
            <span className="w-20 text-indigo-600 transition-transform duration-500 group-hover:translate-x-1"><VehicleIcon type={v.type} /></span>
          </span>
          <div>
            <h2 className="text-[22px] font-bold leading-7 text-slate-900">{v.type}</h2>
            <p className="font-mono text-xs text-slate-500">{v.reg_no}</p>
            <p className="mt-0.5 text-sm text-slate-600">
              {v.seats} seats{v.fuel ? ` · ${v.fuel}` : ""}{v.age_years !== null ? ` · ${v.age_years} yr old` : ""}
            </p>
          </div>
        </div>
        <StatusBadge status={v.condition} />
      </div>
      <p className="text-sm text-slate-600">
        Predicted value rating <strong>{r.expected_value_score.toFixed(1)}</strong>/5
        {r.avg_car_score !== null && <> · car rated {r.avg_car_score.toFixed(1)} (based on {r.rating_count} reviews)</>}
        {r.driver_included && r.driver_name && <> · driver: {r.driver_name}</>}
      </p>
      <div className="mt-auto flex items-end justify-between gap-3 border-t border-slate-200 pt-4">
        <div>
          <p className="font-headline text-[34px] font-extrabold leading-none text-slate-900">{rupees(r.price)}</p>
          <WhyThisPrice breakdown={r.price_breakdown} explanation={r.explanation} />
        </div>
        <button className="btn-accent px-6" onClick={onBook}>Book <span aria-hidden className="transition-transform group-hover:translate-x-1">→</span></button>
      </div>
    </article>
  );
}
