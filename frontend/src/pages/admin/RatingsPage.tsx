// "/admin/ratings" - flags inbox, rating trend, predicted vs actual scores.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Scatter, ScatterChart, Tooltip, XAxis, YAxis, ZAxis } from "recharts";
import { api } from "../../api/client";
import { showToast } from "../../components/Toast";
import { Badge, EmptyState, ErrorState, PageTitle, Spinner } from "../../components/ui";
import { istDateTime } from "../../lib/format";
import { CHART, type Flag } from "./common";

interface RatingsReport {
  monthly: { month: string; car: number; driver: number | null; value: number; n: number }[];
  lowest_vehicles: { vehicle_id: number; reg_no: string; type: string; status: string; avg_car: number; avg_value: number; n: number }[];
  predicted_vs_actual: { rating_id: number; actual_car: number; predicted_car: number | null; actual_value: number; predicted_value: number | null }[];
  recent_comments: { comment: string; sentiment: { label: string; compound: number }; created_at: string }[];
}

const FLAG_HELP: Record<string, string> = {
  NeedsService: "Low car scores - vehicle taken out of service until a service is logged",
  RetireReview: "Still bad after a recent service - consider retiring",
  PriceReduction: "Low value-for-money - price multiplier was cut",
  ReducedTrips: "Low driver scores - assignment priority halved",
  TerminationReview: "Very low driver scores over 10 trips - review the driver",
};

export default function RatingsPage() {
  const qc = useQueryClient();
  const [vehicle, setVehicle] = useState<string>("");
  const flags = useQuery({ queryKey: ["flags"], queryFn: () => api.get<{ items: Flag[] }>("/api/admin/flags", { status: "Open" }) });
  const report = useQuery({
    queryKey: ["ratings-report", vehicle],
    queryFn: () => api.get<RatingsReport>("/api/admin/reports/ratings", vehicle ? { vehicle_id: vehicle } : undefined),
  });
  const close = useMutation({
    mutationFn: ({ id, status }: { id: number; status: "Resolved" | "Dismissed" }) => api.patch(`/api/admin/flags/${id}`, { status }),
    onSuccess: (_r, v) => { showToast(`Flag ${v.status.toLowerCase()}`, "success"); qc.invalidateQueries({ queryKey: ["flags"] }); },
  });

  return (
    <div className="space-y-6">
      <PageTitle title="Ratings & flags" subtitle="Rules act on the last 10 ratings (at least 5 needed). Every automatic change is written to the audit log." />
      <section className="card">
        <h2 className="mb-3 font-semibold">Flags inbox ({flags.data?.items.length ?? 0} open)</h2>
        {flags.isLoading && <Spinner />}
        {flags.error && <ErrorState error={flags.error} onRetry={() => flags.refetch()} />}
        {flags.data && flags.data.items.length === 0 && <EmptyState title="No open flags. All good!" />}
        {flags.data && flags.data.items.length > 0 && (
          <ul className="divide-y divide-slate-100">
            {flags.data.items.map((f) => (
              <li key={f.flag_id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                <div className="max-w-2xl">
                  <p className="font-medium"><Badge color={f.flag_type === "PriceReduction" ? "amber" : "red"}>⚑ {f.flag_type}</Badge>{" "}
                    {f.entity_type} <span className="font-mono">{f.entity_name}</span></p>
                  <p className="text-sm text-slate-600">{f.reason}</p>
                  <p className="text-xs text-slate-400">{FLAG_HELP[f.flag_type]} · {istDateTime(f.created_at)}</p>
                </div>
                <div className="flex gap-2">
                  {f.entity_type === "Vehicle" && <button className="btn-secondary px-2 py-1" onClick={() => setVehicle(String(f.entity_id))}>Show trend</button>}
                  <button className="btn-primary px-2 py-1" onClick={() => close.mutate({ id: f.flag_id, status: "Resolved" })}>Resolve</button>
                  <button className="btn-secondary px-2 py-1" onClick={() => close.mutate({ id: f.flag_id, status: "Dismissed" })}>Dismiss</button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>

      {report.isLoading && <Spinner />}
      {report.error && <ErrorState error={report.error} onRetry={() => report.refetch()} />}
      {report.data && (
        <div className="grid gap-6 xl:grid-cols-2">
          <section className="card">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="font-semibold">Average scores by month {vehicle ? `(vehicle #${vehicle})` : "(all vehicles)"}</h2>
              {vehicle && <button className="btn-secondary px-2 py-1" onClick={() => setVehicle("")}>All vehicles</button>}
            </div>
            <ResponsiveContainer width="100%" height={280}>
              <LineChart data={report.data.monthly}>
                <CartesianGrid strokeDasharray="3 3" stroke={CHART.grid} />
                <XAxis dataKey="month" fontSize={11} /><YAxis domain={[1, 5]} fontSize={12} />
                <Tooltip /><Legend />
                <Line dataKey="car" name="Car" stroke={CHART.indigo} strokeWidth={2} dot={false} />
                <Line dataKey="driver" name="Driver" stroke={CHART.emerald} strokeWidth={2} strokeDasharray="4 2" dot={false} />
                <Line dataKey="value" name="Value for money" stroke={CHART.amber} strokeWidth={2} strokeDasharray="8 3" dot={false} />
              </LineChart>
            </ResponsiveContainer>
          </section>
          <section className="card">
            <h2 className="mb-1 font-semibold">Predicted vs actual car score</h2>
            <p className="mb-3 text-xs text-slate-500">Each dot is one recent rating. Predictions are model output, not facts. Bigger dots = more ratings at that point.</p>
            <ResponsiveContainer width="100%" height={260}>
              <ScatterChart>
                <CartesianGrid strokeDasharray="3 3" stroke={CHART.grid} />
                <XAxis type="number" dataKey="actual_car" name="Actual" domain={[0.5, 5.5]} ticks={[1, 2, 3, 4, 5]} fontSize={12} />
                <YAxis type="number" dataKey="predicted_car" name="Predicted" domain={[1, 5]} fontSize={12} />
                <ZAxis range={[20, 20]} />
                <Tooltip cursor={{ strokeDasharray: "3 3" }} />
                <Scatter data={report.data.predicted_vs_actual.filter((r) => r.predicted_car !== null)} fill={CHART.indigo} fillOpacity={0.35} />
              </ScatterChart>
            </ResponsiveContainer>
          </section>
          <section className="card">
            <h2 className="mb-3 font-semibold">Lowest-rated vehicles</h2>
            <table className="min-w-full">
              <thead><tr>{["Vehicle", "Avg car", "Avg value", "Ratings", ""].map((h) => <th key={h} className="th">{h}</th>)}</tr></thead>
              <tbody className="divide-y divide-slate-100">
                {report.data.lowest_vehicles.map((v) => (
                  <tr key={v.vehicle_id}>
                    <td className="td"><span className="font-mono">{v.reg_no}</span> <span className="text-xs text-slate-500">{v.type} · {v.status}</span></td>
                    <td className="td">{v.avg_car}</td><td className="td">{v.avg_value}</td><td className="td">{v.n}</td>
                    <td className="td"><button className="text-sm text-indigo-600" onClick={() => setVehicle(String(v.vehicle_id))}>Trend</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
          <section className="card">
            <h2 className="mb-3 font-semibold">Recent comments (sentiment by VADER)</h2>
            {report.data.recent_comments.length === 0 && <p className="text-sm text-slate-500">No comments.</p>}
            <ul className="space-y-2">
              {report.data.recent_comments.map((c, i) => (
                <li key={i} className="text-sm">
                  <Badge color={c.sentiment.label === "positive" ? "green" : c.sentiment.label === "negative" ? "red" : "grey"}>{c.sentiment.label}</Badge>{" "}
                  “{c.comment}” <span className="text-xs text-slate-400">{istDateTime(c.created_at)}</span>
                </li>
              ))}
            </ul>
          </section>
        </div>
      )}
    </div>
  );
}
