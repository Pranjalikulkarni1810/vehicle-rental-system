// "/deals" - Relocation Deals: drive a car to the city that needs it and pay a fraction of the price.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../../api/client";
import type { Booking, Deal } from "../../api/types";
import { showToast } from "../../components/Toast";
import { EmptyState, ErrorState, Modal, Spinner } from "../../components/ui";
import { VehicleIcon } from "../../components/VehicleIcon";
import { istDateTime, rupees } from "../../lib/format";

export default function DealsPage() {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["deals"], queryFn: () => api.get<{ items: Deal[] }>("/api/deals") });
  const [chosen, setChosen] = useState<Deal | null>(null);
  const take = useMutation({
    mutationFn: (d: Deal) => api.post<Booking>(`/api/deals/${d.deal_id}/take`),
    onSuccess: (b) => {
      qc.invalidateQueries({ queryKey: ["my-bookings"] });
      showToast(`Deal booked: booking #${b.booking_id}`, "success");
      navigate("/bookings");
    },
    onSettled: () => {
      setChosen(null);
      qc.invalidateQueries({ queryKey: ["deals"] });
    },
  });

  return (
    <div className="space-y-6">
      <section className="rounded-3xl bg-gradient-to-br from-indigo-950 via-indigo-900 to-indigo-700 px-6 py-10 text-paper sm:px-10">
        <p className="text-xs font-bold uppercase tracking-[0.2em] text-marigold">Relocation deals</p>
        <h1 className="mt-2 max-w-2xl text-3xl leading-tight sm:text-4xl">Drive a car where it is needed. Pay a fraction.</h1>
        <p className="mt-3 max-w-2xl text-sm text-indigo-100">
          Our demand forecast tells us which cities will run short of cars. Instead of paying a driver to move a car there
          empty, we offer the trip to you at a big discount. You get a cheap one-way ride, the car gets where it is needed.
        </p>
      </section>

      {q.isLoading && <Spinner label="Loading deals" />}
      {q.error && <ErrorState error={q.error} onRetry={() => q.refetch()} />}
      {q.data && q.data.items.length === 0 && (
        <EmptyState title="No deals right now." hint="New deals appear when a city is about to run short of cars. Check back soon." />
      )}

      <div className="grid gap-4 md:grid-cols-2">
        {q.data?.items.map((d) => (
          <article key={d.deal_id} className="card flex flex-col gap-4" aria-label={`Deal ${d.from.city} to ${d.to.city}`}>
            <div className="flex items-start justify-between gap-3">
              <div>
                <p className="text-xs font-bold uppercase tracking-wider text-indigo-600">One-way · {d.distance_km} km</p>
                <h2 className="mt-1 text-2xl font-semibold text-slate-900">{d.from.city} <span aria-hidden>→</span><span className="sr-only">to</span> {d.to.city}</h2>
              </div>
              <span className="rounded-full bg-coral px-3 py-1 text-sm font-extrabold text-paper">{d.discount_pct}% off</span>
            </div>
            <div className="flex items-center gap-4">
              <div className="h-12 w-24 text-indigo-700"><VehicleIcon type={d.vehicle.type} /></div>
              <div className="text-sm text-slate-600">
                <p className="font-semibold text-slate-900">{d.vehicle.type} · {d.vehicle.seats} seats</p>
                <p className="font-mono text-xs">{d.vehicle.reg_no} · {d.vehicle.condition}</p>
              </div>
            </div>
            <dl className="grid grid-cols-2 gap-2 text-sm">
              <dt className="text-slate-500">Pick up</dt><dd>{d.from.name}, {istDateTime(d.pickup_at)}</dd>
              <dt className="text-slate-500">Drop by</dt><dd>{d.to.name}, {istDateTime(d.drop_by)}</dd>
            </dl>
            <p className="rounded-lg bg-indigo-50 px-3 py-2 text-xs text-indigo-900"><b>Why so cheap?</b> {d.why}.</p>
            <div className="mt-auto flex items-end justify-between gap-3">
              <div>
                <p className="text-sm text-slate-400 line-through">{rupees(d.normal_price)}</p>
                <p className="text-3xl font-semibold text-slate-900">{rupees(d.deal_price)}</p>
                <p className="text-xs font-semibold text-indigo-700">You save {rupees(d.you_save)}</p>
              </div>
              <button type="button" className="btn-accent" onClick={() => setChosen(d)}>Take this deal</button>
            </div>
          </article>
        ))}
      </div>

      <Modal title="Take this deal?" open={chosen !== null} onClose={() => setChosen(null)}>
        {chosen && (
          <div className="space-y-3 text-sm">
            <p>
              You pick up the {chosen.vehicle.type} at <b>{chosen.from.name}</b> on {istDateTime(chosen.pickup_at)} and drop
              it at <b>{chosen.to.name}</b> by {istDateTime(chosen.drop_by)}.
            </p>
            <p>
              Price <b>{rupees(chosen.deal_price)}</b> for up to {chosen.distance_km} km (extra km are billed as usual).
              Free cancellation up to 24 hours before pickup.
            </p>
            <p className="rounded-lg bg-amber-50 p-2 text-xs text-amber-900">Demo payment: nothing is charged.</p>
            <div className="flex justify-end gap-2">
              <button type="button" className="btn-secondary" onClick={() => setChosen(null)}>Not now</button>
              <button type="button" className="btn-primary" disabled={take.isPending} onClick={() => take.mutate(chosen)}>
                {take.isPending ? "Booking…" : `Book for ${rupees(chosen.deal_price)}`}
              </button>
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
}
