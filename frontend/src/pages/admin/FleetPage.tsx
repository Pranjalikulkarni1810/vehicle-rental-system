// "/admin/fleet" - vehicles with filters; log service, edit, retire (irreversible).
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../../api/client";
import type { Page, VehicleType } from "../../api/types";
import { showToast } from "../../components/Toast";
import { VehicleIcon } from "../../components/VehicleIcon";
import { Badge, EmptyState, ErrorState, Meter, Modal, PageTitle, Pager, Spinner, StatusBadge } from "../../components/ui";
import { rupees } from "../../lib/format";
import { type Vehicle, useBranches } from "./common";

type Action = { kind: "service" | "edit" | "retire"; v: Vehicle } | null;

export default function FleetPage() {
  const branches = useBranches();
  const types = useQuery({ queryKey: ["vehicle-types"], queryFn: () => api.get<VehicleType[]>("/api/vehicle-types") });
  const qc = useQueryClient();
  const [filters, setFilters] = useState({ branch_id: "", type: "", status: "", flagged: false, q: "" });
  const [page, setPage] = useState(1);
  const [action, setAction] = useState<Action>(null);
  const params: Record<string, unknown> = { page, page_size: 25, flagged: filters.flagged };
  for (const k of ["branch_id", "type", "status", "q"] as const) if (filters[k]) params[k] = filters[k];
  const q = useQuery({ queryKey: ["vehicles", params], queryFn: () => api.get<Page<Vehicle>>("/api/admin/vehicles", params) });
  const refresh = () => {
    setAction(null);
    qc.invalidateQueries({ queryKey: ["vehicles"] });
  };
  const set = (k: keyof typeof filters, v: string | boolean) => { setFilters({ ...filters, [k]: v }); setPage(1); };

  return (
    <div>
      <PageTitle title="Fleet" subtitle="Every vehicle, its service status and open flags. Vehicles are never deleted - retire them instead." />
      <div className="card mb-4 grid gap-3 sm:grid-cols-5">
        <input aria-label="Search registration" className="input" placeholder="Reg. no…" value={filters.q} onChange={(e) => set("q", e.target.value)} />
        <select aria-label="Branch" className="input" value={filters.branch_id} onChange={(e) => set("branch_id", e.target.value)}>
          <option value="">All branches</option>
          {branches.data?.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
        </select>
        <select aria-label="Type" className="input" value={filters.type} onChange={(e) => set("type", e.target.value)}>
          <option value="">All types</option>
          {types.data?.map((t) => <option key={t.type}>{t.type}</option>)}
        </select>
        <select aria-label="Status" className="input" value={filters.status} onChange={(e) => set("status", e.target.value)}>
          <option value="">All statuses</option>
          {["Available", "Maintenance", "Retired"].map((t) => <option key={t}>{t}</option>)}
        </select>
        <label className={`flex cursor-pointer items-center justify-center gap-2 rounded-lg border-2 px-3 text-sm font-bold transition-all ${filters.flagged ? "border-coral bg-rose-50 text-rose-700" : "border-slate-200 text-slate-600 hover:border-coral"}`}>
          <input type="checkbox" className="sr-only" checked={filters.flagged} onChange={(e) => set("flagged", e.target.checked)} />⚑ Flagged only
        </label>
      </div>
      {q.isLoading && <Spinner />}
      {q.error && <ErrorState error={q.error} onRetry={() => q.refetch()} />}
      {q.data && q.data.items.length === 0 && <EmptyState title="No vehicles match these filters." />}
      {q.data && q.data.items.length > 0 && (
        <div className="card animate-rise overflow-x-auto p-0">
          <table className="min-w-full">
            <thead className="bg-slate-50"><tr>
              {["Vehicle", "Branch", "Condition", "Km / service", "Price/km", "Ratings", "Status", ""].map((h) => <th key={h} className="th">{h}</th>)}
            </tr></thead>
            <tbody className="divide-y divide-slate-100">
              {q.data.items.map((v) => (
                <tr key={v.vehicle_id} className="group">
                  <td className="td">
                    <span className="flex items-center gap-3">
                      <span className={`w-16 shrink-0 transition-transform duration-300 group-hover:translate-x-1 ${v.status === "Retired" ? "text-slate-300" : v.status === "Maintenance" ? "text-amber-500" : "text-indigo-600"}`}><VehicleIcon type={v.type} /></span>
                      <span><span className="font-mono font-semibold">{v.reg_no}</span><span className="block text-xs text-slate-500">{[v.type, v.year_mfg, v.fuel_type].filter(Boolean).join(" · ")}</span></span>
                    </span>
                  </td>
                  <td className="td">{v.branch_name}</td>
                  <td className="td"><StatusBadge status={v.vehicle_condition} /></td>
                  <td className="td">{v.mileage_km.toLocaleString("en-IN")} km
                    {/* how much of the 5,000 km service interval is used up */}
                    <Meter value={Math.max(0, 5000 - v.kms_to_service)} max={5000} className="my-1 w-32" />
                    <span className={`text-xs ${v.kms_to_service < 300 || v.days_to_service < 10 ? "font-semibold text-rose-600" : "text-slate-500"}`}>
                      service in {v.kms_to_service} km / {v.days_to_service} days</span></td>
                  <td className="td">{rupees(v.per_km_price_basic, true)}{v.rating_price_multiplier < 1 && <><br /><span className="text-xs text-amber-700">×{v.rating_price_multiplier.toFixed(2)} (value cut)</span></>}</td>
                  <td className="td text-xs">car {v.avg_car_score ?? "-"}<br />value {v.avg_value_score ?? "-"}</td>
                  <td className="td"><StatusBadge status={v.status} />
                    <div className="mt-1 flex flex-wrap gap-1">{v.open_flags.map((f) => <Badge key={f} color="red">⚑ {f}</Badge>)}</div></td>
                  <td className="td whitespace-nowrap">
                    {v.status !== "Retired" && (
                      <div className="flex gap-1">
                        <button className="btn-secondary px-2 py-1" onClick={() => setAction({ kind: "service", v })}>Log service</button>
                        <button className="btn-secondary px-2 py-1" onClick={() => setAction({ kind: "edit", v })}>Edit</button>
                        <button className="btn-secondary px-2 py-1 text-rose-700" onClick={() => setAction({ kind: "retire", v })}>Retire</button>
                      </div>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="px-4 pb-4"><Pager page={page} total={q.data.total} pageSize={25} onPage={setPage} /></div>
        </div>
      )}
      {action?.kind === "service" && <ServiceModal v={action.v} onClose={() => setAction(null)} onDone={refresh} />}
      {action?.kind === "edit" && <EditModal v={action.v} onClose={() => setAction(null)} onDone={refresh} />}
      {action?.kind === "retire" && <RetireModal v={action.v} onClose={() => setAction(null)} onDone={refresh} />}
    </div>
  );
}

function ServiceModal({ v, onClose, onDone }: { v: Vehicle; onClose: () => void; onDone: () => void }) {
  const [type, setType] = useState("Periodic");
  const [cost, setCost] = useState("3500");
  const [odo, setOdo] = useState(String(v.mileage_km));
  const [remarks, setRemarks] = useState("");
  const m = useMutation({
    mutationFn: () => api.post("/api/admin/maintenance", { vehicle_id: v.vehicle_id, service_type: type, cost: Number(cost),
      odometer: Number(odo), remarks: remarks || null }),
    onSuccess: () => { showToast(`Service logged for ${v.reg_no}; it is available again.`, "success"); onDone(); },
  });
  return (
    <Modal title={`Log service - ${v.reg_no}`} open onClose={onClose}>
      <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); m.mutate(); }}>
        <label className="label" htmlFor="stype">Service type</label>
        <select id="stype" className="input" value={type} onChange={(e) => setType(e.target.value)}>
          {["Periodic", "Repair", "Tyres", "Battery", "Body work"].map((t) => <option key={t}>{t}</option>)}
        </select>
        <label className="label" htmlFor="scost">Cost (₹)</label>
        <input id="scost" type="number" min={0} className="input" value={cost} onChange={(e) => setCost(e.target.value)} required />
        <label className="label" htmlFor="sodo">Odometer (km)</label>
        <input id="sodo" type="number" min={v.mileage_km} className="input" value={odo} onChange={(e) => setOdo(e.target.value)} required />
        <label className="label" htmlFor="srem">Remarks</label>
        <input id="srem" className="input" maxLength={200} value={remarks} onChange={(e) => setRemarks(e.target.value)} />
        <p className="text-xs text-slate-500">Resets the service interval, improves the condition by one step and resolves "needs service" flags.</p>
        <button className="btn-primary w-full" disabled={m.isPending}>Save service</button>
      </form>
    </Modal>
  );
}

function EditModal({ v, onClose, onDone }: { v: Vehicle; onClose: () => void; onDone: () => void }) {
  const [condition, setCondition] = useState(v.vehicle_condition);
  const [price, setPrice] = useState(String(v.per_km_price_basic));
  const [status, setStatus] = useState(v.status);
  const m = useMutation({
    mutationFn: () => api.patch(`/api/admin/vehicles/${v.vehicle_id}`, { vehicle_condition: condition,
      per_km_price_basic: Number(price), status }),
    onSuccess: () => { showToast(`${v.reg_no} updated`, "success"); onDone(); },
  });
  return (
    <Modal title={`Edit ${v.reg_no}`} open onClose={onClose}>
      <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); m.mutate(); }}>
        <label className="label" htmlFor="econd">Condition</label>
        <select id="econd" className="input" value={condition} onChange={(e) => setCondition(e.target.value)}>
          {["Excellent", "Good", "Fair", "Poor"].map((c) => <option key={c}>{c}</option>)}
        </select>
        <label className="label" htmlFor="eprice">Base price per km (₹)</label>
        <input id="eprice" type="number" step="0.01" min={0.5} className="input" value={price} onChange={(e) => setPrice(e.target.value)} />
        <label className="label" htmlFor="estatus">Status</label>
        <select id="estatus" className="input" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option>Available</option><option>Maintenance</option>
        </select>
        <button className="btn-primary w-full" disabled={m.isPending}>Save</button>
      </form>
    </Modal>
  );
}

function RetireModal({ v, onClose, onDone }: { v: Vehicle; onClose: () => void; onDone: () => void }) {
  const [typed, setTyped] = useState("");
  const m = useMutation({
    mutationFn: () => api.patch(`/api/admin/vehicles/${v.vehicle_id}`, { status: "Retired" }),
    onSuccess: () => { showToast(`${v.reg_no} retired`, "success"); onDone(); },
  });
  return (
    <Modal title={`Retire ${v.reg_no}?`} open onClose={onClose}>
      <p className="text-sm text-slate-700">Retiring is <strong>permanent</strong>: a database trigger stops a retired vehicle from ever being made available again. Type the registration number to confirm.</p>
      <input aria-label="Type the registration number" className="input mt-3 font-mono" value={typed} onChange={(e) => setTyped(e.target.value.toUpperCase())} />
      <div className="mt-4 flex justify-end gap-2">
        <button className="btn-secondary" onClick={onClose}>Cancel</button>
        <button className="btn-danger" disabled={typed !== v.reg_no || m.isPending} onClick={() => m.mutate()}>Retire vehicle</button>
      </div>
    </Modal>
  );
}
