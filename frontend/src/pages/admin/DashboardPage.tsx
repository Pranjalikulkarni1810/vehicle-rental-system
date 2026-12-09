// "/admin" - KPI cards, revenue/profit by month, bookings by branch.
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../../api/client";
import { AdminIcon } from "../../components/AdminIcons";
import { VehicleIcon } from "../../components/VehicleIcon";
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

/** Utilisation as a ring that fills up when the page opens. */
function Ring({ pct }: { pct: number | null }) {
  const r = 34, c = 2 * Math.PI * r, v = Math.max(0, Math.min(100, pct ?? 0));
  return (
    <svg viewBox="0 0 80 80" className="h-24 w-24 -rotate-90" aria-hidden>
      <circle cx="40" cy="40" r={r} stroke="#E4E0EC" strokeWidth="8" fill="none" />
      <circle cx="40" cy="40" r={r} stroke="url(#ringGrad)" strokeWidth="8" fill="none" strokeLinecap="round"
        strokeDasharray={c} strokeDashoffset={c * (1 - v / 100)} className="transition-[stroke-dashoffset] duration-1000 ease-out" />
      <defs>
        <linearGradient id="ringGrad" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stopColor="#FFB31F" /><stop offset="1" stopColor="#FF5A3C" /></linearGradient>
      </defs>
    </svg>
  );
}

const tooltipStyle = { borderRadius: 12, border: "1px solid #E4E0EC", boxShadow: "0 12px 30px -16px rgba(28,16,58,.5)", fontSize: 12 };

export default function DashboardPage() {
  const [branch, setBranch] = useState<string>("");
  const branches = useBranches();
  const q = useQuery({
    queryKey: ["kpi", branch],
    queryFn: () => api.get<Kpi>("/api/admin/reports/kpi", branch ? { branch_id: branch } : undefined),
  });
  const d = q.data;
  const byBranch = d?.bookings_by_branch.map((b) => ({ ...b, name: shortBranch(b.branch_name) })) ?? [];
  const top = Math.max(0, ...byBranch.map((b) => b.bookings));
  return (
    <div>
      <PageTitle title="Dashboard" subtitle={d ? `${d.from} to ${d.to}` : "Last 12 months"}
        actions={
          <select aria-label="Branch filter" className="input w-60" value={branch} onChange={(e) => setBranch(e.target.value)}>
            <option value="">All branches</option>
            {branches.data?.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
          </select>
        } />
      {q.isLoading && <Spinner label="Crunching the numbers" />}
      {q.error && <ErrorState error={q.error} onRetry={() => q.refetch()} />}
      {d && (
        <>
          {/* headline banner */}
          <section className="relative mb-6 animate-rise overflow-hidden rounded-3xl bg-gradient-to-br from-indigo-950 via-indigo-900 to-indigo-700 p-6 text-paper sm:p-8">
            <div aria-hidden className="absolute -right-10 -top-10 h-56 w-56 rounded-full bg-marigold/20 blur-3xl" />
            <div className="relative grid items-end gap-6 lg:grid-cols-5">
              <div className="space-y-4 lg:col-span-2">
                <p className="text-[11px] font-bold uppercase tracking-[.2em] text-marigold">Revenue · {branch ? branches.data?.find((b) => String(b.id) === branch)?.city : "all branches"}</p>
                <p className="font-headline text-[56px] font-extrabold leading-none">{compactRupees(d.revenue)}</p>
                <div className="flex flex-wrap gap-2 text-xs font-bold">
                  <span className="rounded-full bg-emerald-500/20 px-3 py-1.5 text-emerald-100">Profit {compactRupees(d.profit)}</span>
                  <span className="rounded-full bg-paper/10 px-3 py-1.5">Margin {d.margin_pct === null ? "-" : `${d.margin_pct.toFixed(1)}%`}</span>
                  <span className="rounded-full bg-paper/10 px-3 py-1.5">{d.completed.toLocaleString("en-IN")} trips completed</span>
                </div>
              </div>
              <div className="h-28 lg:col-span-3">
                <ResponsiveContainer width="100%" height="100%">
                  <AreaChart data={d.monthly} margin={{ top: 4, right: 0, left: 0, bottom: 0 }}>
                    <defs>
                      <linearGradient id="spark" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#FFB31F" stopOpacity={0.55} /><stop offset="1" stopColor="#FFB31F" stopOpacity={0} /></linearGradient>
                    </defs>
                    <Tooltip contentStyle={tooltipStyle} formatter={(v: number) => rupees(v)} labelStyle={{ color: "#1E1A26" }} />
                    <Area type="monotone" dataKey="revenue" name="Revenue" stroke="#FFB31F" strokeWidth={2.5} fill="url(#spark)" />
                  </AreaChart>
                </ResponsiveContainer>
              </div>
            </div>
            <div aria-hidden className="relative mt-6 h-8 overflow-hidden">
              <div className="road absolute inset-x-0 bottom-1 h-[3px] animate-lane opacity-60" />
              <div className="absolute bottom-1 w-20 animate-cross text-coral [animation-duration:8s]"><VehicleIcon type="Sedan" moving /></div>
            </div>
          </section>

          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <div className="card card-hover flex animate-rise items-center gap-4">
              <div className="relative">
                <Ring pct={d.utilization_pct} />
                <span className="absolute inset-0 flex items-center justify-center font-headline text-lg font-extrabold">
                  {d.utilization_pct === null ? "-" : `${d.utilization_pct.toFixed(0)}%`}
                </span>
              </div>
              <div>
                <p className="text-[11px] font-bold uppercase tracking-wider text-slate-500">Utilisation</p>
                <p className="mt-1 text-xs text-slate-500">rented hours / fleet hours</p>
              </div>
            </div>
            <StatCard label="Bookings" value={d.bookings.toLocaleString("en-IN")} hint={`${d.completed.toLocaleString("en-IN")} completed`}
              icon={<AdminIcon name="ticket" />} tone="violet" delay={60} />
            <StatCard label="Cancelled" value={d.cancelled.toLocaleString("en-IN")}
              hint={d.bookings ? `${((100 * d.cancelled) / d.bookings).toFixed(1)}% of bookings` : undefined}
              icon={<AdminIcon name="flag" />} tone="coral" delay={120} />
            <StatCard label="Lost demand" value={d.lost_demand?.toLocaleString("en-IN") ?? "n/a"} hint="searches we could not serve"
              icon={<AdminIcon name="lost" />} tone="marigold" delay={180} />
          </div>

          <div className="mt-6 grid gap-6 xl:grid-cols-2">
            <section className="card animate-rise">
              <h2 className="mb-1 text-lg">Revenue and profit by month</h2>
              <p className="mb-3 text-xs text-slate-500">Profit is after running, driver, service and relocation costs.</p>
              <ResponsiveContainer width="100%" height={300}>
                <AreaChart data={d.monthly}>
                  <defs>
                    <linearGradient id="rev" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor={CHART.indigo} stopOpacity={0.35} /><stop offset="1" stopColor={CHART.indigo} stopOpacity={0} /></linearGradient>
                    <linearGradient id="pro" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor={CHART.amber} stopOpacity={0.45} /><stop offset="1" stopColor={CHART.amber} stopOpacity={0} /></linearGradient>
                  </defs>
                  <CartesianGrid strokeDasharray="3 3" stroke={CHART.grid} vertical={false} />
                  <XAxis dataKey="Month" fontSize={12} tickLine={false} axisLine={false} />
                  <YAxis tickFormatter={(v: number) => compactRupees(v)} fontSize={12} width={80} tickLine={false} axisLine={false} />
                  <Tooltip contentStyle={tooltipStyle} formatter={(v: number) => rupees(v)} />
                  <Legend iconType="circle" />
                  <Area type="monotone" dataKey="revenue" name="Revenue" stroke={CHART.indigo} strokeWidth={2.5} fill="url(#rev)" />
                  <Area type="monotone" dataKey="profit" name="Profit" stroke={CHART.amber} strokeWidth={2.5} fill="url(#pro)" />
                </AreaChart>
              </ResponsiveContainer>
            </section>
            <section className="card animate-rise">
              <h2 className="mb-1 text-lg">Bookings by pickup branch</h2>
              <p className="mb-3 text-xs text-slate-500">The busiest branch is highlighted.</p>
              <ResponsiveContainer width="100%" height={300}>
                <BarChart data={byBranch}>
                  <defs>
                    <linearGradient id="bar" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#6A47B8" /><stop offset="1" stopColor="#432882" /></linearGradient>
                  </defs>
                  <CartesianGrid strokeDasharray="3 3" stroke={CHART.grid} vertical={false} />
                  <XAxis dataKey="name" fontSize={11} tickLine={false} axisLine={false} interval={0} angle={-35} textAnchor="end" height={60} />
                  <YAxis fontSize={12} tickLine={false} axisLine={false} />
                  <Tooltip contentStyle={tooltipStyle} cursor={{ fill: "#F5F2FC" }} />
                  <Bar dataKey="bookings" name="Bookings" radius={[6, 6, 0, 0]}>
                    {byBranch.map((b) => <Cell key={b.branch_id} fill={b.bookings === top ? "#FF5A3C" : "url(#bar)"} />)}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </section>
          </div>

          <section className="card mt-6 animate-rise overflow-x-auto p-0">
            <h2 className="px-5 pb-3 pt-5 text-lg">Monthly profit and loss</h2>
            <table className="min-w-full">
              <thead><tr>{["Month", "Revenue", "Running", "Drivers", "Service", "Relocation", "Profit", "Margin"].map((h) => <th key={h} className="th">{h}</th>)}</tr></thead>
              <tbody className="divide-y divide-slate-100">
                {[...d.monthly].reverse().map((m) => (
                  <tr key={m.Month}>
                    <td className="td font-mono">{m.Month}</td><td className="td">{rupees(m.revenue)}</td><td className="td">{rupees(m.operating_cost)}</td>
                    <td className="td">{rupees(m.driver_cost)}</td><td className="td">{rupees(m.maintenance_cost)}</td>
                    <td className="td">{rupees(m.relocation_cost)}</td>
                    <td className={`td font-bold ${m.profit < 0 ? "text-rose-600" : "text-emerald-700"}`}>{rupees(m.profit)}</td>
                    <td className="td">
                      {m.margin_pct === null ? "-" : (
                        <span className={`rounded-full px-2.5 py-0.5 text-xs font-bold ${m.margin_pct < 0 ? "bg-rose-100 text-rose-700" : m.margin_pct < 15 ? "bg-amber-100 text-amber-800" : "bg-emerald-100 text-emerald-800"}`}>
                          {m.margin_pct.toFixed(1)}%
                        </span>
                      )}
                    </td>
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
