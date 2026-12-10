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
  const [pickedClass, setChartClass] = useState<string | null>(null);
  const [pickedDate, setPickedDate] = useState<string | null>(null);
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
  // the chart opens on a class that is short somewhere (else four-wheelers), until one is picked
  const chartClass = pickedClass
    ?? ["FourWheeler", "TwoWheeler", "Driver"].find((k) => summary?.chart.some((c) => c.class === k && c.supply_before < c.demand))
    ?? "FourWheeler";
  const chartDates = useMemo(
    () => [...new Set((summary?.chart ?? []).filter((c) => c.class === chartClass).map((c) => c.date))].sort(),
    [summary, chartClass],
  );
  // default: the first day with a shortage, else the first day
  const shortDay = chartDates.find((d) => summary?.chart.some((c) => c.class === chartClass && c.date === d && c.supply_before < c.demand));
  const chartDate = pickedDate && chartDates.includes(pickedDate) ? pickedDate : shortDay ?? chartDates[0];
  const days = chartDates.length;
  const today = new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });  // YYYY-MM-DD in IST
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
          <StatCard label="Unmet bookings before" value={summary.unmet_before} hint={`next ${days} days, all classes`} />
          <StatCard label="Unmet after moves" value={summary.unmet_after} />
          <StatCard label="Cost of moves" value={rupees(summary.total_cost)} hint={`solver: ${summary.methods.join(", ")}`} />
          <StatCard label="Estimated value" value={rupees(summary.estimated_value)}
            hint={`bookings saved × ${summary.unmet_penalty ? rupees(summary.unmet_penalty) : "penalty"} − cost`} />
        </div>
      )}
      {summary && summary.plans === 0 && (
        <div role="status" className="card mb-6 border-l-4 border-l-indigo-500 text-sm text-slate-700">
          <p className="font-semibold text-slate-900">
            {summary.unmet_before === 0 ? "No moves needed: every branch has enough." : "No move is worth its cost."}
          </p>
          <p className="mt-1">
            {summary.unmet_before === 0
              ? `For the next ${days} days, each branch has at least as many free cars and drivers as its forecast demand × 1.15 (see the chart), so the optimizer leaves everything where it is. Moves appear when a branch is short and another has spare.`
              : `${summary.unmet_before} bookings may go unserved, but every possible move costs more than the ${summary.unmet_penalty ? rupees(summary.unmet_penalty) : "penalty"} each saved booking is worth (the branches are in different cities), so the optimizer keeps the cars where they are.`}
          </p>
        </div>
      )}
      {summary && chartRows.length > 0 && (
        <section className="card mb-6">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <h2 className="font-semibold">Supply vs forecast demand on {istDate(chartDate)}</h2>
            <div className="flex gap-2">
              <select aria-label="Day" className="input w-52" value={chartDate} onChange={(e) => setPickedDate(e.target.value)}>
                {chartDates.map((d) => {
                  const short = summary?.chart.filter((c) => c.class === chartClass && c.date === d && c.supply_before < c.demand).length ?? 0;
                  return <option key={d} value={d}>{istDate(d)}{short ? ` · ${short} short` : ""}</option>;
                })}
              </select>
              <select aria-label="Class" className="input w-48" value={chartClass} onChange={(e) => setChartClass(e.target.value)}>
                <option value="FourWheeler">Four-wheelers</option><option value="TwoWheeler">Two-wheelers</option><option value="Driver">Drivers</option>
              </select>
            </div>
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
      {q.data && plans.length === 0 && (summary
        ? <EmptyState title={`No ${tab.toLowerCase()} moves in the latest run.`} hint='Press "Generate plan" to run the optimizer again with fresh stock and forecasts.' />
        : <EmptyState title="No plans yet." hint='Press "Generate plan" to run the optimizer.' />)}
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
                    {p.status === "Approved" && (p.reason.startsWith("Return before") && p.planned_date.slice(0, 10) > today
                      ? <span className="text-xs text-slate-500" title="The car is lent until then">Return due {istDate(p.planned_date)}</span>
                      : <button className="btn-primary px-2 py-1" onClick={() => act.mutate({ id: p.plan_id, verb: "execute" })}>Execute</button>)}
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
