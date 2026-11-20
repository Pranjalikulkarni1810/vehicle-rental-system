// "/rate/:tripId" - stars for car, driver (if any) and value for money, plus a comment.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api } from "../../api/client";
import type { Booking, Page } from "../../api/types";
import { StarInput } from "../../components/StarInput";
import { showToast } from "../../components/Toast";
import { EmptyState, ErrorState, Spinner } from "../../components/ui";
import { istDateTime } from "../../lib/format";

export default function RatePage() {
  const tripId = Number(useParams().tripId);
  const navigate = useNavigate();
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["my-bookings"],
    queryFn: () => api.get<Page<Booking>>("/api/bookings", { page_size: 100 }),
  });
  const [car, setCar] = useState(0);
  const [driver, setDriver] = useState(0);
  const [value, setValue] = useState(0);
  const [comment, setComment] = useState("");
  const submit = useMutation({
    mutationFn: (hasDriver: boolean) =>
      api.post("/api/ratings", { trip_id: tripId, car_score: car, driver_score: hasDriver ? driver : null,
        value_score: value, comment: comment.trim() || null }),
    onSuccess: () => {
      showToast("Thank you for your rating!", "success");
      qc.invalidateQueries({ queryKey: ["my-bookings"] });
      navigate("/bookings");
    },
  });

  if (q.isLoading) return <Spinner />;
  if (q.error) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const b = q.data!.items.find((x) => x.trip_id === tripId);
  if (!b) return <EmptyState title="Trip not found." action={<Link to="/bookings" className="btn-primary">My bookings</Link>} />;
  if (!b.can_rate) return <EmptyState title={b.rated ? "You have already rated this trip." : "Only completed trips can be rated."} />;
  const hasDriver = b.driver_id !== null;
  const ready = car > 0 && value > 0 && (!hasDriver || driver > 0);

  return (
    <form className="card mx-auto max-w-xl space-y-5" onSubmit={(e) => { e.preventDefault(); submit.mutate(hasDriver); }}>
      <div>
        <h1 className="text-2xl font-semibold">Rate your trip</h1>
        <p className="text-sm text-slate-500">{b.type} {b.reg_no} · {b.pickup_branch_name}, {istDateTime(b.start_date)}</p>
      </div>
      <StarInput label="The vehicle" name="car" value={car} onChange={setCar} />
      {hasDriver && <StarInput label={`The driver (${b.driver_name})`} name="driver" value={driver} onChange={setDriver} />}
      <StarInput label="Value for money" name="value" value={value} onChange={setValue} />
      <div>
        <label className="label" htmlFor="comment">Comment (optional)</label>
        <textarea id="comment" className="input" rows={4} maxLength={500} value={comment} onChange={(e) => setComment(e.target.value)} />
        <p className="mt-1 text-right text-xs text-slate-500">{comment.length}/500</p>
      </div>
      <button type="submit" className="btn-primary w-full" disabled={!ready || submit.isPending}>
        {submit.isPending ? "Sending…" : "Submit rating"}
      </button>
    </form>
  );
}
