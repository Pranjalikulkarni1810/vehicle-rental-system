// "/admin/pricing" - the "price explain" tool: every candidate multiplier with its
// booking probability and expected profit, and which one the model chose.
import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../../api/client";
import type { Breakdown, Page } from "../../api/types";
import { PriceBreakdown } from "../../components/PriceBreakdown";
import { ErrorState, PageTitle, Spinner } from "../../components/ui";
import { localInputToUtc, pct, rupees, toLocalInput } from "../../lib/format";
import { type Vehicle, useBranches } from "./common";

interface Explain {
  table: { multiplier: number; price: number; probability: number | null; expected_profit: number | null; chosen: boolean }[];
  chosen: { price: number; cost: number; expected_margin: number; price_ratio: number; demand_multiplier: number;
    floor_applied: boolean; explanation: string; breakdown: Breakdown };
  conversion_model_available: boolean;
  margin_floor: number;
  loyalty: { previous_trips: number; rate: number };
  expected_value_score: number;
}

export default function PricingPage() {
  const branches = useBranches();
  const vehicles = useQuery({
    queryKey: ["vehicles-available"],
    queryFn: () => api.get<Page<Vehicle>>("/api/admin/vehicles", { status: "Available", page_size: 100 }),
  });
  const start = new Date(Date.now() + 2 * 86400_000);
  start.setHours(10, 0, 0, 0);
  const [form, setForm] = useState({ vehicle_id: "", drop: "", start: toLocalInput(start),
    end: toLocalInput(new Date(start.getTime() + 86400_000)), km: "150", driver: false });
  const explain = useMutation({
    mutationFn: () => api.get<Explain>("/api/admin/ml/price-explain", {
      vehicle_id: form.vehicle_id, start: localInputToUtc(form.start), end: localInputToUtc(form.end), est_km: form.km,
      driver_requested: form.driver, ...(form.drop ? { drop_branch_id: form.drop } : {}),
    }),
  });
  const set = (k: keyof typeof form, v: string | boolean) => setForm({ ...form, [k]: v });
  if (vehicles.isLoading) return <Spinner />;
  if (vehicles.error) return <ErrorState error={vehicles.error} onRetry={() => vehicles.refetch()} />;
  const r = explain.data;

  return (
    <div>
      <PageTitle title="Price explain" subtitle="See how the profit model picks the demand multiplier: expected profit = P(book) × (price − cost)." />
      <form className="card mb-6 grid gap-3 md:grid-cols-6" onSubmit={(e) => { e.preventDefault(); explain.mutate(); }}>
        <div className="md:col-span-2">
          <label className="label" htmlFor="pv">Vehicle (picked up at its branch)</label>
          <select id="pv" className="input" required value={form.vehicle_id} onChange={(e) => set("vehicle_id", e.target.value)}>
            <option value="">Choose…</option>
            {vehicles.data!.items.map((v) => <option key={v.vehicle_id} value={v.vehicle_id}>{v.reg_no} · {v.type} · {v.branch_name}</option>)}
          </select>
        </div>
        <div>
          <label className="label" htmlFor="pdrop">Drop branch</label>
          <select id="pdrop" className="input" value={form.drop} onChange={(e) => set("drop", e.target.value)}>
            <option value="">Same as pickup</option>
            {branches.data?.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
          </select>
        </div>
        <div><label className="label" htmlFor="ps">Start</label><input id="ps" type="datetime-local" className="input" value={form.start} onChange={(e) => set("start", e.target.value)} /></div>
        <div><label className="label" htmlFor="pe">End</label><input id="pe" type="datetime-local" className="input" value={form.end} onChange={(e) => set("end", e.target.value)} /></div>
        <div><label className="label" htmlFor="pk">Km</label><input id="pk" type="number" min={1} className="input" value={form.km} onChange={(e) => set("km", e.target.value)} /></div>
        <label className="flex items-center gap-2 text-sm md:col-span-2"><input type="checkbox" checked={form.driver} onChange={(e) => set("driver", e.target.checked)} /> With driver</label>
        <button className="btn-primary md:col-span-4" disabled={!form.vehicle_id || explain.isPending}>{explain.isPending ? "Calculating…" : "Explain price"}</button>
      </form>
      {explain.error && <ErrorState error={explain.error} />}
      {r && (
        <div className="grid gap-6 xl:grid-cols-2">
          <section className="card overflow-x-auto">
            <h2 className="mb-1 font-semibold">Candidate multipliers</h2>
            <p className="mb-3 text-xs text-slate-500">
              {r.conversion_model_available ? "Conversion model available: the row with the highest expected profit is chosen." : "No conversion model: the rule multiplier is used directly."}
            </p>
            <table className="min-w-full">
              <thead><tr>{["Multiplier", "Price", "P(book)", "Expected profit", ""].map((h) => <th key={h} className="th">{h}</th>)}</tr></thead>
              <tbody className="divide-y divide-slate-100">
                {r.table.map((row) => (
                  <tr key={row.multiplier} className={row.chosen ? "bg-indigo-50 font-semibold" : ""}>
                    <td className="td">×{row.multiplier.toFixed(2)}</td>
                    <td className="td">{rupees(row.price)}</td>
                    <td className="td">{row.probability === null ? "-" : pct(row.probability, 1)}</td>
                    <td className="td">{row.expected_profit === null ? "-" : rupees(row.expected_profit)}</td>
                    <td className="td">{row.chosen && "✓ chosen"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <dl className="mt-4 grid grid-cols-2 gap-2 text-sm">
              <dt className="text-slate-500">Cost to company</dt><dd>{rupees(r.chosen.cost)}</dd>
              <dt className="text-slate-500">Margin</dt><dd>{pct(r.chosen.expected_margin, 1)} (floor {pct(r.margin_floor)})</dd>
              <dt className="text-slate-500">Floor applied?</dt><dd>{r.chosen.floor_applied ? "Yes - price raised to cover costs" : "No"}</dd>
              <dt className="text-slate-500">Expected value score</dt><dd>{r.expected_value_score.toFixed(2)} / 5</dd>
            </dl>
          </section>
          <section className="card">
            <h2 className="mb-3 font-semibold">Breakdown of the chosen price</h2>
            <PriceBreakdown breakdown={r.chosen.breakdown} explanation={r.chosen.explanation} />
          </section>
        </div>
      )}
    </div>
  );
}
