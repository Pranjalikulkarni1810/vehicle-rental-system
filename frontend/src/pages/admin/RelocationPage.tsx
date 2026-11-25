// "/admin/relocation" - generate optimizer plans, approve / reject / execute them, supply vs demand chart.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../../api/client";
import { showToast } from "../../components/Toast";
import { EmptyState, ErrorState, PageTitle, Spinner, StatCard, StatusBadge } from "../../components/ui";
import { istDate, rupees } from "../../lib/format";
import { CHART, type Plan, type RelocationSummary, shortBranch } from "./common";

type Tab = "Vehicle" | "Driver";

export default function RelocationPage() {
  const qc = useQueryClient();
  const [tab, setTab] = useState<Tab>("Vehicle");
  const [chartClass, setChartClass] = useState("FourWheeler");
  const [showHistory, setShowHistory] = useState(false);
  const q = useQuery({
    queryKey: ["plans"],
    queryFn: () => api.get<{ items: Plan[]; summary: RelocationSummary | null }>("/api/admin/relocation-plans"),
  });
  const refresh = () => qc.invalidateQueries({ queryKey: ["plans"] });
  const generate = useMutation({
    mutationFn: () => api.post<RelocationSummary>("/api/admin/relocation-plans/generate", {}),
    onSuccess: (s) => { showToast(`${s.plans} moves proposed`, "success"); refresh(); },
  });
  const act = useMutation({
    mutationFn: ({ id, verb }: { id: number; verb: "approve" | "reject" | "execute" }) =>
      api.post<Plan>(`/api/admin/relocation-plans/${id}/${verb}`),
    onSuccess: (p, v) => { showToast(`Plan #${p.plan_id} ${v.verb === "execute" ? "executed" : v.verb + "d"}`, "success"); refresh(); },
  });

  const summary = q.data?.summary;
  const chartDate = summary?.chart.find((c) => c.class === chartClass)?.date;
  const chartRows = useMemo(
    () => (summary?.chart ?? []).filter((c) => c.class === chartClass && c.date === chartDate)
      .map((c) => ({ ...c, name: shortBranch(c.branch_name) })),
    [summary, chartClass, chartDate],
  );
  // Expired (replaced by a newer run) and rejected plans are hidden unless asked for.
  const visible = (q.data?.items ?? []).filter((p) => showHistory || !["Expired", "Rejected"].includes(p.status));
  const plans = visible.filter((p) => p.resource_type === tab);

  return (
    <div>
      <PageTitle title="Relocation" subtitle="The optimizer moves cars and drivers so that supply meets forecast demand at the lowest cost. Empty trips are paid by the company."
        actions={<button className="btn-primary" disabled={generate.isPending} onClick={() => generate.mutate()}>
          {generate.isPending ? "Optimizing…" : "Generate plan"}</button>} />
      {q.isLoading && <Spinner />}
      {q.error && <ErrorState error={q.error} onRetry={() => q.refetch()} />}
      {summary && (
        <div className="mb-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <StatCard label="Unmet bookings before" value={summary.unmet_before} hint="next 2 days, all classes" />
          <StatCard label="Unmet after moves" value={summary.unmet_after} />
          <StatCard label="Cost of moves" value={rupees(summary.total_cost)} hint={`solver: ${summary.methods.join(", ")}`} />
          <StatCard label="Estimated value" value={rupees(summary.estimated_value)} hint="bookings saved × ₹1,500 − cost" />
        </div>
      )}
      {summary && chartRows.length > 0 && (
        <section className="card mb-6">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <h2 className="font-semibold">Supply vs forecast demand on {istDate(chartDate)}</h2>
            <select aria-label="Class" className="input w-48" value={chartClass} onChange={(e) => setChartClass(e.target.value)}>
              <option value="FourWheeler">Four-wheelers</option><option value="TwoWheeler">Two-wheelers</option><option value="Driver">Drivers</option>
            </select>
          </div>
          <ResponsiveContainer width="100%" height={280}>
            <BarChart data={chartRows}>
              <CartesianGrid strokeDasharray="3 3" stroke={CHART.grid} />
              <XAxis dataKey="name" fontSize={12} /><YAxis fontSize={12} allowDecimals={false} />
              <Tooltip /><Legend />
              <Bar dataKey="supply_before" name="Free now" fill={CHART.slate} />
              <Bar dataKey="supply_after" name="After moves" fill={CHART.indigo} />
              <Bar dataKey="demand" name="Needed (forecast × 1.15)" fill={CHART.amber} />
            </BarChart>
          </ResponsiveContainer>
        </section>
      )}
      <div role="tablist" className="mb-3 flex flex-wrap items-center gap-2">
        {(["Vehicle", "Driver"] as Tab[]).map((t) => (
          <button key={t} role="tab" aria-selected={tab === t} className={tab === t ? "btn-primary" : "btn-secondary"} onClick={() => setTab(t)}>
            {t}s ({visible.filter((p) => p.resource_type === t).length})
          </button>
        ))}
        <label className="ml-auto flex items-center gap-2 text-sm text-slate-600">
          <input type="checkbox" checked={showHistory} onChange={(e) => setShowHistory(e.target.checked)} />
          Show expired and rejected plans
        </label>
      </div>
      {q.data && plans.length === 0 && <EmptyState title="No plans yet." hint='Press "Generate plan" to run the optimizer.' />}
      {plans.length > 0 && (
        <div className="card overflow-x-auto p-0">
          <table className="min-w-full">
            <thead className="bg-slate-50"><tr>{["#", tab, "Move", "Date", "Km / cost", "Reason", "Status", ""].map((h) => <th key={h} className="th">{h}</th>)}</tr></thead>
            <tbody className="divide-y divide-slate-100">
              {plans.map((p) => (
                <tr key={p.plan_id}>
                  <td className="td">{p.plan_id}</td>
                  <td className="td">{p.resource_type === "Vehicle" ? <><span className="font-mono">{p.reg_no}</span><br /><span className="text-xs text-slate-500">{p.vehicle_type}</span></> : p.driver_name}</td>
                  <td className="td">{p.from_branch_name} → {p.to_branch_name}</td>
                  <td className="td">{istDate(p.planned_date)}</td>
                  <td className="td">{p.distance_km} km<br />{rupees(p.cost)}</td>
                  <td className="td max-w-xs text-xs">{p.reason}</td>
                  <td className="td"><StatusBadge status={p.status} /></td>
                  <td className="td whitespace-nowrap">
                    {p.status === "Proposed" && (
                      <div className="flex gap-1">
                        <button className="btn-primary px-2 py-1" onClick={() => act.mutate({ id: p.plan_id, verb: "approve" })}>Approve</button>
                        <button className="btn-secondary px-2 py-1" onClick={() => act.mutate({ id: p.plan_id, verb: "reject" })}>Reject</button>
                      </div>
                    )}
                    {p.status === "Approved" && <button className="btn-primary px-2 py-1" onClick={() => act.mutate({ id: p.plan_id, verb: "execute" })}>Execute</button>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
