// "/bookings" - Upcoming / Past / Cancelled tabs, cancel with fee preview, rate completed trips.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../api/client";
import type { Booking, Page } from "../../api/types";
import { showToast } from "../../components/Toast";
import { EmptyState, ErrorState, Modal, Spinner, StatusBadge } from "../../components/ui";
import { VehicleIcon } from "../../components/VehicleIcon";
import { istDateTime, rupees } from "../../lib/format";

type Tab = "upcoming" | "past" | "cancelled";
const TABS: { key: Tab; label: string; statuses: string[] }[] = [
  { key: "upcoming", label: "Upcoming", statuses: ["Reserved", "Active"] },
  { key: "past", label: "Past", statuses: ["Completed"] },
  { key: "cancelled", label: "Cancelled", statuses: ["Cancelled"] },
];

export default function BookingsPage() {
  const [tab, setTab] = useState<Tab>("upcoming");
  const [toCancel, setToCancel] = useState<Booking | null>(null);
  const [toReturn, setToReturn] = useState<Booking | null>(null);
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["my-bookings"],
    queryFn: () => api.get<Page<Booking>>("/api/bookings", { page_size: 100 }),
  });
  const cancel = useMutation({
    mutationFn: (b: Booking) => api.post<Booking>(`/api/bookings/${b.booking_id}/cancel`),
    onSuccess: (b) => {
      showToast(b.cancellation_fee ? `Cancelled. Fee charged: ${rupees(b.cancellation_fee)}` : "Cancelled with a full refund.", "success");
      setToCancel(null);
      qc.invalidateQueries({ queryKey: ["my-bookings"] });
    },
  });

  const giveBack = useMutation({
    mutationFn: (b: Booking) => api.post<Booking>(`/api/bookings/${b.booking_id}/return`),
    onSuccess: (b) => {
      showToast(`Thanks! Staff at ${b.drop_branch_name} will check the car and send your final bill.`, "success");
      setToReturn(null);
      qc.invalidateQueries({ queryKey: ["my-bookings"] });
    },
  });

  if (q.isLoading) return <Spinner label="Loading your bookings" />;
  if (q.error) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const statuses = TABS.find((t) => t.key === tab)!.statuses;
  const items = q.data!.items.filter((b) => statuses.includes(b.status));

  return (
    <div>
      <h1 className="mb-4 text-2xl font-semibold">My bookings</h1>
      <div role="tablist" className="mb-4 flex gap-2">
        {TABS.map((t) => (
          <button key={t.key} role="tab" aria-selected={tab === t.key}
            className={tab === t.key ? "btn-primary" : "btn-secondary"} onClick={() => setTab(t.key)}>
            {t.label} ({q.data!.items.filter((b) => t.statuses.includes(b.status)).length})
          </button>
        ))}
      </div>
      {items.length === 0 ? (
        <EmptyState title={`No ${tab} bookings.`} action={<Link to="/" className="btn-primary">Find a vehicle</Link>} />
      ) : (
        <ul className="space-y-3">
          {items.map((b) => (
            <li key={b.booking_id} className="card flex flex-wrap items-center justify-between gap-4">
              <div>
                <p className="font-semibold">#{b.booking_id} · {b.type} <span className="font-mono text-sm text-slate-500">{b.reg_no}</span></p>
                <p className="text-sm text-slate-600">
                  {b.pickup_branch_name} {istDateTime(b.start_date)} → {b.drop_branch_name} {istDateTime(b.end_date)}
                </p>
                {b.driver_name && <p className="text-sm text-slate-600">Driver: {b.driver_name}</p>}
              </div>
              <div className="flex items-center gap-3">
                <StatusBadge status={b.status} />
                <span className="text-lg font-semibold">{rupees(b.final_price ?? b.est_price)}</span>
                {b.can_cancel && <button className="btn-secondary" onClick={() => setToCancel(b)}>Cancel</button>}
                {b.can_request_return && <button className="btn-accent" onClick={() => setToReturn(b)}>I've returned it</button>}
                {b.status === "Active" && b.return_requested_at && (
                  <span className="inline-flex items-center gap-2 rounded-full bg-amber-100 px-3 py-1.5 text-xs font-bold text-amber-800">
                    <span className="h-2 w-2 animate-glow rounded-full bg-marigold" />Return requested · staff will check the car
                  </span>
                )}
                {b.can_rate && <Link to={`/rate/${b.trip_id}`} className="btn-primary">Rate this trip</Link>}
                {b.rated && <span className="text-sm text-emerald-700">Rated ✓</span>}
              </div>
            </li>
          ))}
        </ul>
      )}
      <Modal title="Returned the vehicle?" open={toReturn !== null} onClose={() => setToReturn(null)}>
        {toReturn && (
          <>
            <div className="relative -mx-5 -mt-1 mb-4 h-20 overflow-hidden bg-gradient-to-b from-indigo-950 to-indigo-800" aria-hidden>
              <div className="road absolute inset-x-0 bottom-3 h-[3px]" />
              <div className="absolute bottom-3 left-1/2 w-24 -translate-x-1/2 text-marigold"><VehicleIcon type={toReturn.type} /></div>
            </div>
            <p className="text-sm text-slate-700">
              Let the <strong>{toReturn.drop_branch_name}</strong> team know you have parked <span className="font-mono">{toReturn.reg_no}</span> and handed over the key.
              They will read the odometer, close the trip and send your final bill (extra km, if any, are added then).
            </p>
            <div className="mt-5 flex justify-end gap-2">
              <button className="btn-secondary" onClick={() => setToReturn(null)}>Not yet</button>
              <button className="btn-accent" disabled={giveBack.isPending} onClick={() => giveBack.mutate(toReturn)}>
                {giveBack.isPending ? "Sending…" : "Yes, I've returned it"}
              </button>
            </div>
          </>
        )}
      </Modal>
      <Modal title="Cancel booking?" open={toCancel !== null} onClose={() => setToCancel(null)}>
        {toCancel && (
          <>
            <p className="text-sm text-slate-700">
              {toCancel.cancel_fee_if_now
                ? `Your trip starts in less than 24 hours, so a fee of ${rupees(toCancel.cancel_fee_if_now)} (20%) applies.`
                : "Cancelling now is free: you get a full refund."}
            </p>
            <div className="mt-5 flex justify-end gap-2">
              <button className="btn-secondary" onClick={() => setToCancel(null)}>Keep booking</button>
              <button className="btn-danger" disabled={cancel.isPending} onClick={() => cancel.mutate(toCancel)}>
                {cancel.isPending ? "Cancelling…" : "Yes, cancel"}
              </button>
            </div>
          </>
        )}
      </Modal>
    </div>
  );
}
