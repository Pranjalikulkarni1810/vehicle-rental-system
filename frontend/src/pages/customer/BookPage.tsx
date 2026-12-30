// "/book/:quoteRef" - confirm a quote: summary, breakdown, demo payment, 15-minute countdown.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ApiError, api } from "../../api/client";
import type { Alternative, Booking, Quote } from "../../api/types";
import { PriceBreakdown } from "../../components/PriceBreakdown";
import { showToast } from "../../components/Toast";
import { EmptyState, ErrorState, Spinner } from "../../components/ui";
import { istDateTime, maskCard, rupees } from "../../lib/format";

function useCountdown(untilIso: string | undefined): number {
  const [left, setLeft] = useState(0);
  useEffect(() => {
    if (!untilIso) return;
    const tick = () => setLeft(Math.max(0, Math.floor((new Date(untilIso).getTime() - Date.now()) / 1000)));
    tick();
    const id = setInterval(tick, 1000);
    return () => clearInterval(id);
  }, [untilIso]);
  return left;
}

export default function BookPage() {
  const { quoteRef = "" } = useParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const q = useQuery({
    queryKey: ["quote", quoteRef],
    queryFn: () => api.get<Quote>(`/api/quotes/${encodeURIComponent(quoteRef)}`),
    retry: false,
  });
  const secondsLeft = useCountdown(q.data?.valid_until);
  const [card, setCard] = useState("");
  const [cardName, setCardName] = useState("");
  const [newPrice, setNewPrice] = useState<number | null>(null);

  const book = useMutation({
    mutationFn: (accepted: number | null) =>
      api.post<Booking>("/api/bookings", {
        quote_ref: quoteRef, vehicle_id: q.data!.vehicle_id, driver_requested: q.data!.request.driver,
        accepted_price: accepted,
      }),
    onSuccess: (b) => {
      queryClient.invalidateQueries({ queryKey: ["my-bookings"] });
      showToast(`Booking #${b.booking_id} confirmed`, "success");
      navigate("/bookings");
    },
    onError: (err) => {
      if (err instanceof ApiError && err.code === "PRICE_CHANGED") setNewPrice(Number(err.details.new_price));
    },
  });
  // Smart No: the database refused this booking, but sent the closest bookings it would accept
  const refusal = book.error instanceof ApiError ? book.error : null;
  const alternatives = (refusal?.details.alternatives as Alternative[] | undefined) ?? [];
  const tryAlternative = (a: Alternative) => {
    book.reset();
    setNewPrice(null);
    navigate(`/book/${encodeURIComponent(a.quote_ref)}`);
  };

  if (q.isLoading) return <Spinner label="Loading your quote" />;
  if (q.error) return <ErrorState error={q.error} />;
  const quote = q.data!;
  const expired = secondsLeft === 0;
  const cardOk = card.replace(/\D/g, "").length === 16 && cardName.trim().length > 1;

  if (quote.converted)
    return <EmptyState title="This quote has already been booked." action={<Link to="/bookings" className="btn-primary">My bookings</Link>} />;

  return (
    <div className="mx-auto grid max-w-5xl gap-6 lg:grid-cols-5">
      <section className="card lg:col-span-3">
        <h1 className="text-2xl font-semibold">Confirm your booking</h1>
        <dl className="mt-4 grid grid-cols-2 gap-3 text-sm">
          <dt className="text-slate-500">Vehicle</dt>
          <dd>{quote.vehicle.Type} · {quote.vehicle.Seating_Cap} seats{quote.vehicle.Fuel_Type ? ` · ${quote.vehicle.Fuel_Type}` : ""}</dd>
          <dt className="text-slate-500">Pickup</dt>
          <dd>{quote.request.pickup_branch_name}, {istDateTime(quote.request.start)}</dd>
          <dt className="text-slate-500">Drop</dt>
          <dd>{quote.request.drop_branch_name}, {istDateTime(quote.request.end)}</dd>
          <dt className="text-slate-500">Estimated distance</dt>
          <dd>{quote.request.est_km} km</dd>
          <dt className="text-slate-500">Driver</dt>
          <dd>{quote.request.driver ? (quote.driver_name ?? "assigned when you confirm") : "No driver"}</dd>
        </dl>
        <h2 className="mt-6 font-semibold">Price breakdown</h2>
        <div className="mt-2"><PriceBreakdown breakdown={quote.price_breakdown} explanation={quote.explanation} /></div>
      </section>

      <section className="card lg:col-span-2">
        <p className="text-sm text-slate-500">Total</p>
        <p className="text-4xl font-semibold">{rupees(newPrice ?? quote.price)}</p>
        <p className={`mt-1 text-sm ${secondsLeft < 120 ? "text-rose-600" : "text-slate-500"}`} aria-live="polite">
          {expired ? "This quote has expired." : `Price held for ${Math.floor(secondsLeft / 60)}:${String(secondsLeft % 60).padStart(2, "0")}`}
        </p>

        <fieldset className="mt-5 rounded-xl border border-dashed border-amber-400 bg-amber-50 p-4">
          <legend className="px-1 text-sm font-semibold text-amber-800">Demo payment - nothing is charged or stored</legend>
          <label className="label" htmlFor="card-name">Name on card</label>
          <input id="card-name" className="input" value={cardName} onChange={(e) => setCardName(e.target.value)} autoComplete="off" />
          <label className="label mt-3" htmlFor="card-no">Card number (any 16 digits)</label>
          <input id="card-no" className="input font-mono" inputMode="numeric" autoComplete="off" value={card}
            onChange={(e) => setCard(maskCard(e.target.value))} placeholder="4242 4242 4242 4242" />
          {(() => {
            // say why the Pay button is still disabled instead of leaving it greyed out silently
            const digits = card.replace(/\D/g, "").length;
            const missing = [cardName.trim().length > 1 ? "" : "enter the name on the card",
              digits === 16 ? "" : `enter all 16 card digits (${digits} so far)`].filter(Boolean);
            return missing.length > 0 && (card || cardName)
              ? <p className="mt-2 text-xs font-semibold text-rose-700" role="status">To pay, {missing.join(" and ")}.</p>
              : null;
          })()}
          <p className="mt-2 text-xs text-amber-800">The card number never leaves your browser.</p>
        </fieldset>

        {newPrice !== null && (
          <div className="mt-4 rounded-lg bg-rose-50 p-3 text-sm text-rose-800" role="alert">
            The price changed from {rupees(quote.price)} to <strong>{rupees(newPrice)}</strong> since you searched
            (for example demand or a driver changed). Do you accept the new price?
          </div>
        )}

        {alternatives.length > 0 && (
          <div className="mt-4 rounded-xl border border-indigo-200 bg-indigo-50 p-4" role="alert" aria-label="Closest options">
            <p className="text-sm font-semibold text-indigo-900">{refusal?.message}</p>
            <p className="mt-1 text-xs text-indigo-800">
              Our database refused this booking ({refusal?.code}), so we searched for the closest ones it accepts:
            </p>
            <ul className="mt-3 space-y-2">
              {alternatives.map((a) => (
                <li key={a.quote_ref} className="rounded-lg bg-paper p-3 shadow-sm">
                  <p className="text-sm font-bold text-slate-900">{a.label}</p>
                  <p className="text-xs text-slate-600">
                    {a.vehicle.type} · {a.vehicle.seats} seats · {istDateTime(a.start)} to {istDateTime(a.end)}
                  </p>
                  <div className="mt-2 flex items-center justify-between gap-2">
                    <span className="text-sm font-semibold">
                      {rupees(a.price)}
                      {a.price_diff !== null && Math.abs(a.price_diff) >= 1 && (
                        <span className="ml-1 text-xs font-normal text-slate-500">
                          ({a.price_diff > 0 ? "+" : "-"}{rupees(Math.abs(a.price_diff))})
                        </span>
                      )}
                    </span>
                    <button type="button" className="btn-primary px-3 py-1.5 text-xs" onClick={() => tryAlternative(a)}>
                      Book this instead
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          </div>
        )}

        {expired ? (
          <Link to="/" className="btn-primary mt-5 w-full">Search again</Link>
        ) : (
          <button className="btn-primary mt-5 w-full py-3" disabled={!cardOk || book.isPending}
            onClick={() => book.mutate(newPrice)}>
            {book.isPending ? "Booking…" : newPrice !== null ? `Accept ${rupees(newPrice)} and book` : `Pay ${rupees(quote.price)} and book`}
          </button>
        )}
        <p className="mt-2 text-xs text-slate-500">Free cancellation up to 24 hours before pickup; 20% fee after that.</p>
      </section>
    </div>
  );
}
