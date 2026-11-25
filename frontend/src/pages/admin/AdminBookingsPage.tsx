// "/admin/bookings" - the branch counter: list bookings, start and complete trips.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../../api/client";
import type { Booking, Page } from "../../api/types";
import { useAuth } from "../../auth/AuthContext";
import { showToast } from "../../components/Toast";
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
      <div className="card mb-4 grid gap-3 sm:grid-cols-4">
        {!isStaff && (
          <select aria-label="Branch" className="input" value={f.branch_id} onChange={(e) => set("branch_id", e.target.value)}>
            <option value="">All branches</option>
            {branches.data?.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
          </select>
        )}
        <select aria-label="Status" className="input" value={f.status} onChange={(e) => set("status", e.target.value)}>
          <option value="">All statuses</option>
          {["Reserved", "Active", "Completed", "Cancelled"].map((s) => <option key={s}>{s}</option>)}
        </select>
        <label className="text-sm text-slate-600">From <input type="date" className="input" value={f.from} onChange={(e) => set("from", e.target.value)} /></label>
        <label className="text-sm text-slate-600">To <input type="date" className="input" value={f.to} onChange={(e) => set("to", e.target.value)} /></label>
      </div>
      {q.isLoading && <Spinner />}
      {q.error && <ErrorState error={q.error} onRetry={() => q.refetch()} />}
      {q.data && q.data.items.length === 0 && <EmptyState title="No bookings match these filters." />}
      {q.data && q.data.items.length > 0 && (
        <div className="card overflow-x-auto p-0">
          <table className="min-w-full">
            <thead className="bg-slate-50"><tr>{["#", "Customer", "Vehicle", "Pickup → drop", "Price", "Status", ""].map((h) => <th key={h} className="th">{h}</th>)}</tr></thead>
            <tbody className="divide-y divide-slate-100">
              {q.data.items.map((b) => (
                <tr key={b.booking_id}>
                  <td className="td">{b.booking_id}</td>
                  <td className="td">{b.customer_name}{b.driver_name && <><br /><span className="text-xs text-slate-500">driver {b.driver_name}</span></>}</td>
                  <td className="td"><span className="font-mono">{b.reg_no}</span><br /><span className="text-xs text-slate-500">{b.type}</span></td>
                  <td className="td">{b.pickup_branch_name} · {istDateTime(b.start_date)}<br />→ {b.drop_branch_name} · {istDateTime(b.end_date)}</td>
                  <td className="td">{rupees(b.final_price ?? b.est_price)}</td>
                  <td className="td"><StatusBadge status={b.status} /></td>
                  <td className="td whitespace-nowrap">
                    {b.status === "Reserved" && <button className="btn-primary px-3 py-1" onClick={() => setStarting(b)}>Start trip</button>}
                    {b.status === "Active" && <button className="btn-primary px-3 py-1" onClick={() => setCompleting(b)}>Complete trip</button>}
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
        <p className="text-sm text-slate-600">{b.type} {b.reg_no} for {b.customer_name}. Booked start {istDateTime(b.start_date)} (can start up to 2 hours early).</p>
        <label className="label" htmlFor="odo">Odometer reading (km)</label>
        <input id="odo" type="number" className="input" value={odo} onChange={(e) => setOdo(e.target.value)} required />
        <p className="text-xs text-slate-500">Our records say {b.mileage_km} km; the reading must be within 5 km.</p>
        <button className="btn-primary w-full" disabled={m.isPending}>Hand over vehicle</button>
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
        <label className="label" htmlFor="eodo">End odometer (km) - started at {start}</label>
        <input id="eodo" type="number" min={start} className="input" value={odo} onChange={(e) => setOdo(e.target.value)} required />
        <label className="label" htmlFor="drop">Returned at branch</label>
        <select id="drop" className="input" value={drop} onChange={(e) => setDrop(e.target.value)}>
          {branches.data?.map((br) => <option key={br.id} value={br.id}>{br.name}</option>)}
        </select>
        {preview.data && (
          <div className="rounded-lg bg-slate-50 p-3 text-sm">
            <p>Distance {preview.data.actual_km} km (billed {preview.data.billed_km} km).</p>
            {preview.data.extra_km > 0 && <p>Extra {preview.data.extra_km} km × {rupees(preview.data.overage_rate_per_km, true)} = {rupees(preview.data.overage)}</p>}
            <p className="mt-1 text-base font-semibold">Final price {rupees(preview.data.final_price)}</p>
          </div>
        )}
        <button className="btn-primary w-full" disabled={!valid || m.isPending}>Complete trip</button>
      </form>
    </Modal>
  );
}
