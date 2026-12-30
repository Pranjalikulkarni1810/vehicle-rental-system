// "/admin/demand" - last 28 days of actual requests + the 7-day forecast, with model metrics.
import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../../api/client";
import { ErrorState, PageTitle, Spinner } from "../../components/ui";
import { CHART, useBranches } from "./common";

interface ClassMetrics { mae: number; wape: number; baseline_mae: number; baseline_wape: number; use_baseline: boolean;
  train_rows: number; test_rows: number }
interface ForecastResponse {
  forecast: { branch_id: number; vehicle_class: string; forecast_date: string; predicted_bookings: number }[];
  actuals: { date: string; branch_id: number; vehicle_class: string; requests: number }[];
  metrics: Record<string, ClassMetrics | string | number> | null;
  trained_at: string | null;
}

export default function DemandPage() {
  const branches = useBranches();
  const [picked, setPicked] = useState<string | null>(null);
  const branch = picked ?? (branches.data?.[0] ? String(branches.data[0].id) : "");  // first branch until one is chosen
  const [cls, setCls] = useState("FourWheeler");
  const q = useQuery({
    queryKey: ["forecast", branch, cls],
    queryFn: () => api.get<ForecastResponse>("/api/admin/ml/forecast", { branch_id: branch, vehicle_class: cls }),
    enabled: branch !== "",
  });
  const rows = useMemo(() => {
    if (!q.data) return [];
    const map = new Map<string, { date: string; actual?: number; forecast?: number }>();
    for (const a of q.data.actuals) map.set(a.date, { date: a.date, actual: a.requests });
    for (const f of q.data.forecast) map.set(f.forecast_date, { ...(map.get(f.forecast_date) ?? { date: f.forecast_date }), forecast: f.predicted_bookings });
    return [...map.values()].sort((a, b) => a.date.localeCompare(b.date));
  }, [q.data]);
  const m = q.data?.metrics?.[cls] as ClassMetrics | undefined;

  return (
    <div>
      <PageTitle title="Demand forecast" subtitle="Requests per day = bookings + requests we could not serve (lost demand)."
        actions={
          <div className="flex gap-2">
            <select aria-label="Branch" className="input w-56" value={branch} onChange={(e) => setPicked(e.target.value)}>
              {branches.data?.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
            </select>
            <select aria-label="Class" className="input w-44" value={cls} onChange={(e) => setCls(e.target.value)}>
              <option value="FourWheeler">Four-wheelers</option><option value="TwoWheeler">Two-wheelers</option>
            </select>
          </div>
        } />
      {q.isLoading && <Spinner />}
      {q.error && <ErrorState error={q.error} onRetry={() => q.refetch()} />}
      {q.data && (
        <div className="grid gap-6 xl:grid-cols-3">
          <section className="card xl:col-span-2">
            <h2 className="mb-3 font-semibold">Last 28 days and next 7 days</h2>
            <ResponsiveContainer width="100%" height={320}>
              <LineChart data={rows}>
                <CartesianGrid strokeDasharray="3 3" stroke={CHART.grid} />
                <XAxis dataKey="date" fontSize={11} /><YAxis fontSize={12} />
                <Tooltip /><Legend />
                <Line isAnimationActive={false} dataKey="actual" name="Actual requests" stroke={CHART.slate} strokeWidth={2} dot={false} connectNulls={false} />
                <Line isAnimationActive={false} dataKey="forecast" name="Forecast" stroke={CHART.indigo} strokeWidth={2} strokeDasharray="6 3" dot />
              </LineChart>
            </ResponsiveContainer>
          </section>
          <section className="card">
            <h2 className="mb-3 font-semibold">Model quality (8-week test)</h2>
            {m ? (
              <table className="w-full text-sm">
                <thead><tr><th className="th">Metric</th><th className="th">Model</th><th className="th">Baseline*</th></tr></thead>
                <tbody>
                  <tr><td className="td">MAE (requests/day)</td><td className="td">{m.mae.toFixed(2)}</td><td className="td">{m.baseline_mae.toFixed(2)}</td></tr>
                  <tr><td className="td">WAPE</td><td className="td">{(m.wape * 100).toFixed(1)}%</td><td className="td">{(m.baseline_wape * 100).toFixed(1)}%</td></tr>
                </tbody>
              </table>
            ) : <p className="text-sm text-slate-500">No model trained yet - the forecast uses the seasonal-naive fallback.</p>}
            {m && <p className="mt-3 text-sm">{m.use_baseline ? "The model did not beat the baseline, so the baseline is used." : "The model beats the baseline and is used."}</p>}
            <p className="mt-3 text-xs text-slate-500">*Baseline = same weekday last week. Lower is better. Trained {q.data.trained_at?.slice(0, 16).replace("T", " ") ?? "never"} UTC on synthetic data.</p>
          </section>
        </div>
      )}
    </div>
  );
}
