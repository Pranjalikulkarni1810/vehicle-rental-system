// "/bookings" - Upcoming / Past / Cancelled tabs, cancel with fee preview, rate completed trips.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../api/client";
import type { Booking, Page } from "../../api/types";
import { showToast } from "../../components/Toast";
import { EmptyState, ErrorState, Modal, Spinner, StatusBadge } from "../../components/ui";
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
                {b.can_rate && <Link to={`/rate/${b.trip_id}`} className="btn-primary">Rate this trip</Link>}
                {b.rated && <span className="text-sm text-emerald-700">Rated ✓</span>}
              </div>
            </li>
          ))}
        </ul>
      )}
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
