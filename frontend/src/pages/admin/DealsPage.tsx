// "/admin/deals" - Relocation Deals: every planned car move can go by company driver OR as a customer deal.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { api } from "../../api/client";
import type { Branch, Deal } from "../../api/types";
import { AdminIcon } from "../../components/AdminIcons";
import { showToast } from "../../components/Toast";
import { EmptyState, ErrorState, PageTitle, Spinner, StatCard, StatusBadge } from "../../components/ui";
import { istDate, istDateTime, rupees } from "../../lib/format";

interface Plan {
  plan_id: number; resource_type: string; vehicle_id: number | null; reg_no: string | null; vehicle_type: string | null;
  from_branch_name: string; to_branch_name: string; planned_date: string; distance_km: number; cost: number;
  reason: string; status: string;
}
interface VehicleRow { vehicle_id: number; reg_no: string; type: string; status: string }

const todayIst = () => new Date(Date.now() + 5.5 * 3600_000).toISOString().slice(0, 10);

export default function AdminDealsPage() {
  const qc = useQueryClient();
  const [discount, setDiscount] = useState(60);
  const plans = useQuery({
    queryKey: ["admin-plans-open"],
    queryFn: () => api.get<{ items: Plan[] }>("/api/admin/relocation-plans", { include_history: true, resource_type: "Vehicle" }),
  });
  const deals = useQuery({ queryKey: ["admin-deals"], queryFn: () => api.get<{ items: Deal[] }>("/api/admin/deals") });
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["admin-plans-open"] });
    qc.invalidateQueries({ queryKey: ["admin-deals"] });
  };
  const offer = useMutation({
    mutationFn: (planId: number) => api.post<Deal>(`/api/admin/relocation-plans/${planId}/offer`, { discount_pct: discount }),
    onSuccess: (d) => { showToast(`Offered to customers at ${rupees(d.deal_price)}`, "success"); refresh(); },
  });
  const execute = useMutation({
    mutationFn: async (p: Plan) => {
      if (p.status === "Proposed") await api.post(`/api/admin/relocation-plans/${p.plan_id}/approve`);
      return api.post(`/api/admin/relocation-plans/${p.plan_id}/execute`);
    },
    onSuccess: () => { showToast("Moved by a company driver", "success"); refresh(); },
  });
  const withdraw = useMutation({
    mutationFn: (dealId: number) => api.post(`/api/admin/deals/${dealId}/withdraw`),
    onSuccess: () => { showToast("Deal withdrawn", "info"); refresh(); },
  });

  const openDealByPlan = useMemo(() => new Map((deals.data?.items ?? []).filter((d) => d.status === "Open")
    .map((d) => [d.plan_id, d])), [deals.data]);
  const waiting = (plans.data?.items ?? []).filter((p) => (p.status === "Proposed" || p.status === "Approved")
    && p.planned_date >= todayIst());
  const all = deals.data?.items ?? [];
  const taken = all.filter((d) => d.status === "Taken");
  const saved = taken.reduce((s, d) => s + (d.company_saving ?? 0), 0);

  return (
    <div className="space-y-6">
      <PageTitle title="Relocation deals"
        subtitle="Each planned car move can go two ways: a company driver moves it (we pay), or a customer drives it there as a cheap one-way trip (we earn)." />

      <div className="grid gap-4 sm:grid-cols-3">
        <StatCard label="Open deals" value={String(all.filter((d) => d.status === "Open").length)} hint="visible to customers now" icon={<AdminIcon name="ticket" />} />
        <StatCard label="Taken by customers" value={String(taken.length)} hint="moves we did not pay for" icon={<AdminIcon name="relocation" />} tone="marigold" delay={80} />
        <StatCard label="Company gain" value={rupees(saved)} hint="driver cost saved + deal income" icon={<AdminIcon name="profit" />} tone="coral" delay={160} />
      </div>

      <PlanMoveCard onDone={refresh} discount={discount} />

      <section className="card p-0">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-5 py-4">
          <div>
            <h2 className="font-semibold">Moves waiting</h2>
            <p className="text-xs text-slate-500">From the optimizer, from one-way bookings, or planned by hand. Choose who moves each car.</p>
          </div>
          <label className="flex items-center gap-2 text-sm">
            Customer discount
            <select className="input w-24 py-1.5" value={discount} onChange={(e) => setDiscount(Number(e.target.value))}>
              {[30, 40, 50, 60, 70, 80].map((v) => <option key={v} value={v}>{v}%</option>)}
            </select>
          </label>
        </div>
        {plans.isLoading && <Spinner />}
        {plans.error && <ErrorState error={plans.error} />}
        {plans.data && waiting.length === 0 && <div className="p-5"><EmptyState title="No car moves waiting." hint="Plan one above, or generate a plan on the Relocation page." /></div>}
        {waiting.length > 0 && (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-slate-950 text-left text-xs uppercase tracking-wider text-paper">
                <tr><th className="px-4 py-3">Car</th><th className="px-4 py-3">Move</th><th className="px-4 py-3">Day</th>
                  <th className="px-4 py-3">Driver cost</th><th className="px-4 py-3">Status</th><th className="px-4 py-3">Who moves it?</th></tr>
              </thead>
              <tbody>
                {waiting.map((p) => {
                  const d = openDealByPlan.get(p.plan_id);
                  return (
                    <tr key={p.plan_id} className="border-b border-slate-100 align-top">
                      <td className="px-4 py-3"><p className="font-mono text-xs">{p.reg_no}</p><p className="text-xs text-slate-500">{p.vehicle_type}</p></td>
                      <td className="px-4 py-3"><p>{p.from_branch_name} → {p.to_branch_name}</p><p className="text-xs text-slate-500">{p.distance_km} km · {p.reason}</p></td>
                      <td className="px-4 py-3">{istDate(p.planned_date)}</td>
                      <td className="px-4 py-3">{rupees(p.cost)}</td>
                      <td className="px-4 py-3">{d ? <StatusBadge status="Open" /> : <StatusBadge status={p.status} />}
                        {d && <p className="mt-1 text-xs text-slate-500">offered at {rupees(d.deal_price)}</p>}</td>
                      <td className="px-4 py-3">
                        <div className="flex flex-wrap gap-2">
                          {d ? (
                            <button type="button" className="btn-secondary px-3 py-1.5 text-xs" disabled={withdraw.isPending}
                              onClick={() => withdraw.mutate(d.deal_id)}>Withdraw deal</button>
                          ) : (
                            <button type="button" className="btn-accent px-3 py-1.5 text-xs" disabled={offer.isPending}
                              onClick={() => offer.mutate(p.plan_id)}>Offer to customers</button>
                          )}
                          <button type="button" className="btn-secondary px-3 py-1.5 text-xs" disabled={execute.isPending}
                            title="Only on or after the planned day" onClick={() => execute.mutate(p)}>Company driver</button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="card p-0">
        <h2 className="border-b border-slate-200 px-5 py-4 font-semibold">All deals</h2>
        {deals.isLoading && <Spinner />}
        {deals.data && all.length === 0 && <div className="p-5"><EmptyState title="No deals offered yet." /></div>}
        {all.length > 0 && (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-slate-950 text-left text-xs uppercase tracking-wider text-paper">
                <tr><th className="px-4 py-3">#</th><th className="px-4 py-3">Route</th><th className="px-4 py-3">Pick up</th>
                  <th className="px-4 py-3">Price</th><th className="px-4 py-3">Status</th><th className="px-4 py-3">Taken by</th></tr>
              </thead>
              <tbody>
                {all.map((d) => (
                  <tr key={d.deal_id} className="border-b border-slate-100">
                    <td className="px-4 py-3 font-mono text-xs">#{d.deal_id}</td>
                    <td className="px-4 py-3">{d.from.city} → {d.to.city} <span className="text-xs text-slate-500">({d.vehicle.reg_no})</span></td>
                    <td className="px-4 py-3">{istDateTime(d.pickup_at)}</td>
                    <td className="px-4 py-3">{rupees(d.deal_price)} <span className="text-xs text-slate-500">({d.discount_pct}% off {rupees(d.normal_price)})</span></td>
                    <td className="px-4 py-3"><StatusBadge status={d.status} /></td>
                    <td className="px-4 py-3">{d.customer_name ? `${d.customer_name} (booking #${d.booking_id})` : "-"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}

/** Plan a car move by hand and, optionally, offer it to customers straight away. */
function PlanMoveCard({ onDone, discount }: { onDone: () => void; discount: number }) {
  const branches = useQuery({ queryKey: ["branches"], queryFn: () => api.get<Branch[]>("/api/branches") });
  const [from, setFrom] = useState(0);
  const [to, setTo] = useState(0);
  const [vehicle, setVehicle] = useState(0);
  const [day, setDay] = useState(() => new Date(Date.now() + 5.5 * 3600_000 + 86_400_000).toISOString().slice(0, 10));
  const cars = useQuery({
    queryKey: ["admin-vehicles-at", from],
    enabled: from > 0,
    queryFn: () => api.get<{ items: VehicleRow[] }>("/api/admin/vehicles", { branch_id: from, status: "Available", page_size: 100 }),
  });
  const plan = useMutation({
    mutationFn: (offerIt: boolean) => api.post<{ plan_id: number; deal?: Deal }>("/api/admin/relocation-plans/manual", {
      vehicle_id: vehicle, to_branch_id: to, planned_date: day, offer_to_customers: offerIt, discount_pct: discount,
    }),
    onSuccess: (r) => {
      showToast(r.deal ? `Move planned and offered at ${rupees(r.deal.deal_price)}` : "Move planned", "success");
      setVehicle(0);
      onDone();
    },
  });
  const ready = from > 0 && to > 0 && from !== to && vehicle > 0 && !!day;
  return (
    <section className="card">
      <h2 className="font-semibold">Plan a move</h2>
      <p className="text-xs text-slate-500">Send a car to a city that needs it. The cost uses road km × (running cost + driver cost), like the optimizer.</p>
      <div className="mt-4 grid gap-3 md:grid-cols-4">
        <label className="text-sm">From
          <select className="input mt-1" value={from} onChange={(e) => { setFrom(Number(e.target.value)); setVehicle(0); }}>
            <option value={0}>Choose…</option>
            {branches.data?.map((b) => <option key={b.id} value={b.id}>{b.city}</option>)}
          </select>
        </label>
        <label className="text-sm">Car
          <select className="input mt-1" value={vehicle} disabled={!from} onChange={(e) => setVehicle(Number(e.target.value))}>
            <option value={0}>{from ? "Choose…" : "Pick a branch first"}</option>
            {cars.data?.items.filter((v) => v.type !== "Two-Wheeler").map((v) => <option key={v.vehicle_id} value={v.vehicle_id}>{v.reg_no} · {v.type}</option>)}
          </select>
        </label>
        <label className="text-sm">To
          <select className="input mt-1" value={to} onChange={(e) => setTo(Number(e.target.value))}>
            <option value={0}>Choose…</option>
            {branches.data?.filter((b) => b.id !== from).map((b) => <option key={b.id} value={b.id}>{b.city}</option>)}
          </select>
        </label>
        <label className="text-sm">Day
          <input type="date" className="input mt-1" value={day} min={todayIst()} onChange={(e) => setDay(e.target.value)} />
        </label>
      </div>
      <div className="mt-4 flex flex-wrap gap-2">
        <button type="button" className="btn-accent" disabled={!ready || plan.isPending} onClick={() => plan.mutate(true)}>
          Plan and offer to customers ({discount}% off)
        </button>
        <button type="button" className="btn-secondary" disabled={!ready || plan.isPending} onClick={() => plan.mutate(false)}>
          Plan only (company driver)
        </button>
      </div>
    </section>
  );
}
