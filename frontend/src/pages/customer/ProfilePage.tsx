// "/profile" - account details, trips so far and progress to the next loyalty tier.
import { useQuery } from "@tanstack/react-query";
import { api } from "../../api/client";
import type { MyStats } from "../../api/types";
import { useAuth } from "../../auth/AuthContext";
import { ErrorState, Spinner, StatCard } from "../../components/ui";
import { istDate, pct, rupees } from "../../lib/format";

export default function ProfilePage() {
  const { user } = useAuth();
  const q = useQuery({ queryKey: ["my-stats"], queryFn: () => api.get<MyStats>("/api/me/stats") });
  if (q.isLoading) return <Spinner />;
  if (q.error) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const s = q.data!;
  const prevTier = [...s.tiers].reverse().find((t) => t.trips <= s.previous_trips)?.trips ?? 0;
  const progress = s.next_tier
    ? Math.min(100, Math.round(((s.previous_trips - prevTier) / (s.next_tier.trips_needed - prevTier)) * 100))
    : 100;
  return (
    <div className="space-y-6">
      <div className="card">
        <h1 className="text-2xl font-semibold">{user?.name}</h1>
        <p className="text-sm text-slate-600">{user?.email} · {user?.phone}</p>
        <p className="text-sm text-slate-600">Licence {user?.licence_no}, valid until {istDate(user?.licence_expiry)}</p>
      </div>
      <div className="grid gap-4 sm:grid-cols-3">
        <StatCard label="Completed trips" value={s.previous_trips} />
        <StatCard label="Total spent" value={rupees(s.total_spent)} />
        <StatCard label="Your loyalty discount" value={pct(s.loyalty_discount)} />
      </div>
      <div className="card">
        <h2 className="font-semibold">Loyalty progress</h2>
        {s.next_tier ? (
          <p className="mt-1 text-sm text-slate-600">
            {s.next_tier.trips_to_go} more completed trip{s.next_tier.trips_to_go > 1 ? "s" : ""} to unlock{" "}
            {pct(s.next_tier.discount)} off.
          </p>
        ) : (
          <p className="mt-1 text-sm text-slate-600">You have reached the top tier. Thank you!</p>
        )}
        <div className="mt-3 h-3 w-full rounded-full bg-slate-100" role="progressbar" aria-valuenow={progress}
          aria-valuemin={0} aria-valuemax={100} aria-label="Progress to next tier">
          <div className="h-3 rounded-full bg-indigo-600" style={{ width: `${progress}%` }} />
        </div>
        <ul className="mt-4 flex flex-wrap gap-2 text-xs">
          {s.tiers.map((t) => (
            <li key={t.trips} className={`rounded-full px-3 py-1 ${s.previous_trips >= t.trips ? "bg-indigo-600 text-white" : "bg-slate-100 text-slate-600"}`}>
              {t.trips} trips → {pct(t.discount)} off
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
