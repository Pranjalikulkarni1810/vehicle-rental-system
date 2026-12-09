// "/admin/bookings" - the branch counter: list bookings, start and complete trips.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../../api/client";
import type { Booking, Page } from "../../api/types";
import { useAuth } from "../../auth/AuthContext";
import { AdminIcon } from "../../components/AdminIcons";
import { showToast } from "../../components/Toast";
import { VehicleIcon } from "../../components/VehicleIcon";
import { EmptyState, ErrorState, Modal, PageTitle, Pager, Spinner, StatusBadge } from "../../components/ui";
import { istDateTime, rupees } from "../../lib/format";
import { useBranches } from "./common";

interface Preview {
  est_price: number;
  billed_km: number;
  actual_km: number;
  extra_km: number;
  overage_rate_per_km: number;
  overage: number;
  final_price: number;
}

export default function AdminBookingsPage() {
  const { user } = useAuth();
  const isStaff = user?.role === "branch_staff";
  const branches = useBranches();
  const qc = useQueryClient();
  const [f, setF] = useState({ branch_id: "", status: "", from: "", to: "" });
  const [page, setPage] = useState(1);
  const [starting, setStarting] = useState<Booking | null>(null);
  const [completing, setCompleting] = useState<Booking | null>(null);
  const params: Record<string, unknown> = { page, page_size: 25 };
  for (const k of ["branch_id", "status", "from", "to"] as const) if (f[k]) params[k] = f[k];
  const q = useQuery({ queryKey: ["admin-bookings", params], queryFn: () => api.get<Page<Booking>>("/api/admin/bookings", params) });
  const set = (k: keyof typeof f, v: string) => { setF({ ...f, [k]: v }); setPage(1); };
  const done = () => { setStarting(null); setCompleting(null); qc.invalidateQueries({ queryKey: ["admin-bookings"] }); };

  return (
    <div>
      <PageTitle title="Bookings & trips" subtitle={`${isStaff ? `Showing ${user?.branch_name} only. ` : ""}Bookings starting closest to now are listed first.`} />
      <div className="mb-4 flex flex-wrap gap-2" role="tablist" aria-label="Status">
        {["", "Reserved", "Active", "Completed", "Cancelled"].map((st) => (
          <button key={st || "all"} role="tab" aria-selected={f.status === st} onClick={() => set("status", st)}
            className={`rounded-full border-2 px-4 py-1.5 text-xs font-bold transition-all ${f.status === st ? "border-indigo-600 bg-indigo-600 text-paper shadow-md" : "border-slate-200 bg-paper text-slate-700 hover:-translate-y-0.5 hover:border-indigo-300"}`}>
            {st || "All"}{st === "Active" && <span className="ml-1.5 inline-block h-2 w-2 animate-glow rounded-full bg-marigold" />}
          </button>
        ))}
      </div>
      <div className="card mb-4 grid gap-3 sm:grid-cols-3">
        {!isStaff && (
          <select aria-label="Branch" className="input" value={f.branch_id} onChange={(e) => set("branch_id", e.target.value)}>
            <option value="">All branches</option>
            {branches.data?.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
          </select>
        )}
        <label className="text-sm text-slate-600">From <input type="date" className="input" value={f.from} onChange={(e) => set("from", e.target.value)} /></label>
        <label className="text-sm text-slate-600">To <input type="date" className="input" value={f.to} onChange={(e) => set("to", e.target.value)} /></label>
      </div>
      {q.isLoading && <Spinner />}
      {q.error && <ErrorState error={q.error} onRetry={() => q.refetch()} />}
      {q.data && q.data.items.length === 0 && <EmptyState title="No bookings match these filters." />}
      {q.data && q.data.items.length > 0 && (
        <div className="card animate-rise overflow-x-auto p-0">
          <table className="min-w-full">
            <thead className="bg-slate-50"><tr>{["#", "Customer", "Vehicle", "Pickup → drop", "Price", "Status", ""].map((h) => <th key={h} className="th">{h}</th>)}</tr></thead>
            <tbody className="divide-y divide-slate-100">
              {q.data.items.map((b) => (
                <tr key={b.booking_id} className="group">
                  <td className="td font-mono text-xs text-slate-500">#{b.booking_id}</td>
                  <td className="td">
                    <span className="flex items-center gap-2.5">
                      <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-indigo-100 text-xs font-extrabold uppercase text-indigo-700">
                        {b.customer_name.split(" ").map((w) => w[0]).slice(0, 2).join("")}
                      </span>
                      <span>{b.customer_name}{b.driver_name && <span className="block text-xs text-slate-500">driver {b.driver_name}</span>}</span>
                    </span>
                  </td>
                  <td className="td">
                    <span className="flex items-center gap-2">
                      <span className={`w-14 shrink-0 ${b.status === "Active" ? "text-marigold" : "text-indigo-600"}`}><VehicleIcon type={b.type} moving={b.status === "Active"} /></span>
                      <span><span className="font-mono text-xs">{b.reg_no}</span><span className="block text-xs text-slate-500">{b.type}</span></span>
                    </span>
                  </td>
                  <td className="td">
                    <span className="flex items-stretch gap-2.5">
                      <span className="flex flex-col items-center py-1" aria-hidden>
                        <span className="h-2 w-2 rounded-full bg-indigo-600" />
                        <span className="w-px flex-1 border-l-2 border-dotted border-slate-300" />
                        <span className="h-2 w-2 rounded-full bg-coral" />
                      </span>
                      <span className="space-y-1">
                        <span className="block"><strong className="font-semibold">{b.pickup_branch_name}</strong> <span className="text-xs text-slate-500">{istDateTime(b.start_date)}</span></span>
                        <span className="block"><strong className="font-semibold">{b.drop_branch_name}</strong> <span className="text-xs text-slate-500">{istDateTime(b.end_date)}</span></span>
                      </span>
                    </span>
                  </td>
                  <td className="td font-bold">{rupees(b.final_price ?? b.est_price)}</td>
                  <td className="td">
                    <StatusBadge status={b.status} />
                    {b.status === "Active" && b.return_requested_at && (
                      <span className="mt-1 flex w-max items-center gap-1.5 rounded-full bg-amber-100 px-2.5 py-0.5 text-xs font-bold text-amber-800"
                        title={`Customer said it was returned at ${istDateTime(b.return_requested_at)}`}>
                        <span className="h-2 w-2 animate-glow rounded-full bg-marigold" />Return requested
                      </span>
                    )}
                  </td>
                  <td className="td whitespace-nowrap">
                    {b.status === "Reserved" && <button className="btn-accent px-3 py-1.5" onClick={() => setStarting(b)}><AdminIcon name="key" className="h-4 w-4" />Start trip</button>}
                    {b.status === "Active" && <button className="btn-primary px-3 py-1.5" onClick={() => setCompleting(b)}>Complete trip</button>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="px-4 pb-4"><Pager page={page} total={q.data.total} pageSize={25} onPage={setPage} /></div>
        </div>
      )}
      {starting && <StartModal b={starting} onClose={() => setStarting(null)} onDone={done} />}
      {completing && <CompleteModal b={completing} onClose={() => setCompleting(null)} onDone={done} />}
    </div>
  );
}

function StartModal({ b, onClose, onDone }: { b: Booking; onClose: () => void; onDone: () => void }) {
  const [odo, setOdo] = useState(String(b.mileage_km));
  const m = useMutation({
    mutationFn: () => api.post(`/api/admin/trips/${b.trip_id}/start`, { odometer: Number(odo) }),
    onSuccess: () => { showToast(`Trip #${b.trip_id} started`, "success"); onDone(); },
  });
  return (
    <Modal title={`Start trip - booking #${b.booking_id}`} open onClose={onClose}>
      <form onSubmit={(e) => { e.preventDefault(); m.mutate(); }} className="space-y-3">
        <div className="relative -mx-5 -mt-1 mb-2 h-24 overflow-hidden bg-gradient-to-b from-indigo-950 to-indigo-800" aria-hidden>
          <div className="road absolute inset-x-0 bottom-4 h-[3px] animate-lane" />
          <div className={`absolute bottom-4 left-1/2 w-28 -translate-x-1/2 text-marigold ${m.isPending ? "animate-cross" : ""}`}><VehicleIcon type={b.type} moving /></div>
        </div>
        <p className="text-sm text-slate-600">{b.type} <span className="font-mono">{b.reg_no}</span> for <strong>{b.customer_name}</strong>. Booked start {istDateTime(b.start_date)} (can start up to 2 hours early).</p>
        <label className="label" htmlFor="odo">Odometer reading (km)</label>
        <input id="odo" type="number" className="input font-mono text-lg tracking-widest" value={odo} onChange={(e) => setOdo(e.target.value)} required />
        <p className="text-xs text-slate-500">Our records say {b.mileage_km} km; the reading must be within 5 km.</p>
        <button className="btn-accent w-full py-3" disabled={m.isPending}><AdminIcon name="key" className="h-4 w-4" />Hand over vehicle</button>
      </form>
    </Modal>
  );
}

function CompleteModal({ b, onClose, onDone }: { b: Booking; onClose: () => void; onDone: () => void }) {
  const branches = useBranches();
  const start = b.start_odometer ?? b.mileage_km;
  const [odo, setOdo] = useState(String(start + Math.round(Number(b.est_km))));
  const [drop, setDrop] = useState(String(b.drop_branch_id));
  const valid = Number(odo) >= start;
  const preview = useQuery({
    queryKey: ["preview", b.trip_id, odo],
    queryFn: () => api.get<Preview>(`/api/admin/trips/${b.trip_id}/price-preview`, { end_odometer: Number(odo) }, true),
    enabled: valid,
  });
  const m = useMutation({
    mutationFn: () => api.post(`/api/admin/trips/${b.trip_id}/complete`, { end_odometer: Number(odo), drop_branch_id: Number(drop) }),
    onSuccess: () => { showToast(`Trip #${b.trip_id} completed`, "success"); onDone(); },
  });
  return (
    <Modal title={`Complete trip - booking #${b.booking_id}`} open onClose={onClose}>
      <form onSubmit={(e) => { e.preventDefault(); m.mutate(); }} className="space-y-3">
        {b.return_requested_at && (
          <p className="rounded-xl bg-amber-100 px-3 py-2 text-sm text-amber-900">
            {b.customer_name} said the vehicle was returned at {istDateTime(b.return_requested_at)}. Check it and read the odometer.
          </p>
        )}
        <label className="label" htmlFor="eodo">End odometer (km) - started at {start}</label>
        <input id="eodo" type="number" min={start} className="input font-mono text-lg tracking-widest" value={odo} onChange={(e) => setOdo(e.target.value)} required />
        <label className="label" htmlFor="drop">Returned at branch</label>
        <select id="drop" className="input" value={drop} onChange={(e) => setDrop(e.target.value)}>
          {branches.data?.map((br) => <option key={br.id} value={br.id}>{br.name}</option>)}
        </select>
        {preview.data && (
          <div key={preview.data.final_price} className="animate-pop overflow-hidden rounded-2xl bg-gradient-to-br from-indigo-950 to-indigo-800 p-4 text-sm text-indigo-100">
            <p>Distance <strong className="text-paper">{preview.data.actual_km} km</strong> (billed {preview.data.billed_km} km).</p>
            {preview.data.extra_km > 0 && <p className="text-marigold">Extra {preview.data.extra_km} km × {rupees(preview.data.overage_rate_per_km, true)} = {rupees(preview.data.overage)}</p>}
            <p className="mt-2 text-[10px] font-bold uppercase tracking-[.2em] text-indigo-300">Final price</p>
            <p className="font-headline text-3xl font-extrabold text-paper">{rupees(preview.data.final_price)}</p>
          </div>
        )}
        <button className="btn-primary w-full" disabled={!valid || m.isPending}>Complete trip</button>
      </form>
    </Modal>
  );
}
