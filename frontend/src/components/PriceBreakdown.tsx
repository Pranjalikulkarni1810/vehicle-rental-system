// "Why this price?" - turns the API's price_breakdown into readable lines.
import { useState } from "react";
import type { Breakdown } from "../api/types";
import { rupees } from "../lib/format";

interface Line {
  label: string;
  value: string;
}

function factorText(f: number): string {
  if (f === 1) return "×1.00 (no change)";
  const pctChange = Math.round((f - 1) * 100);
  return `×${f.toFixed(2)} (${pctChange > 0 ? "+" : ""}${pctChange}%)`;
}

export function breakdownLines(b: Breakdown): Line[] {
  const n = (k: string) => Number(b[k] ?? 0);
  const lines: Line[] = [
    { label: `Base: ${n("billed_km")} km × ${rupees(n("per_km_price"), true)}/km`, value: rupees(n("base"), true) },
    { label: `Duration (${n("days")} day${n("days") > 1 ? "s" : ""})`, value: factorText(n("duration_factor")) },
  ];
  if (n("condition_factor") !== 1) lines.push({ label: "Vehicle condition", value: factorText(n("condition_factor")) });
  if (n("age_factor") !== 1) lines.push({ label: "Older vehicle", value: factorText(n("age_factor")) });
  if (n("rating_factor") !== 1) lines.push({ label: "Customer value ratings", value: factorText(n("rating_factor")) });
  if (n("oneway_factor") !== 1) lines.push({ label: "One-way trip", value: factorText(n("oneway_factor")) });
  lines.push({ label: "Demand on that date", value: factorText(n("demand_multiplier")) });
  if (n("loyalty_discount") > 0)
    lines.push({
      label: `Returning customer (${Math.round(n("loyalty_rate") * 100)}%)`,
      value: "−" + rupees(n("loyalty_discount"), true),
    });
  if (n("driver_charge") > 0) lines.push({ label: "Driver", value: "+" + rupees(n("driver_charge"), true) });
  if (b["floor_applied"]) lines.push({ label: "Minimum price to cover our costs applied", value: rupees(n("price_floor"), true) });
  lines.push({ label: "Total (rounded up to ₹10)", value: rupees(n("final_price")) });
  return lines;
}

export function PriceBreakdown({ breakdown, explanation }: { breakdown: Breakdown; explanation?: string | null }) {
  return (
    <div>
      {explanation && <p className="mb-3 text-sm text-slate-700">{explanation}</p>}
      <dl className="divide-y divide-slate-100 text-sm">
        {breakdownLines(breakdown).map((l) => (
          <div key={l.label} className="flex justify-between gap-4 py-1.5">
            <dt className="text-slate-600">{l.label}</dt>
            <dd className="font-medium text-slate-900">{l.value}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

/** Button that opens the breakdown as a popover. */
export function WhyThisPrice({ breakdown, explanation }: { breakdown: Breakdown; explanation?: string | null }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="relative">
      <button type="button" className="text-sm font-medium text-indigo-600 underline-offset-2 hover:underline"
        aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        Why this price?
      </button>
      {open && (
        <div className="absolute right-0 z-20 mt-2 w-80 rounded-xl bg-white p-4 shadow-xl ring-1 ring-slate-200">
          <PriceBreakdown breakdown={breakdown} explanation={explanation} />
          <button type="button" className="btn-secondary mt-3 w-full" onClick={() => setOpen(false)}>Close</button>
        </div>
      )}
    </div>
  );
}
