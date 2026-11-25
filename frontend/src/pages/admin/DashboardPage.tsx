// "/admin" - KPI cards, revenue/profit by month, bookings by branch.
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../../api/client";
import { ErrorState, PageTitle, Spinner, StatCard } from "../../components/ui";
import { compactRupees, rupees } from "../../lib/format";
import { CHART, shortBranch, useBranches } from "./common";

interface Kpi {
  revenue: number;
  profit: number;
  margin_pct: number | null;
  utilization_pct: number | null;
  bookings: number;
  completed: number;
  cancelled: number;
  lost_demand: number | null;
  monthly: { Month: string; revenue: number; profit: number; operating_cost: number; driver_cost: number;
    maintenance_cost: number; relocation_cost: number; margin_pct: number | null }[];
  bookings_by_branch: { branch_id: number; branch_name: string; bookings: number }[];
  from: string;
  to: string;
}

export default function DashboardPage() {
  const [branch, setBranch] = useState<string>("");
  const branches = useBranches();
  const q = useQuery({
    queryKey: ["kpi", branch],
    queryFn: () => api.get<Kpi>("/api/admin/reports/kpi", branch ? { branch_id: branch } : undefined),
  });
  return (
    <div>
      <PageTitle title="Dashboard" subtitle={q.data ? `${q.data.from} to ${q.data.to}` : "Last 12 months"}
        actions={
          <select aria-label="Branch filter" className="input w-60" value={branch} onChange={(e) => setBranch(e.target.value)}>
            <option value="">All branches</option>
            {branches.data?.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
          </select>
        } />
      {q.isLoading && <Spinner />}
      {q.error && <ErrorState error={q.error} onRetry={() => q.refetch()} />}
      {q.data && (
        <>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
            <StatCard label="Revenue" value={compactRupees(q.data.revenue)} />
            <StatCard label="Profit" value={compactRupees(q.data.profit)} hint="after running, driver, service and relocation costs" />
            <StatCard label="Margin" value={q.data.margin_pct === null ? "-" : `${q.data.margin_pct.toFixed(1)}%`} />
            <StatCard label="Utilization" value={q.data.utilization_pct === null ? "-" : `${q.data.utilization_pct.toFixed(1)}%`} hint="rented hours / fleet hours" />
            <StatCard label="Bookings" value={q.data.bookings.toLocaleString("en-IN")} hint={`${q.data.cancelled} cancelled`} />
            <StatCard label="Lost demand" value={q.data.lost_demand?.toLocaleString("en-IN") ?? "n/a"} hint="requests we could not serve" />
          </div>
          <div className="mt-6 grid gap-6 xl:grid-cols-2">
            <section className="card">
              <h2 className="mb-3 font-semibold">Revenue and profit by month</h2>
              <ResponsiveContainer width="100%" height={300}>
                <LineChart data={q.data.monthly}>
                  <CartesianGrid strokeDasharray="3 3" stroke={CHART.grid} />
                  <XAxis dataKey="Month" fontSize={12} />
                  <YAxis tickFormatter={(v: number) => compactRupees(v)} fontSize={12} width={80} />
                  <Tooltip formatter={(v: number) => rupees(v)} />
                  <Legend />
                  <Line type="monotone" dataKey="revenue" name="Revenue" stroke={CHART.indigo} strokeWidth={2} dot={false} />
                  <Line type="monotone" dataKey="profit" name="Profit" stroke={CHART.emerald} strokeWidth={2} strokeDasharray="6 3" dot={false} />
                </LineChart>
              </ResponsiveContainer>
            </section>
            <section className="card">
              <h2 className="mb-3 font-semibold">Bookings by pickup branch</h2>
              <ResponsiveContainer width="100%" height={300}>
                <BarChart data={q.data.bookings_by_branch.map((b) => ({ ...b, name: shortBranch(b.branch_name) }))}>
                  <CartesianGrid strokeDasharray="3 3" stroke={CHART.grid} />
                  <XAxis dataKey="name" fontSize={12} />
                  <YAxis fontSize={12} />
                  <Tooltip />
                  <Bar dataKey="bookings" name="Bookings" fill={CHART.indigo} radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </section>
          </div>
          <section className="card mt-6 overflow-x-auto">
            <h2 className="mb-3 font-semibold">Monthly profit and loss</h2>
            <table className="min-w-full">
              <thead><tr>{["Month", "Revenue", "Running", "Drivers", "Service", "Relocation", "Profit", "Margin"].map((h) => <th key={h} className="th">{h}</th>)}</tr></thead>
              <tbody className="divide-y divide-slate-100">
                {[...q.data.monthly].reverse().map((m) => (
                  <tr key={m.Month}>
                    <td className="td">{m.Month}</td><td className="td">{rupees(m.revenue)}</td><td className="td">{rupees(m.operating_cost)}</td>
                    <td className="td">{rupees(m.driver_cost)}</td><td className="td">{rupees(m.maintenance_cost)}</td>
                    <td className="td">{rupees(m.relocation_cost)}</td><td className="td font-medium">{rupees(m.profit)}</td>
                    <td className="td">{m.margin_pct === null ? "-" : `${m.margin_pct.toFixed(1)}%`}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        </>
      )}
    </div>
  );
}
